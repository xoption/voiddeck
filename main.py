import asyncio
import glob
import json
import os
import tempfile

import decky
from owc.library import Library, LibraryError
from voiddeck_root import (CHARGE_LIMITS, FAN_PRESETS, POWER_SUPPLY_ROOT, controller_product, dmi_model, hwmon_dirs,
                           is_gpd, read_int, read_text, split_off, system_batteries)

# Decky starts this file as root. From here on only the helpers have root: the one in
# py_modules/voiddeck_root.py only sets a fan preset or an approved charge limit, and the one in
# py_modules/owc/helper.py (GPD devices only) only writes checked button mappings to the
# controller. Everything below runs as the normal user. This must stay ahead of anything that reads input or saves files.
HELPER_SOCKET, CONTROLLER_SOCKET = split_off(decky.DECKY_USER)

# If any CPU/GPU temperature reaches this on a manual preset, switch back to Auto.
SAFETY_TEMP_C = 90.0
ENFORCE_INTERVAL_S = 2.0
# Also switch back to Auto after this many checks in a row without any temperature reading.
MAX_MISSED_TEMPS = 3
HELPER_TIMEOUT_S = 45.0  # the helper's own commands stop after 10 s each

GPU_AND_SSD_NAMES = ("amdgpu", "nvme")  # their fan isn't the system fan
TEMP_SENSOR_NAMES = ("k10temp", "amdgpu", "acpitz", "zenpower")
BATTERY_AVG_WINDOW = 30  # samples x ENFORCE_INTERVAL_S = ~60 s average
CHARGE_CHECK_TICKS = 15  # re-check every ~30 s, e.g. after resume from sleep


def find_rpm_sensor(preferred_dir):
    """fan1_input of the controlled fan, else any non-GPU fan sensor (read-only)."""
    if preferred_dir and os.path.exists(os.path.join(preferred_dir, "fan1_input")):
        return os.path.join(preferred_dir, "fan1_input")
    for d in hwmon_dirs():
        if (read_text(os.path.join(d, "name")) or "") in GPU_AND_SSD_NAMES:
            continue
        p = os.path.join(d, "fan1_input")
        if os.path.exists(p):
            return p
    return None


def read_temps():
    """Return (display_temp, max_temp) in °C. Display prefers the CPU (k10temp Tctl)."""
    cpu, all_temps = None, []
    for d in hwmon_dirs():
        name = read_text(os.path.join(d, "name"))
        if name not in TEMP_SENSOR_NAMES:
            continue
        for t in sorted(glob.glob(os.path.join(d, "temp*_input"))):
            v = read_int(t)
            if v is not None and 0 < v < 150000:
                all_temps.append(v / 1000.0)
                if name in ("k10temp", "zenpower") and cpu is None:
                    cpu = v / 1000.0
    if not all_temps:
        v = read_int("/sys/class/thermal/thermal_zone0/temp")
        if v:
            all_temps.append(v / 1000.0)
    if not all_temps:
        return None, None
    return (cpu if cpu is not None else max(all_temps)), max(all_temps)


def read_hottest():
    """Return (temp_c, "driver/sensor") of the hottest sensor the safety check uses."""
    best = (None, None)
    for d in hwmon_dirs():
        name = read_text(os.path.join(d, "name"))
        if name not in TEMP_SENSOR_NAMES:
            continue
        for t in glob.glob(os.path.join(d, "temp*_input")):
            v = read_int(t)
            if v is not None and 0 < v < 150000 and (best[0] is None or v / 1000.0 > best[0]):
                label = read_text(t.replace("_input", "_label")) or os.path.basename(t).replace("_input", "")
                best = (v / 1000.0, f"{name}/{label}")
    return best


def _hwmon_by_name(name):
    for d in hwmon_dirs():
        if read_text(os.path.join(d, "name")) == name:
            return d
    return None


def _labeled_temp(d, preferred_labels):
    """temp in °C of the first sensor whose label matches, else temp1."""
    if not d:
        return None
    inputs = sorted(glob.glob(os.path.join(d, "temp*_input")))
    for label in preferred_labels:
        for t in inputs:
            if (read_text(t.replace("_input", "_label")) or "").lower() == label:
                v = read_int(t)
                return round(v / 1000) if v else None
    v = read_int(os.path.join(d, "temp1_input"))
    return round(v / 1000) if v else None


def _microwatts(path):
    v = read_int(path)
    return round(v / 1_000_000, 1) if v else None


def read_battery_draw():
    """Battery discharge power in W (None while charging / unavailable)."""
    for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "BAT*"))):
        if (read_text(os.path.join(b, "status")) or "").lower() != "discharging":
            continue
        w = _microwatts(os.path.join(b, "power_now"))
        if w is None:
            cur, volt = read_int(os.path.join(b, "current_now")), read_int(os.path.join(b, "voltage_now"))
            if cur and volt:
                w = round(abs(cur) * volt / 1e12, 1)
        if w is not None:
            return abs(w)
    return None


def read_battery_energy_wh():
    """Remaining battery energy in Wh (from energy_now, or charge_now x voltage)."""
    for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "BAT*"))):
        e = read_int(os.path.join(b, "energy_now"))
        if e:
            return e / 1e6
        q, volt = read_int(os.path.join(b, "charge_now")), read_int(os.path.join(b, "voltage_now"))
        if q and volt:
            return q * volt / 1e12
    return None


def battery_status(battery):
    """Battery status, corrected for the EC's charge-limit hold.

    While the limit holds the battery, the Win 5 EC still reports "Charging" (it means the
    charger is plugged in) although no current goes into the battery.
    """
    if not battery:
        return None
    status = read_text(os.path.join(battery, "status"))
    if status == "Charging":
        cur = read_int(os.path.join(battery, "current_now"))
        pwr = read_int(os.path.join(battery, "power_now"))
        if (cur is not None and abs(cur) < 50_000) or (cur is None and pwr is not None and abs(pwr) < 500_000):
            return "Held at limit (powered by charger)"
    return status


def battery_charge_rate_w(battery):
    """Power going into the battery in W while the charger is plugged in (0 when held), else None."""
    if not battery or read_text(os.path.join(battery, "status")) not in ("Charging", "Not charging", "Full"):
        return None
    pwr = read_int(os.path.join(battery, "power_now"))
    if pwr is None:
        cur, volt = read_int(os.path.join(battery, "current_now")), read_int(os.path.join(battery, "voltage_now"))
        if cur is None or volt is None:
            return None
        pwr = cur * volt / 1e6
    return round(abs(pwr) / 1e6, 1)


def battery_diagnostics():
    """Battery names and their charge-related attributes, for the unsupported message."""
    out = []
    for b in system_batteries():
        attrs = sorted(a for a in os.listdir(b) if a.startswith("charge_"))
        out.append(f"{os.path.basename(b)}: {', '.join(attrs) or 'no charge_* attributes'}")
    return out


def read_sensors():
    gpu = _hwmon_by_name("amdgpu")
    cpu = _hwmon_by_name("k10temp") or _hwmon_by_name("zenpower")
    apu_power = None
    if gpu:
        apu_power = _microwatts(os.path.join(gpu, "power1_input")) or _microwatts(os.path.join(gpu, "power1_average"))
    return {
        "cpu_temp_c": _labeled_temp(cpu, ("tctl", "tdie")),
        "gpu_temp_c": _labeled_temp(gpu, ("edge",)),
        "ssd_temp_c": _labeled_temp(_hwmon_by_name("nvme"), ("composite",)),
        "apu_power_w": apu_power,
        "battery_draw_w": read_battery_draw(),
    }


class HelperClient:
    """Sends requests to a root helper, one at a time."""

    def __init__(self, sock):
        sock.setblocking(False)
        self._sock = sock
        self._lock = asyncio.Lock()
        self._buf = b""
        self._last_id = 0
        self.alive = True

    async def request(self, op, **args):
        """Return the helper's reply. Raises OSError when it refused, failed or is gone."""
        async with self._lock:
            if not self.alive:
                raise OSError("the root helper isn't running; restart Decky")
            self._last_id += 1
            try:
                return await asyncio.wait_for(self._exchange({"id": self._last_id, "op": op, **args}), HELPER_TIMEOUT_S)
            except asyncio.TimeoutError:
                raise OSError("the root helper didn't answer") from None

    async def _exchange(self, request):
        loop = asyncio.get_running_loop()
        try:
            await loop.sock_sendall(self._sock, json.dumps(request).encode() + b"\n")
            while True:
                while b"\n" not in self._buf:
                    data = await loop.sock_recv(self._sock, 4096)
                    if not data:
                        raise ConnectionResetError
                    self._buf += data
                line, self._buf = self._buf.split(b"\n", 1)
                reply = json.loads(line)
                if reply["id"] == request["id"]:  # else a late answer to a request we gave up on
                    break
        except ConnectionError:
            self.close()
            raise OSError("the root helper stopped; restart Decky") from None
        if not reply["ok"]:
            raise OSError(reply["error"])
        return reply

    def close(self):
        self.alive = False
        self._sock.close()


class ButtonMapping:
    """The controller's button mapping, through its own root helper, and the saved profiles.

    Every method returns {"ok": True, ...} or {"ok": False, "error": ...} for the editor.
    """

    def __init__(self, sock):
        self.helper = HelperClient(sock) if sock else None
        product = controller_product() if sock else None
        self.device_name = product.name if product else None
        self.library = Library(os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "profiles"))

    async def ask(self, op, **args):
        if not self.helper:
            return {"ok": False, "error": "button mapping isn't available on this device"}
        try:
            reply = await self.helper.request(op, **args)
        except OSError as e:
            decky.logger.error(f"controller {op} failed: {e}")
            return {"ok": False, "error": str(e)}
        if op in ("apply", "reset"):
            decky.logger.info(f"controller {op} done" + (f" (permanent: {args['flash']})" if op == "apply" else ""))
        return reply

    async def load(self):
        reply = await self.ask("load")
        if reply["ok"]:
            await self.in_library(self.library.back_up_once, reply["config"])
        return reply

    async def in_library(self, action, *args):
        """Run a profile action (files, downloads) without holding up the fan loop."""
        try:
            result = await asyncio.get_running_loop().run_in_executor(None, action, *args)
        except (LibraryError, OSError) as e:
            decky.logger.warning(f"profiles: {e}")
            return {"ok": False, "error": str(e)}
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            return {"ok": False, "error": f"unusable configuration: {e!r}"}
        return {"ok": True, **(result or {})}

    def close(self):
        if self.helper:
            self.helper.close()


class Backend:
    def __init__(self, sock):
        self.helper = HelperClient(sock)
        self.fan_preset = "auto"
        self.auto_confirmed = False  # the fan was seen back on Auto; retried until then
        self.stopped = False  # no presets once nothing watches the temperature
        self.kind = self.hwmon = self.driver = self.rpm_path = None
        self.last_error = None
        self.missed_temps = 0
        self.safety_trips = 0
        self.last_safety = None
        self.task = None
        self.draw_samples = []
        self.charge_limit = None  # None = leave the EC/BIOS setting alone
        self.battery = None  # power_supply dir, for status/capacity
        self.charger = None  # name of the helper's charge-limit method
        self.charger_why_not = None
        self.charge_error = None

    # ---------- settings ----------
    @staticmethod
    def _settings_path():
        return os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "settings.json")

    def load(self):
        try:
            with open(self._settings_path()) as f:
                s = json.load(f)
            if s.get("fan_preset") in FAN_PRESETS:
                self.fan_preset = s["fan_preset"]
            if s.get("charge_limit") in CHARGE_LIMITS:
                self.charge_limit = int(s["charge_limit"])
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001 - settings must never block fan control
            decky.logger.warning(f"loading settings failed: {e}")

    def save(self):
        tmp = None
        try:
            os.makedirs(decky.DECKY_PLUGIN_SETTINGS_DIR, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=decky.DECKY_PLUGIN_SETTINGS_DIR, prefix=".settings-")
            with os.fdopen(fd, "w") as f:
                json.dump({"fan_preset": self.fan_preset, "charge_limit": self.charge_limit}, f)
            os.replace(tmp, self._settings_path())
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"saving settings failed: {e}")
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)

    # ---------- fan ----------
    async def apply_fan(self):
        if not self.hwmon:
            return
        preset = self.fan_preset
        try:
            reply = await self.helper.request("fan", preset=preset)
            if reply["note"]:
                decky.logger.warning(reply["note"])
            if reply["hwmon"] != self.hwmon:
                self.hwmon = reply["hwmon"]
                self.rpm_path = find_rpm_sensor(self.hwmon)
            if preset == "auto" and self.fan_preset == "auto":
                self.auto_confirmed = True
            self.last_error = None
        except OSError as e:
            msg = f"{preset}: {e}"
            if msg != self.last_error:
                decky.logger.error(f"applying fan preset {msg}")
            self.last_error = msg

    def choose_fan(self, preset):
        self.fan_preset = preset
        self.auto_confirmed = False
        self.missed_temps = 0
        self.save()

    async def check_fan(self):
        """Safety check, then re-assert: firmware or other tools can take control back."""
        if self.fan_preset == "auto":
            if not self.auto_confirmed:
                await self.apply_fan()
            return
        temp, sensor = read_hottest()
        if temp is None:
            _, temp = read_temps()
        self.missed_temps = self.missed_temps + 1 if temp is None else 0
        if temp is not None and temp >= SAFETY_TEMP_C:
            why = f"{temp:.0f}°C on {sensor or 'thermal_zone0'}"
        elif self.missed_temps >= MAX_MISSED_TEMPS:
            why = "no temperature readings"
        else:
            await self.apply_fan()
            return
        self.safety_trips += 1
        self.last_safety = f"{why} (preset {self.fan_preset})"
        decky.logger.warning(f"safety: {self.last_safety}; switching to Auto")
        self.choose_fan("auto")
        await self.apply_fan()
        await decky.emit("fan_safety", round(temp) if temp is not None else None)

    # ---------- battery ----------
    def sample_battery(self):
        draw = read_battery_draw()
        # Charging or unplugged since the last sample: start a fresh average.
        self.draw_samples = [] if draw is None else (self.draw_samples + [draw])[-BATTERY_AVG_WINDOW:]

    def battery_time_min(self):
        energy = read_battery_energy_wh()
        if not self.draw_samples or energy is None:
            return None
        avg = sum(self.draw_samples) / len(self.draw_samples)
        return round(energy / avg * 60) if avg > 0.5 else None

    async def read_charge_limit(self):
        if not self.charger:
            return None
        try:
            return (await self.helper.request("charge_read"))["limit"]
        except OSError:
            return None

    async def apply_charge_limit(self):
        """Write the saved limit if it differs (some firmware resets it on boot or resume)."""
        if not self.charger or self.charge_limit is None:
            return
        limit = self.charge_limit
        if await self.read_charge_limit() == limit:
            self.charge_error = None
            return
        try:
            await self.helper.request("charge", limit=limit)
            self.charge_error = None
            decky.logger.info(f"charge limit set to {limit}% via {self.charger}")
        except OSError as e:
            msg = f"{limit}%: {e}"
            if msg != self.charge_error:
                decky.logger.error(f"setting charge limit {msg}")
            self.charge_error = msg

    # ---------- lifecycle ----------
    async def enforce_loop(self):
        ticks = 0
        while True:
            # Temperature first, so nothing else can hold up the safety check.
            try:
                await self.check_fan()
            except Exception as e:  # noqa: BLE001
                decky.logger.error(f"fan loop error: {e}")
            try:
                self.sample_battery()
                if ticks % CHARGE_CHECK_TICKS == 0:
                    await self.apply_charge_limit()
            except Exception as e:  # noqa: BLE001
                decky.logger.error(f"battery loop error: {e}")
            ticks += 1
            await asyncio.sleep(ENFORCE_INTERVAL_S)

    async def start(self):
        info = await self.helper.request("info")
        self.kind, self.hwmon, self.driver = info["kind"], info["hwmon"], info["driver"]
        self.charger, self.charger_why_not = info["charger"], info["charger_why_not"]
        self.rpm_path = find_rpm_sensor(self.hwmon)
        bats = system_batteries()
        self.battery = bats[0] if bats else None
        decky.logger.info(f"voiddeck {decky.DECKY_PLUGIN_VERSION}: fan driver={self.driver} kind={self.kind} "
                          f"path={self.hwmon} rpm={self.rpm_path} charge_limit={self.charger or self.charger_why_not} "
                          f"uid={os.geteuid()}")
        self.load()
        if not self.stopped:
            self.task = asyncio.get_running_loop().create_task(self.enforce_loop())

    async def stop(self):
        # Never leave the fan pinned while the plugin isn't running to watch temps.
        self.stopped = True
        if self.task:
            self.task.cancel()
        self.fan_preset = "auto"  # not saved: the preset comes back on the next start
        await self.apply_fan()
        self.helper.close()  # the helper releases the fan itself if that failed, then exits
        decky.logger.info("voiddeck unloaded; fan returned to Auto")

    async def status(self):
        rpm = read_int(self.rpm_path) if self.rpm_path else None
        temp, _ = read_temps()
        hottest, sensor = read_hottest()
        pwm = self.hwmon if self.kind == "pwm" else None
        return {
            "fan_supported": self.hwmon is not None,
            "fan_driver": self.driver,
            "fan_preset": self.fan_preset,
            "fan_rpm": rpm,
            "temp_c": round(temp) if temp is not None else None,
            "version": decky.DECKY_PLUGIN_VERSION,
            "running_as_root": os.geteuid() == 0,
            "root_helper": self.helper.alive,
            "hottest": f"{hottest:.0f}°C ({sensor})" if hottest is not None else None,
            "safety_temp_c": round(SAFETY_TEMP_C),
            "sensors": {**read_sensors(), "battery_time_min": self.battery_time_min()},
            "safety_trips": self.safety_trips,
            "last_safety": self.last_safety,
            "last_error": self.last_error,
            "raw_mode": read_int(os.path.join(pwm, "pwm1_enable")) if pwm else None,
            "raw_pwm": read_int(os.path.join(pwm, "pwm1")) if pwm else None,
            "hwmon_path": self.hwmon,
            "hwmon_names": [(read_text(os.path.join(d, "name")) or "?") for d in hwmon_dirs()],
            "device": {"gpd": is_gpd(), "controller": BUTTONS.device_name},
            "battery": {
                "supported": self.charger is not None,
                "name": self.charger,
                "limit": self.charge_limit,
                "current_limit": await self.read_charge_limit(),
                "status": battery_status(self.battery),
                "charge_rate_w": battery_charge_rate_w(self.battery),
                "capacity": read_int(os.path.join(self.battery, "capacity")) if self.battery else None,
                "error": self.charge_error,
                "diagnostics": [] if self.charger else
                [d for d in (*battery_diagnostics(), self.charger_why_not, "DMI: " + " / ".join(dmi_model())) if d],
            },
        }


BACKEND = Backend(HELPER_SOCKET)
BUTTONS = ButtonMapping(CONTROLLER_SOCKET)
_started = False


class Plugin:
    """What the panel can call.

    Decky passes any method name it receives to this object, private and built-in ones
    included, so it holds no state (and __slots__ refuses new attributes).
    """

    __slots__ = ()

    async def get_status(self) -> dict:
        return await BACKEND.status()

    async def set_fan_preset(self, preset: str) -> bool:
        if not isinstance(preset, str) or preset not in FAN_PRESETS or not BACKEND.hwmon or BACKEND.stopped:
            return False
        BACKEND.choose_fan(preset)
        await BACKEND.apply_fan()
        return True

    async def set_charge_limit(self, limit: int) -> bool:
        if type(limit) is not int or limit not in CHARGE_LIMITS or not BACKEND.charger or BACKEND.stopped:
            return False
        BACKEND.charge_limit = limit
        BACKEND.save()
        await BACKEND.apply_charge_limit()
        return BACKEND.charge_error is None

    # ---------- button mapping ----------
    async def load_mapping(self) -> dict:
        return await BUTTONS.load()

    async def apply_mapping(self, config: dict, permanent: bool) -> dict:
        return await BUTTONS.ask("apply", config=config, flash=permanent)

    async def reset_mapping(self) -> dict:
        return await BUTTONS.ask("reset")

    async def get_mapping_log(self) -> dict:
        return await BUTTONS.ask("log")

    async def list_profiles(self) -> dict:
        return await BUTTONS.in_library(lambda: {"profiles": BUTTONS.library.names()})

    async def save_profile(self, name: str, config: dict) -> dict:
        return await BUTTONS.in_library(BUTTONS.library.save, name, config)

    async def load_profile(self, name: str, config: dict) -> dict:
        return await BUTTONS.in_library(BUTTONS.library.load, name, config)

    async def delete_profile(self, name: str) -> dict:
        return await BUTTONS.in_library(BUTTONS.library.delete, name)

    async def list_community_profiles(self, controller_type: int) -> dict:
        return await BUTTONS.in_library(lambda: {"profiles": BUTTONS.library.community_names(controller_type)})

    async def load_community_profile(self, controller_type: int, name: str, config: dict) -> dict:
        return await BUTTONS.in_library(BUTTONS.library.community_load, controller_type, name, config)

    async def _main(self):
        global _started
        if not _started:
            _started = True
            try:
                await BACKEND.start()
            except OSError as e:
                BACKEND.last_error = str(e)
                decky.logger.error(f"starting failed: {e}")

    async def _unload(self):
        if not BACKEND.stopped:
            await BACKEND.stop()
        BUTTONS.close()

    async def _uninstall(self):
        await self._unload()
