"""Runs the plugin with its real, forked root helper against a fake /sys.

    sudo python3 -m unittest discover tests

Works without root too; the privilege test is skipped then.
"""
import asyncio
import importlib.util
import json
import logging
import os
import pathlib
import pwd
import shutil
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
IS_ROOT = os.geteuid() == 0
USER = "nobody" if IS_ROOT else pwd.getpwuid(os.geteuid()).pw_name


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class FakeDevice:
    """A GPD Win 5: gpdfan, k10temp and EC byte 0x1D."""

    def __init__(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.dir.chmod(0o755)
        self.root = load("voiddeck_root", ROOT / "py_modules" / "voiddeck_root.py")
        for attr, sub in (("HWMON_ROOT", "hwmon"), ("POWER_SUPPLY_ROOT", "power"), ("DMI_ROOT", "dmi")):
            setattr(self.root, attr, str(self.dir / sub))
        self.root.EC_IO, self.root.EC_WRITE_SUPPORT = str(self.dir / "ec_io"), str(self.dir / "ec_write")
        self.write("hwmon/hwmon0/name", "gpdfan")
        self.write("hwmon/hwmon0/pwm1", 100)
        self.write("hwmon/hwmon0/pwm1_enable", 2)
        self.write("hwmon/hwmon0/fan1_input", 3000)
        self.write("hwmon/hwmon1/name", "k10temp")
        self.write("hwmon/hwmon1/temp1_input", 50000)
        self.write("dmi/sys_vendor", "GPD")
        self.write("dmi/product_name", "G1618-05")
        self.write("power/BATT/type", "Battery")
        self.write("power/BATT/capacity", 77)
        ec = bytearray(256)
        ec[0x1D] = 100
        (self.dir / "ec_io").write_bytes(ec)
        self.write("ec_write", "Y")  # as v0.5.2 leaves it
        (self.dir / "settings").mkdir()
        if IS_ROOT:
            shutil.chown(self.dir / "settings", USER)

    def write(self, path, value):
        p = self.dir / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(value))

    def read(self, path):
        return (self.dir / path).read_text().strip()

    @property
    def fan(self):
        return self.read("hwmon/hwmon0/pwm1_enable"), self.read("hwmon/hwmon0/pwm1")

    @property
    def limit(self):
        return (self.dir / "ec_io").read_bytes()[0x1D]


async def until(check, seconds=5.0):
    for _ in range(int(seconds / 0.02)):
        if check():
            return True
        await asyncio.sleep(0.02)
    return False


def in_plugin(test):
    """Run an async test in a child process: loading the plugin gives up root for good."""

    def run(self):
        dev = self.dev = FakeDevice()
        self.addCleanup(shutil.rmtree, dev.dir)
        dev.root.RETRY_S = 0.05
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            error = ""
            try:
                asyncio.run(test(self, dev))
            except BaseException as e:  # noqa: BLE001
                error = f"{type(e).__name__}: {e}"
            os.write(w, error.encode())
            os._exit(0)
        os.close(w)
        with os.fdopen(r) as f:
            error = f.read()
        os.waitpid(pid, 0)
        self.assertEqual(error, "")

    run.__name__ = test.__name__
    return run


async def start(dev, interval=0.05):
    decky = types.ModuleType("decky")
    decky.events = []
    decky.logger = logging.getLogger("voiddeck-test")
    decky.logger.disabled = True
    decky.DECKY_USER = USER
    decky.DECKY_PLUGIN_VERSION = "test"
    decky.DECKY_PLUGIN_SETTINGS_DIR = str(dev.dir / "settings")

    async def emit(*args):
        decky.events.append(args)

    decky.emit = emit
    sys.modules["decky"] = decky
    main = load("voiddeck_main", ROOT / "main.py")
    main.ENFORCE_INTERVAL_S = interval
    plugin = main.Plugin()
    await plugin._main()
    return main, plugin


class PluginTest(unittest.TestCase):
    @unittest.skipUnless(IS_ROOT, "needs root")
    @in_plugin
    async def test_plugin_gives_up_root_but_still_works(self, dev):
        main, plugin = await start(dev)
        self.assertNotIn(0, os.getresuid() + os.getresgid() + tuple(os.getgroups()))
        with self.assertRaises(PermissionError):
            os.setuid(0)
        with self.assertRaises(PermissionError):
            open(dev.dir / "hwmon/hwmon0/pwm1", "w")
        self.assertTrue(await plugin.set_fan_preset("50"))
        self.assertEqual(dev.fan, ("1", "128"))
        status = await plugin.get_status()
        self.assertFalse(status["running_as_root"])
        self.assertTrue(status["root_helper"])
        self.assertEqual((status["fan_rpm"], status["temp_c"], status["battery"]["capacity"]), (3000, 50, 77))

    @in_plugin
    async def test_overheating_switches_to_auto(self, dev):
        main, plugin = await start(dev)
        await plugin.set_fan_preset("silent")
        self.assertEqual(dev.fan, ("1", "26"))
        dev_temp = dev.dir / "hwmon/hwmon1/temp1_input"
        main.read_hottest = lambda: (95.0, "k10temp/temp1")
        self.assertTrue(dev_temp.exists())
        self.assertTrue(await until(lambda: dev.fan[0] == "2" and sys.modules["decky"].events))
        self.assertEqual(sys.modules["decky"].events, [("fan_safety", 95)])
        self.assertEqual(json.loads(dev.read("settings/settings.json"))["fan_preset"], "auto")

    @in_plugin
    async def test_failed_switch_to_auto_is_retried(self, dev):
        real, flag = dev.root._write, dev.dir / "settings" / "broken"

        def write(path, value):
            if value == 2 and flag.exists():
                raise OSError("EIO")
            real(path, value)

        dev.root._write = write
        main, plugin = await start(dev)
        await plugin.set_fan_preset("silent")
        flag.touch()
        main.read_hottest = lambda: (95.0, "k10temp/temp1")
        self.assertTrue(await until(lambda: main.BACKEND.last_error))
        await asyncio.sleep(0.2)
        self.assertEqual(dev.fan[0], "1")
        flag.unlink()
        self.assertTrue(await until(lambda: dev.fan[0] == "2"))

    @in_plugin
    async def test_lost_sensors_switch_to_auto(self, dev):
        main, plugin = await start(dev)
        await plugin.set_fan_preset("silent")
        main.read_hottest = main.read_temps = lambda: (None, None)
        self.assertTrue(await until(lambda: sys.modules["decky"].events))
        self.assertEqual(dev.fan[0], "2")
        self.assertEqual(sys.modules["decky"].events, [("fan_safety", None)])

    @in_plugin
    async def test_one_missed_reading_is_tolerated(self, dev):
        main, plugin = await start(dev, interval=60)
        await plugin.set_fan_preset("silent")
        real = main.read_hottest, main.read_temps
        for _ in range(4):
            main.read_hottest = main.read_temps = lambda: (None, None)
            await main.BACKEND.check_fan()
            main.read_hottest, main.read_temps = real
            await main.BACKEND.check_fan()
        self.assertEqual(dev.fan[0], "1")

    @in_plugin
    async def test_helper_releases_fan_when_plugin_dies(self, dev):
        pid = os.fork()
        if pid == 0:
            async def die():
                _, plugin = await start(dev)
                await plugin.set_fan_preset("silent")
                os.kill(os.getpid(), 9)
            asyncio.run(die())
        os.waitpid(pid, 0)
        self.assertEqual(dev.fan[1], "26")  # it had been set
        self.assertTrue(await until(lambda: dev.fan[0] == "2"))

    @in_plugin
    async def test_helper_releases_fan_when_plugin_hangs(self, dev):
        dev.root.MANUAL_TIMEOUT_S = 0.3
        main, plugin = await start(dev, interval=0.05)
        await plugin.set_fan_preset("silent")
        await asyncio.sleep(0.6)
        self.assertEqual(dev.fan[0], "1")  # re-sent often enough to stay
        main.BACKEND.task.cancel()
        self.assertTrue(await until(lambda: dev.fan[0] == "2"))

    @in_plugin
    async def test_unload_releases_fan_and_refuses_presets(self, dev):
        main, plugin = await start(dev)
        await plugin.set_fan_preset("silent")
        await plugin._unload()
        self.assertEqual(dev.fan[0], "2")
        self.assertFalse(await plugin.set_fan_preset("silent"))
        self.assertEqual(json.loads(dev.read("settings/settings.json"))["fan_preset"], "silent")  # for next start
        self.assertFalse((await plugin.get_status())["root_helper"])

    @in_plugin
    async def test_panel_cannot_change_plugin_state(self, dev):
        _, plugin = await start(dev)
        for name in ("hwmon", "_main", "x"):
            with self.assertRaises(AttributeError):
                plugin.__setattr__(name, "/tmp")
        for bad in ("../x", "", None, 5, ["silent"]):
            self.assertFalse(await plugin.set_fan_preset(bad))
        for bad in (59, 60.0, True, "60", None):
            self.assertFalse(await plugin.set_charge_limit(bad))

    @in_plugin
    async def test_helper_refuses_everything_else(self, dev):
        main, _ = await start(dev)
        ask = main.BACKEND.helper.request
        for op, args in (("run", {}), ("fan", {"preset": "/etc/passwd"}), ("fan", {"preset": ["silent"]}),
                         ("fan", {}), ("charge", {"limit": 5}), ("charge", {"limit": 60.0}), ("charge", {})):
            with self.assertRaises(OSError):
                await ask(op, **args)
        self.assertEqual((dev.fan[0], dev.limit), ("2", 100))
        self.assertEqual((await ask("charge_read"))["limit"], 100)  # still serving

    @in_plugin
    async def test_charge_limit(self, dev):
        _, plugin = await start(dev)
        self.assertEqual(dev.read("ec_write"), "N")  # turned off again after v0.5.2
        self.assertTrue(await plugin.set_charge_limit(80))
        self.assertEqual((dev.limit, dev.read("ec_write")), (80, "N"))
        self.assertEqual((await plugin.get_status())["battery"]["current_limit"], 80)

    @in_plugin
    async def test_settings_do_not_follow_links(self, dev):
        main, _ = await start(dev, interval=60)
        victim, settings = dev.dir / "settings/victim", dev.dir / "settings/settings.json"
        victim.write_text("important")
        settings.symlink_to(victim)
        main.BACKEND.save()
        self.assertEqual(victim.read_text(), "important")
        self.assertFalse(settings.is_symlink())


class RootHelperTest(unittest.TestCase):
    def setUp(self):
        self.dev = FakeDevice()
        self.addCleanup(shutil.rmtree, self.dev.dir)

    def test_ec_writes_are_only_on_during_a_write(self):
        ec, states = self.dev.root.GpdEcChargeLimit(), []
        real = ec._allow_writes
        ec._allow_writes = lambda on: (states.append((on, self.dev.limit)), real(on))
        ec.write(60)
        self.assertEqual(states, [(False, 100), (True, 100), (False, 60)])

    def test_unknown_ec_value_is_never_overwritten(self):
        data = bytearray(256)
        data[0x1D] = 42
        (self.dev.dir / "ec_io").write_bytes(data)
        with self.assertRaises(OSError):
            self.dev.root.GpdEcChargeLimit().write(60)
        self.assertEqual(self.dev.limit, 42)
        self.assertIsNone(self.dev.root.find_charge_limiter()[0])

    def test_unknown_fan_chip_is_left_alone(self):
        self.dev.write("hwmon/hwmon0/name", "nct6775")
        self.assertEqual(self.dev.root.find_fan(), (None, None, None))

    def test_no_charge_limit_on_steam_deck(self):
        self.dev.write("dmi/sys_vendor", "Valve")
        self.assertIsNone(self.dev.root.find_charge_limiter()[0])

    def test_steam_deck_fan(self):
        self.dev.write("hwmon/hwmon0/name", "steamdeck_hwmon")
        self.dev.write("hwmon/hwmon0/fan1_target", 0)
        self.dev.write("hwmon/hwmon0/recalculate", 0)
        calls, state = [], {"active": True}

        def run(*args):
            calls.append(args[1])
            if args[1] != "is-active":
                state["active"] = args[1] == "start"
            return types.SimpleNamespace(stdout="active\n" if state["active"] else "inactive\n", stderr="", returncode=0)

        self.dev.root._run = run
        fan = self.dev.root.Fan()
        fan.apply("50")
        self.assertEqual((self.dev.read("hwmon/hwmon0/fan1_target"), state["active"]), ("3500", False))
        fan.apply("auto")
        self.assertEqual((self.dev.read("hwmon/hwmon0/recalculate"), state["active"], fan.manual), ("0", True, False))


if __name__ == "__main__":
    unittest.main()
