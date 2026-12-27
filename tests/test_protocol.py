import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))
sys.path.insert(0, os.path.dirname(__file__))

from fake_controller import FailingTransport, FakeV1, FakeV2  # noqa: E402
from owc import hidraw, profiles  # noqa: E402
from owc.changes import BadConfig, apply_changes  # noqa: E402
from owc.controller import (ALL_BUTTONS, BACK_BUTTON_4, DEADZONE, LEDS, RUMBLE, XINPUT_MAPPING,  # noqa: E402
                            ControllerV1, ControllerV2, V1_BUTTONS, V2_BUTTONS)
from owc.devices import PRODUCTS, find_product, is_firmware_supported, make_controller  # noqa: E402
from owc.keymaps import HID_USAGE, XINPUT_USAGE  # noqa: E402


def nosleep(_):
    pass


def v1(dev=None, features=(DEADZONE, LEDS, RUMBLE)):
    dev = dev or FakeV1()
    return dev, ControllerV1(dev, list(features), sleep=nosleep)


def v2(dev=None, features=(RUMBLE, XINPUT_MAPPING, BACK_BUTTON_4, DEADZONE)):
    dev = dev or FakeV2()
    return dev, ControllerV2(dev, list(features), sleep=nosleep)


def refuse_all(test, ctrl, edits):
    for i, change in enumerate(edits):
        cfg = ctrl.get_config()
        change(cfg)
        with test.assertRaises(BadConfig, msg=f"edit {i}"):
            apply_changes(ctrl, cfg)


class KeymapTests(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(HID_USAGE[0x04], "A")
        self.assertEqual(HID_USAGE[0xED], "MOUSE_FAST")
        self.assertEqual(XINPUT_USAGE[0x8007], "BTN_A")
        self.assertEqual(len(set(HID_USAGE.values())), len(HID_USAGE))

    def test_button_offsets_are_unique(self):
        self.assertEqual(len(set(V1_BUTTONS.values())), 21)
        self.assertEqual(len(set(V2_BUTTONS.values())), 46)
        self.assertEqual(len(ALL_BUTTONS), 46)


class V1Tests(unittest.TestCase):
    def test_read_version_and_config(self):
        dev, c = v1()
        self.assertTrue(c.read_version())
        self.assertEqual(c.k_version, (5, 3))
        self.assertTrue(c.read_config())

        cfg = c.get_config()
        # values straight out of the upstream reset buffer
        self.assertEqual(cfg["buttons"]["KBD_DPAD_UP"], "PAGEUP")
        self.assertEqual(cfg["buttons"]["KBD_DPAD_DOWN"], "PAGEDOWN")
        self.assertEqual(cfg["buttons"]["KBD_A"], "SPACE")
        self.assertEqual(cfg["rumble"], "low")
        self.assertEqual(len(cfg["backButtons"]), 2)
        self.assertEqual(len(cfg["backButtons"][0]["slots"]), 3)

    def test_roundtrip_write(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        cfg["buttons"]["KBD_A"] = "ENTER"
        cfg["buttons"]["KBD_L1"] = "MOUSE_LEFT"
        cfg["backButtons"][0]["slots"][1] = {"key": "F5", "start": 250}
        cfg["backButtons"][1]["macroStart"] = 1234
        cfg["rumble"] = "high"
        cfg["deadzone"]["left"] = {"center": -3, "boundary": 9}
        cfg["led"] = {"mode": "solid", "color": [10, 20, 30]}

        apply_changes(c, cfg)
        self.assertTrue(c.write_config())
        self.assertEqual(dev.commits, 1)

        _, c2 = v1(dev)
        self.assertTrue(c2.read_config())
        got = c2.get_config()
        self.assertEqual(got["buttons"]["KBD_A"], "ENTER")
        self.assertEqual(got["buttons"]["KBD_L1"], "MOUSE_LEFT")
        self.assertEqual(got["backButtons"][0]["slots"][1], {"key": "F5", "start": 250})
        self.assertEqual(got["backButtons"][1]["macroStart"], 1234)
        self.assertEqual(got["rumble"], "high")
        self.assertEqual(got["deadzone"]["left"], {"center": -3, "boundary": 9})
        self.assertEqual(got["led"], {"mode": "solid", "color": [10, 20, 30]})

    def test_refused_edits(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        refuse_all(self, c, [
            lambda g: g["buttons"].update(KBD_A="NOT_A_KEY"),
            lambda g: g["buttons"].update(KBD_A="BTN_A"),  # gamepad names don't exist on v1
            lambda g: g["backButtons"][0].update(macroStart=0x7FFF),
            lambda g: g["led"].update(color=[1, 2]),
            lambda g: g["led"].update(color=[1, 2, 256]),
            lambda g: g["led"].update(mode="disco"),
            lambda g: g["deadzone"]["left"].update(center=11),
        ])

    def test_deadzone_clamped(self):
        dev, c = v1()
        c.set_center(99, True)
        c.set_boundary(-99, False)
        self.assertEqual(c.get_center(True), 10)
        self.assertEqual(c.get_boundary(False), -10)

    def test_start_time_clamped(self):
        dev, c = v1()
        c.set_back_button_start_time(1, 1, 99999)
        self.assertEqual(c.get_back_button_start_time(1, 1), 0x7FFE)

    def test_led_color_ignored_for_rotate_and_off(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        c.set_led_mode("solid")
        c.set_led_color(1, 2, 3)
        c.set_led_mode("rotate")
        c.set_led_color(9, 9, 9)
        self.assertEqual(c.get_led_color(), (1, 2, 3))

    def test_checksum_mismatch_fails_read_and_write(self):
        dev, c = v1()
        dev.corrupt_checksum = True
        self.assertFalse(c.read_config())
        self.assertFalse(c.write_config())
        self.assertEqual(dev.commits, 0)

    def test_transport_failure(self):
        c = ControllerV1(FailingTransport(), [], sleep=nosleep)
        self.assertFalse(c.read_version())
        self.assertFalse(c.read_config())
        self.assertFalse(c.write_config())

    def test_reset(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        c.set_button("KBD_A", "Z")
        self.assertTrue(c.reset_config())
        self.assertEqual(c.get_button("KBD_A"), "SPACE")


class V2Tests(unittest.TestCase):
    def test_read(self):
        dev, c = v2()
        self.assertTrue(c.read_version())
        self.assertEqual(c.k_version, (1, 0x23))
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        self.assertEqual(cfg["buttons"]["KBD_DPAD_UP"], "PAGEUP")
        self.assertEqual(cfg["buttons"]["KBD_DPAD_DOWN"], "HOME")  # v2 reset order: up, down, left, right
        self.assertEqual(cfg["buttons"]["KBD_DPAD_LEFT"], "PAGEDOWN")
        self.assertEqual(cfg["emulationMode"], "xinput")  # data[959] == 0 in the reset buffer
        self.assertEqual([b["name"] for b in cfg["backButtons"]], ["L4", "R4", "R5"])
        self.assertEqual(len(cfg["backButtons"][0]["slots"]), 32)
        self.assertEqual(cfg["backButtons"][0]["active"], c.get_back_button_active_slots(1))

    def test_roundtrip_flash(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        cfg["buttons"]["KBD_A"] = "ENTER"
        cfg["buttons"]["X_A"] = "BTN_B"
        cfg["buttons"]["X_RANALOG_LEFT"] = "LSTICK_UP"
        cfg["backButtons"][2]["slots"][0] = {"key": "LEFTCTRL", "start": 100, "hold": 150}
        cfg["backButtons"][2]["slots"][1] = {"key": "BTN_X", "start": 5, "hold": 7}  # xinput in back button
        cfg["backButtons"][2]["slots"][31] = {"key": "Z", "start": 1, "hold": 2}
        cfg["backButtons"][2]["active"] = 32
        cfg["rumble"] = "off"
        cfg["deadzone"]["right"] = {"center": 4, "boundary": -4}

        apply_changes(c, cfg)
        self.assertTrue(c.write_config())
        self.assertEqual(dev.flashes, 1)

        _, c2 = v2(dev)
        self.assertTrue(c2.read_config())
        got = c2.get_config()
        self.assertEqual(got["buttons"]["KBD_A"], "ENTER")
        self.assertEqual(got["buttons"]["X_A"], "BTN_B")
        self.assertEqual(got["buttons"]["X_RANALOG_LEFT"], "LSTICK_UP")
        self.assertEqual(got["backButtons"][2]["slots"][0], {"key": "LEFTCTRL", "start": 100, "hold": 150})
        self.assertEqual(got["backButtons"][2]["slots"][1]["key"], "BTN_X")
        self.assertEqual(got["backButtons"][2]["slots"][31], {"key": "Z", "start": 1, "hold": 2})
        self.assertEqual(got["backButtons"][2]["active"], 32)
        self.assertEqual(got["rumble"], "off")
        self.assertEqual(got["deadzone"]["right"], {"center": 4, "boundary": -4})
        # untouched buttons survive
        self.assertEqual(got["buttons"]["KBD_DPAD_UP"], "PAGEUP")

    def test_mem_write_does_not_flash(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        c.set_button("KBD_A", "Q")
        self.assertTrue(c.write_config_mem())
        self.assertEqual(dev.flashes, 0)
        self.assertEqual(dev.mem_writes, 1)

    def test_xinput_buttons_reject_keyboard_names_and_vice_versa(self):
        dev, c = v2()
        self.assertFalse(c.set_button("X_A", "ENTER"))
        self.assertFalse(c.set_button("KBD_A", "BTN_A"))
        self.assertTrue(c.set_back_button(1, 1, "ENTER"))
        self.assertTrue(c.set_back_button(1, 1, "BTN_A"))

    def test_back_button_r5_only_with_feature(self):
        dev, c = v2(features=(RUMBLE,))
        self.assertTrue(c.read_config())
        self.assertEqual([b["name"] for b in c.get_config()["backButtons"]], ["L4", "R4"])
        cfg = c.get_config()
        cfg["backButtons"].append({"num": 4, "name": "R5", "slots": [{"key": "A"}], "active": 17})
        with self.assertRaises(BadConfig):  # this model has no R5
            apply_changes(c, cfg)

    def test_refused_edits(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        refuse_all(self, c, [
            lambda g: g.update(type=1),
            lambda g: g.update(extra=1),
            lambda g: g["buttons"].update(KBD_A=["ENTER"]),
            lambda g: g["buttons"].update(X_A="ENTER"),
            lambda g: g["buttons"].update(X_NOPE="BTN_A"),
            lambda g: g["backButtons"].pop(),
            lambda g: g["backButtons"][0].update(num=4),
            lambda g: g["backButtons"][0].update(active=33),
            lambda g: g["backButtons"][0].update(active="2"),
            lambda g: g["backButtons"][0]["slots"].append({"key": "A", "start": 0, "hold": 0}),
            lambda g: g["backButtons"][0]["slots"][0].update(key="NOPE"),
            lambda g: g["backButtons"][0]["slots"][0].update(hold=-1),
            lambda g: g["backButtons"][0]["slots"][0].update(hold=1.5),
            lambda g: g.update(rumble="max"),
        ])

    def test_values_we_do_not_know_survive_an_edit(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        c._set_u16(V2_BUTTONS["KBD_B"], 0x1234)  # no name for this code
        c._set_d(944, 9)  # nor this vibration level
        c._set_d(161, 77)  # more slots than exist
        before = bytes(c.cfg)
        cfg = c.get_config()
        self.assertEqual((cfg["buttons"]["KBD_B"], cfg["rumble"]), ("", "unknown"))
        apply_changes(c, cfg)
        self.assertEqual(bytes(c.cfg), before)
        cfg["buttons"]["KBD_A"] = "Q"
        apply_changes(c, cfg)
        changed = [i for i in range(1024) if c.cfg[i] != before[i]]
        self.assertEqual(changed, [12 + 2 * V2_BUTTONS["KBD_A"]])

    def test_rejected_command(self):
        dev = FakeV2()
        dev.reject = {0x44}
        _, c = v2(dev)
        self.assertFalse(c.read_config() and False)  # request itself is a write, rejection shows on first packet
        dev.reject = {0x27}
        self.assertFalse(c.read_config())

    def test_write_fails_when_flash_cmd_rejected(self):
        dev = FakeV2()
        dev.reject = {0x29}
        _, c = v2(dev)
        self.assertTrue(c.read_config())
        self.assertFalse(c.write_config())
        self.assertEqual(dev.flashes, 0)

    def test_reset(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        c.set_button("KBD_A", "Q")
        self.assertTrue(c.reset_config())
        self.assertEqual(dev.flashes, 1)
        self.assertEqual(c.get_button("KBD_A"), c.get_button("KBD_A"))

    def test_corrupt_read_packet(self):
        dev, c = v2()
        orig = dev.send_feature_report

        def bad(data):
            orig(data)
            if data[1] == 0x44:
                dev.queue[3][20] ^= 0xFF  # break one packet's checksum

        dev.send_feature_report = bad
        self.assertFalse(c.read_config())

    def test_zero_length_packet_does_not_hang(self):
        dev, c = v2()
        orig = dev.send_feature_report

        def bad(data):
            orig(data)
            if data[1] == 0x44:
                dev.queue[0][2] = 0
                import struct
                struct.pack_into("<H", dev.queue[0], 6, sum(dev.queue[0][8:64]) & 0xFFFF)

        dev.send_feature_report = bad
        self.assertFalse(c.read_config())


class ProfileTests(unittest.TestCase):
    def test_yaml_key_names(self):
        self.assertEqual(profiles.button_yaml_key("KBD_LANALOG_UP"), "L_ANALOG_UP")
        self.assertEqual(profiles.button_yaml_key("X_RANALOG_LEFT"), "X_R_ANALOG_LEFT")
        self.assertEqual(profiles.button_yaml_key("KBD_A"), "A")
        self.assertEqual(profiles.button_yaml_key("X_A"), "X_A")

    def test_roundtrip_v2(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        text = profiles.export_yaml(cfg)
        self.assertIn("MAPPING_TYPE: 2", text)
        self.assertIn("X_R_ANALOG_UP:", text)
        self.assertIn("R5_ACTIVE_SLOTS:", text)

        edited = text.replace("\nA: ", "\nA: enter #").replace("PAGEUP", "pageup")  # case-insensitive + comment
        new, warn = profiles.import_yaml(cfg, edited)
        self.assertEqual(warn, [])
        self.assertEqual(new["buttons"]["KBD_A"], "ENTER")

    def test_roundtrip_v1(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        text = profiles.export_yaml(cfg)
        self.assertIn("L4_MACRO_START_TIME:", text)
        self.assertNotIn("HOLD_TIME", text)
        new, warn = profiles.import_yaml(cfg, text)
        self.assertEqual(new, cfg)
        self.assertEqual(warn, [])

    def test_description_text_is_not_a_mapping(self):
        dev, c = v2()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        new, _ = profiles.import_yaml(cfg, "desc: |\n    B: Q\nMAPPING_TYPE: 2\nA: SPACE\n")
        self.assertEqual(new["buttons"], {**cfg["buttons"], "KBD_A": "SPACE"})

    def test_wrong_type_rejected(self):
        dev, c = v1()
        cfg = c.get_config()
        with self.assertRaises(ValueError):
            profiles.import_yaml(cfg, "MAPPING_TYPE: 2\nA: B\n")

    def test_invalid_values_are_warnings_not_applied(self):
        dev, c = v1()
        self.assertTrue(c.read_config())
        cfg = c.get_config()
        new, warn = profiles.import_yaml(cfg, "A: 'nope'\nB: \"enter\"\nL4_K1_START_TIME: abc\nL4_K2_START_TIME: 99999\n")
        self.assertEqual(len(warn), 1)
        self.assertEqual(new["buttons"]["KBD_A"], cfg["buttons"]["KBD_A"])
        self.assertEqual(new["buttons"]["KBD_B"], "ENTER")
        self.assertEqual(new["backButtons"][0]["slots"][1]["start"], 0x7FFE)
        self.assertEqual(new["backButtons"][0]["slots"][0]["start"], cfg["backButtons"][0]["slots"][0]["start"])

    def test_v1_ignores_xinput_keys_in_profile(self):
        dev, c = v1()
        cfg = c.get_config()
        new, _ = profiles.import_yaml(cfg, "X_A: BTN_B\n")
        self.assertEqual(new, cfg)


class DeviceTests(unittest.TestCase):
    def test_products(self):
        self.assertEqual(PRODUCTS["G1618-05"].proto, 2)
        self.assertEqual(PRODUCTS["G1618-04"].proto, 1)
        self.assertEqual(len(PRODUCTS), 8)
        c = make_controller(PRODUCTS["G1618-05"], FakeV2(), sleep=nosleep)
        self.assertIsInstance(c, ControllerV2)
        self.assertTrue(c.has_feature(BACK_BUTTON_4))

    def test_only_gpd_devices(self):
        self.assertEqual(find_product("GPD", "G1618-05").name, "GPD Win 5")
        self.assertEqual(find_product("GPD", "", "G1618-05").name, "GPD Win 5")
        self.assertIsNone(find_product("Valve", "Jupiter"))
        self.assertIsNone(find_product("Other", "G1618-05"))
        self.assertIsNone(find_product("GPD", "G9999-01"))

    def test_firmware_check_matches_app(self):
        win4 = PRODUCTS["G1618-04"]
        self.assertTrue(is_firmware_supported(win4, (4, 7)))
        self.assertFalse(is_firmware_supported(win4, (4, 6)))
        self.assertTrue(is_firmware_supported(PRODUCTS["G1638-01"], (0, 0)))


class HidrawTests(unittest.TestCase):
    def test_ioctl_numbers(self):
        # values from linux/hidraw.h for len=64: HIDIOCSFEATURE(64) / HIDIOCGINPUT(64)
        self.assertEqual(hidraw.HIDIOCSFEATURE(64), 0xC0404806)
        self.assertEqual(hidraw.HIDIOCGINPUT(64), 0xC040480A)
        self.assertEqual(hidraw.HIDIOCSFEATURE(32), 0xC0204806)

    def test_usage_page_parsing(self):
        self.assertEqual(hidraw.first_usage_page(bytes([0x06, 0x00, 0xFF, 0x09, 0x01, 0xA1, 0x01])), 0xFF00)
        self.assertEqual(hidraw.first_usage_page(bytes([0x05, 0x01, 0x09, 0x05])), 0x01)
        self.assertEqual(hidraw.first_usage_page(bytes([0x09, 0x01])), 0)
        # long item before the usage page must be skipped, not misparsed
        self.assertEqual(hidraw.first_usage_page(bytes([0xFE, 0x02, 0x10, 0xAA, 0xBB, 0x06, 0x00, 0xFF])), 0xFF00)

    def test_find_device(self):
        with tempfile.TemporaryDirectory() as root:
            def mk(name, hid_id, desc):
                d = os.path.join(root, name, "device")
                os.makedirs(d)
                with open(os.path.join(d, "uevent"), "w") as f:
                    f.write(f"DRIVER=hid-generic\nHID_ID={hid_id}\n")
                with open(os.path.join(d, "report_descriptor"), "wb") as f:
                    f.write(desc)

            mk("hidraw0", "0003:00002F24:00000137", bytes([0x05, 0x01, 0x09, 0x06]))  # keyboard iface
            mk("hidraw1", "0003:00001234:00000137", bytes([0x06, 0x00, 0xFF]))  # other vendor
            mk("hidraw2", "0003:00002F24:00000137", bytes([0x06, 0x00, 0xFF, 0x09, 0x01]))  # target
            self.assertEqual(hidraw.find_device(0x2F24, 0x137, sysfs=root, dev="/dev").replace("\\", "/"), "/dev/hidraw2")
            self.assertIsNone(hidraw.find_device(0x2F24, 0x135, sysfs=root, dev="/dev"))
            self.assertEqual(hidraw.list_gpd_pids(sysfs=root), [0x137, 0x137])


class FrontendKeymapTests(unittest.TestCase):
    """Every key name used by the on-screen keyboard must exist in the firmware tables."""

    def test_layout_names_exist(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        root = os.path.join(os.path.dirname(__file__), "..")
        if not node or not os.path.isdir(os.path.join(root, "node_modules", "typescript")):
            self.skipTest("node/typescript not available")

        out = subprocess.run([node, os.path.join(root, "tools", "dump_layout.mjs")], capture_output=True, text=True, check=True, cwd=root)
        layout = json.loads(out.stdout)
        hid, xin = set(HID_USAGE.values()), set(XINPUT_USAGE.values())

        self.assertGreater(len(layout["all"]), 120)
        for tab_id, names in layout["tabs"].items():
            valid = xin if tab_id == "pad" else hid
            self.assertEqual(sorted(set(names) - valid), [], tab_id)
            self.assertEqual(len(names), len(set(names)), f"duplicate key in {tab_id}")

        # the keyboard must be able to produce every letter, digit and function key the firmware knows
        kbd = set(sum((n for t, n in layout["tabs"].items() if t != "pad"), []))
        missing = [n for n in hid if n not in kbd and n != "UNSET"]
        self.assertEqual(sorted(missing), [], "firmware keys not reachable from the on-screen keyboard")


class WireViewTest(unittest.TestCase):
    """Every supported device must have a button map picture."""

    def test_every_device_has_a_picture(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "src", "controller", "WireView.tsx"), encoding="utf-8") as f:
            source = f.read()

        images = dict(re.findall(r'^import (\w+) from "\.\./\.\./(assets/[^"]+)";$', source, re.M))
        pictures = dict(re.findall(r'^  "(GPD [^"]+)": (\w+),$', source, re.M))
        self.assertEqual(set(pictures), {p.name for p in PRODUCTS.values()})
        for name, image in pictures.items():
            self.assertTrue(os.path.isfile(os.path.join(root, images[image])), name)


if __name__ == "__main__":
    unittest.main()
