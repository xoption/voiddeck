"""Python port of libOpenWinControls (ControllerV1 / ControllerV2).

The wire protocol, offsets and quirks are intentionally kept identical to the C++ library so the
behavior matches the desktop OpenWinControls app. Layout of this file mirrors the C++ sources.
Edits from the panel go through changes.py, which checks them first.
"""
import struct
from typing import Callable, Dict, List, Optional, Tuple

from .hidraw import HidError, sleep as _real_sleep
from .keymaps import HID_USAGE, XINPUT_USAGE
from .resetbufs import V1_RESET, V2_RESET

HID_BY_NAME = {name: code for code, name in HID_USAGE.items()}
XINPUT_BY_NAME = {name: code for code, name in XINPUT_USAGE.items()}

# ---------------------------------------------------------------------------------------------
# Button tables (config u16 index of each button), see ControllerV1.cpp / ControllerV2.cpp
# ---------------------------------------------------------------------------------------------

_KBD_ORDER = [
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "START", "SELECT", "MENU", "A", "B", "X", "Y",
    "L1", "R1", "L2", "R2", "L3", "R3", "LANALOG_UP", "LANALOG_DOWN", "LANALOG_LEFT", "LANALOG_RIGHT",
]
_X_ORDER = [
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "START", "SELECT", "MENU", "A", "B", "X", "Y",
    "L1", "R1", "L2", "R2", "L3", "R3", "LANALOG_UP", "LANALOG_DOWN", "LANALOG_LEFT", "LANALOG_RIGHT",
    "RANALOG_UP", "RANALOG_DOWN", "RANALOG_LEFT", "RANALOG_RIGHT",
]

V1_BUTTONS: Dict[str, int] = {
    "KBD_" + n: i for i, n in enumerate([
        "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "A", "B", "X", "Y",
        "LANALOG_UP", "LANALOG_DOWN", "LANALOG_LEFT", "LANALOG_RIGHT",
        "L3", "R3", "START", "SELECT", "MENU", "L1", "R1", "L2", "R2",
    ])
}

V2_BUTTONS: Dict[str, int] = {"KBD_" + n: i for i, n in enumerate(_KBD_ORDER)}
V2_BUTTONS.update({"X_" + n: 40 + i for i, n in enumerate(_X_ORDER)})

ALL_BUTTONS = ["KBD_" + n for n in _KBD_ORDER] + ["X_" + n for n in _X_ORDER]

# ---------------------------------------------------------------------------------------------
# Feature flags (ControllerFeature.h)
# ---------------------------------------------------------------------------------------------

DEADZONE = "deadzone"
LEDS = "leds"
RUMBLE = "rumble"
XINPUT_MAPPING = "xinput"
BACK_BUTTON_4 = "bb4"

RUMBLE_NAMES = ["off", "low", "high"]
LED_NAMES = ["off", "solid", "breathe", "rotate"]
EMULATION_NAMES = {0: "xinput", 1: "keyboard_mouse", 2: "keyboard_special"}


class ProtocolError(Exception):
    pass


def u16_sum(data) -> int:
    return sum(data)


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(v)))


def find_hid_code(key: str) -> Optional[int]:
    return HID_BY_NAME.get(key.upper())


def find_xinput_code(key: str) -> Optional[int]:
    return XINPUT_BY_NAME.get(key.upper())


def key_name(code: int, allow_xinput: bool) -> str:
    if code in HID_USAGE:
        return HID_USAGE[code]
    if allow_xinput and code in XINPUT_USAGE:
        return XINPUT_USAGE[code]
    return ""


class Controller:
    """Common code of both protocol versions (Controller.cpp)."""

    controller_type = 0
    VID = 0x2F24
    PID = 0

    def __init__(self, transport, features: List[str], send_len: int, resp_len: int,
                 log: Optional[Callable[[str], None]] = None, sleep: Optional[Callable[[float], None]] = None):
        self.t = transport
        self.features = set(features)
        self.send_len = send_len
        self.resp_len = resp_len
        self.send = bytearray(send_len)
        self.resp = bytearray(resp_len)
        self.x_version: Tuple[int, int] = (0, 0)
        self.k_version: Tuple[int, int] = (0, 0)
        self._log = log
        self._sleep = sleep

    # -- helpers ------------------------------------------------------------------------------

    def log(self, msg: str) -> None:
        if self._log:
            self._log(msg)

    def _hex(self, data) -> str:
        return bytes(data).hex()

    def has_feature(self, feature: str) -> bool:
        return feature in self.features

    def _send_read_request(self) -> bool:
        sleep = self._sleep or _real_sleep

        self.log("send: " + self._hex(self.send))

        try:
            self.t.send_feature_report(bytes(self.send))
            sleep(0.05)
            self.resp = bytearray(self.t.get_input_report(1, self.resp_len))
        except HidError as e:
            self.log(str(e))
            return False

        self.log("recv: " + self._hex(self.resp))
        return True

    def _send_write_request(self) -> bool:
        self.log("send: " + self._hex(self.send))

        try:
            self.t.send_feature_report(bytes(self.send))
        except HidError as e:
            self.log(str(e))
            return False

        return True

    # Subclasses implement the rest ------------------------------------------------------------

    def read_version(self) -> bool: raise NotImplementedError
    def read_config(self) -> bool: raise NotImplementedError
    def write_config(self) -> bool: raise NotImplementedError
    def write_config_mem(self) -> bool: return self.write_config()
    def reset_config(self) -> bool: raise NotImplementedError
    def get_config(self) -> dict: raise NotImplementedError


# =============================================================================================
# Protocol V1
# =============================================================================================

_V1_READ, _V1_WRITE = 1, 2
_V1_INIT, _V1_RW, _V1_CHECKSUM, _V1_COMMIT = 0, 1, 2, 3


class ControllerV1(Controller):
    controller_type = 1
    PID = 0x135
    CONFIG_LEN = 128

    def __init__(self, transport, features, **kw):
        super().__init__(transport, features, 32, 64, **kw)
        self.cfg = bytearray(self.CONFIG_LEN)

    # -- low level ----------------------------------------------------------------------------

    def _prepare(self, mode: int, cmd: int, page: int = 0) -> None:
        s = self.send
        for i in range(len(s)):
            s[i] = 0

        s[0] = 1
        s[1] = 0xA5
        s[3] = 0x5A
        s[2] = (mode << 4) | cmd
        s[4] = ((mode ^ 0xF) << 4) | (cmd ^ 0xF)
        s[6] = page

    def _init_communication(self, mode: int) -> bool:
        self._prepare(mode, _V1_INIT)
        return self._send_read_request() and self.resp[8] == 0xAA

    def _checksum_valid(self, mode: int) -> bool:
        cfg_sum = u16_sum(self.cfg)

        self._prepare(mode, _V1_CHECKSUM)
        if not self._send_read_request():
            self.log("failed to get checksum")
            return False

        dev_sum = struct.unpack_from("<H", self.resp, 24)[0]
        if cfg_sum != dev_sum:
            self.log(f"checksum mismatch: {cfg_sum:x} != {dev_sum:x}")
            return False

        return True

    # -- public -------------------------------------------------------------------------------

    def read_version(self) -> bool:
        if not self._init_communication(_V1_READ):
            self.log("failed to init communication")
            return False

        self.x_version = (self.resp[9], self.resp[10])
        self.k_version = (self.resp[11], self.resp[12])
        return True

    def read_config(self) -> bool:
        if not self._init_communication(_V1_READ):
            self.log("failed to init communication")
            return False

        for page in range(2):
            self._prepare(_V1_READ, _V1_RW, page)
            if not self._send_read_request():
                self.log("failed to read config")
                return False

            self.cfg[page * 64:(page + 1) * 64] = self.resp[:64]

        return self._checksum_valid(_V1_READ)

    def write_config(self) -> bool:
        if not self._init_communication(_V1_WRITE):
            self.log("failed to init communication")
            return False

        for i in range(8):
            self._prepare(_V1_WRITE, _V1_RW, i)
            self.send[8:24] = self.cfg[i * 16:(i + 1) * 16]

            if not self._send_write_request():
                self.log("failed to write config")
                return False

        if not self._checksum_valid(_V1_WRITE):
            return False

        self._prepare(_V1_WRITE, _V1_COMMIT)
        if not self._send_write_request():
            self.log("failed to commit config to controller")
            return False

        return True

    def reset_config(self) -> bool:
        self.cfg[:] = V1_RESET
        return self.write_config()

    # -- accessors ----------------------------------------------------------------------------

    def _u16(self, idx: int) -> int:
        return struct.unpack_from("<H", self.cfg, idx * 2)[0]

    def _set_u16(self, idx: int, val: int) -> None:
        struct.pack_into("<H", self.cfg, idx * 2, val & 0xFFFF)

    def _i8(self, idx: int) -> int:
        return struct.unpack_from("<b", self.cfg, idx)[0]

    def _set_i8(self, idx: int, val: int) -> None:
        struct.pack_into("<b", self.cfg, idx, _clamp(val, -10, 10))

    @staticmethod
    def _bb_key_pos(num: int, slot: int) -> int:
        return (25 if num == 1 else 29) + _clamp(slot, 1, 4) - 1

    @staticmethod
    def _bb_time_pos(num: int, slot: int) -> int:
        return (40 if num == 1 else 44) + _clamp(slot, 1, 4) - 1

    def get_button(self, btn: str) -> str:
        if btn not in V1_BUTTONS:
            return ""
        code = self._u16(V1_BUTTONS[btn])
        name = key_name(code, False)
        if not name:
            self.log(f"failed to find key: {code:x}")
        return name

    def set_button(self, btn: str, key: str) -> bool:
        if btn not in V1_BUTTONS:
            return False
        code = find_hid_code(key)
        if code is None:
            return False
        self._set_u16(V1_BUTTONS[btn], code)
        return True

    def get_back_button(self, num: int, slot: int) -> str:
        code = self._u16(self._bb_key_pos(num, slot))
        name = key_name(code, False)
        if not name:
            self.log(f"failed to find key: {code:x}")
        return name

    def set_back_button(self, num: int, slot: int, key: str) -> bool:
        code = find_hid_code(key)
        if code is None:
            return False
        self._set_u16(self._bb_key_pos(num, slot), code)
        return True

    def get_back_button_start_time(self, num: int, slot: int) -> int:
        return self._u16(self._bb_time_pos(num, slot))

    def set_back_button_start_time(self, num: int, slot: int, ms: int) -> None:
        self._set_u16(self._bb_time_pos(num, slot), _clamp(ms, 0, 0x7FFE))

    # rumble ------------------------------------------------------------------------------------

    def get_rumble(self) -> str:
        v = self.cfg[66]
        return RUMBLE_NAMES[v] if v < len(RUMBLE_NAMES) else "unknown"

    def set_rumble(self, mode: str) -> None:
        if mode in RUMBLE_NAMES:
            self.cfg[66] = RUMBLE_NAMES.index(mode)

    # shoulder leds -----------------------------------------------------------------------------

    _LED_RAW = {"off": 0, "solid": 1, "breathe": 0x11, "rotate": 0x21}

    def get_led_mode(self) -> str:
        for name, raw in self._LED_RAW.items():
            if self.cfg[68] == raw:
                return name
        return "unknown"

    def set_led_mode(self, mode: str) -> None:
        if mode not in self._LED_RAW:
            return

        self.cfg[68] = self._LED_RAW[mode]
        # upstream quirk kept: colour is only writable for solid/breathe, so 'off' and
        # 'rotate' never touch it (setLedColor returns early for those modes)

    def get_led_color(self) -> Tuple[int, int, int]:
        return (self.cfg[69], self.cfg[70], self.cfg[71])

    def set_led_color(self, r: int, g: int, b: int) -> None:
        if self.cfg[68] in (0, 0x21):
            return
        self.cfg[69] = _clamp(r, 0, 255)
        self.cfg[70] = _clamp(g, 0, 255)
        self.cfg[71] = _clamp(b, 0, 255)

    # deadzone ----------------------------------------------------------------------------------

    def get_center(self, left: bool) -> int:
        return self._i8(72 if left else 74)

    def set_center(self, v: int, left: bool) -> None:
        self._set_i8(72 if left else 74, v)

    def get_boundary(self, left: bool) -> int:
        return self._i8(73 if left else 75)

    def set_boundary(self, v: int, left: bool) -> None:
        self._set_i8(73 if left else 75, v)

    # -- json model ---------------------------------------------------------------------------

    def get_config(self) -> dict:
        cfg = {
            "type": 1,
            "buttons": {b: self.get_button(b) for b in V1_BUTTONS},
            "backButtons": [],
            "rumble": self.get_rumble(),
        }

        for num, name in ((1, "L4"), (2, "R4")):
            cfg["backButtons"].append({
                "num": num,
                "name": name,
                "slots": [
                    {"key": self.get_back_button(num, s), "start": self.get_back_button_start_time(num, s)}
                    for s in (1, 2, 3)
                ],
                "macroStart": self.get_back_button_start_time(num, 4),
            })

        if self.has_feature(LEDS):
            cfg["led"] = {"mode": self.get_led_mode(), "color": list(self.get_led_color())}

        if self.has_feature(DEADZONE):
            cfg["deadzone"] = {
                "left": {"center": self.get_center(True), "boundary": self.get_boundary(True)},
                "right": {"center": self.get_center(False), "boundary": self.get_boundary(False)},
            }

        return cfg


# =============================================================================================
# Protocol V2
# =============================================================================================

(_V2_INIT1, _V2_INIT2, _V2_VERSION, _V2_READ, _V2_WRITE, _V2_CHECKSUM, _V2_CMD25, _V2_FLASH_LOCK,
 _V2_FLASH_UNLOCK, _V2_END) = (0x21, 0x2B, 0x41, 0x44, 0x43, 0x27, 0x25, 0x29, 0x2A, 0x22)

_INIT1_PACKET = bytes([
    0xA2, 0xA3, 0xA0, 0xA1, 0xA6, 0xA7, 0xA4, 0xA5, 0xBA, 0xBB, 0xB8, 0xB9, 0xBE, 0xBF, 0xBC, 0xBD,
    0xB2, 0xB3, 0xB0, 0xB1, 0xB6, 0xB7, 0xB4, 0xB5, 0x8A, 0x8B, 0x88, 0x89, 0x8E, 0x8F, 0x8C, 0x8D,
    0x82, 0x83, 0x80, 0x81, 0x86, 0x87, 0x84, 0x85, 0x9A, 0x9B, 0x98, 0x99, 0x9E, 0x9F, 0x9C, 0x9D,
    0x92, 0x93, 0x90, 0x91, 0x96, 0x97, 0x94, 0x95,
])
_INIT2_PACKET = bytes([0xD0, 0x07, 0x00, 0x00])


class ControllerV2(Controller):
    controller_type = 2
    PID = 0x137
    CONFIG_LEN = 1024
    HEADER = 12

    def __init__(self, transport, features, **kw):
        super().__init__(transport, features, 64, 64, **kw)
        self.cfg = bytearray(self.CONFIG_LEN)

    @property
    def data(self) -> memoryview:
        return memoryview(self.cfg)[self.HEADER:]

    # -- low level ----------------------------------------------------------------------------

    def _prepare(self, cmd: int, count: int = 0) -> None:
        s = self.send
        for i in range(len(s)):
            s[i] = 0

        s[0] = 1
        s[1] = cmd
        s[2] = count

    def _rejected(self) -> bool:
        return self.resp[8] == 0xE2

    def _valid_resp(self) -> bool:
        checksum = struct.unpack_from("<H", self.resp, 6)[0]
        return checksum == u16_sum(self.resp[8:self.resp_len])

    def _send_init(self, cmd: int, packet: bytes) -> bool:
        self._prepare(cmd, len(packet))
        self.send[8:8 + len(packet)] = packet
        struct.pack_into("<H", self.send, 6, u16_sum(packet) & 0xFFFF)
        return self._send_read_request() and self.resp[8] == 0xAA

    def _send_init1(self) -> bool:
        return self._send_init(_V2_INIT1, _INIT1_PACKET)

    def _send_init2(self) -> bool:
        return self._send_init(_V2_INIT2, _INIT2_PACKET)

    def _simple_cmd(self, cmd: int, what: str) -> bool:
        self._prepare(cmd)
        if not self._send_read_request() or self._rejected():
            self.log(f"failed {what}")
            return False
        return True

    def _send_cmd25(self) -> bool:
        if not self._send_init1():
            self.log("failed to init communication")
            return False

        self._prepare(_V2_CMD25, 4)
        self.send[6] = 4  # checksum
        self.send[9] = 4  # unk

        if not self._send_read_request() or self._rejected():
            self.log("failed cmd 25")
            return False

        return self._simple_cmd(_V2_END, "end cmd")

    def _mem_write_config(self) -> bool:
        if not self._send_init1():
            self.log("failed to init communication")
            return False

        # update header checksum
        csum = u16_sum(self.cfg[self.HEADER:]) & 0xFFFF
        struct.pack_into("<H", self.cfg, 4, csum)
        struct.pack_into("<H", self.cfg, 8, csum ^ 0xFFFF)

        self.log("config: " + self._hex(self.cfg))

        for i in range(0, self.CONFIG_LEN, 56):
            count = min(self.CONFIG_LEN - i, 56)

            self._prepare(_V2_WRITE, count)
            self.send[8:8 + count] = self.cfg[i:i + count]
            struct.pack_into("<H", self.send, 4, i)  # page index
            struct.pack_into("<H", self.send, 6, u16_sum(self.send[8:8 + count]) & 0xFFFF)

            if not self._send_write_request():
                self.log("failed to write config")
                return False

        return self._checksum_valid()

    def _flash_config(self) -> bool:
        sleep = self._sleep or _real_sleep

        if not self._send_init1() or not self._send_init2():
            self.log("failed to init communication")
            return False

        if not self._simple_cmd(_V2_FLASH_LOCK, "flash lock cmd"):
            return False

        sleep(0.5)

        return self._simple_cmd(_V2_FLASH_UNLOCK, "flash unlock cmd") and self._simple_cmd(_V2_END, "end cmd")

    def _checksum_valid(self) -> bool:
        cfg_sum = u16_sum(self.cfg)

        self._prepare(_V2_CHECKSUM, 2)
        self.send[6] = 4  # checksum
        self.send[9] = 4  # unk

        if not self._send_read_request() or self._rejected():
            self.log("failed to get checksum")
            return False

        dev_sum = struct.unpack_from("<H", self.resp, 10)[0]
        if (cfg_sum & 0xFFFF) != dev_sum:
            self.log(f"checksum mismatch: {cfg_sum:x} != {dev_sum:x}")
            return False

        return self._simple_cmd(_V2_END, "end cmd")

    # -- public -------------------------------------------------------------------------------

    def read_version(self) -> bool:
        if not self._send_init1() or not self._send_init2():
            self.log("failed to init communication")
            return False

        self._prepare(_V2_VERSION)
        if not self._send_read_request() or self._rejected() or not self._valid_resp():
            return False

        self.x_version = (self.resp[10], self.resp[11])
        self.k_version = (self.resp[12], self.resp[13])
        return True

    def read_config(self) -> bool:
        if not self._send_init1() or not self._send_init2():
            self.log("failed to init communication")
            return False

        self._prepare(_V2_READ, 2)
        self.send[6] = 4  # checksum
        self.send[9] = 4  # unk

        if not self._send_write_request():
            self.log("failed to request config data")
            return False

        i = 0
        while i < self.CONFIG_LEN:
            try:
                self.resp = bytearray(self.t.get_input_report(1, self.resp_len))
            except HidError as e:
                self.log(str(e))
                return False

            self.log("recv: " + self._hex(self.resp))

            if self._rejected():
                self.log("failed to read: internal error")
                return False
            if not self._valid_resp():
                self.log("corrupted packet received, checksum failed")
                return False

            n = self.resp[2]
            if n == 0 or n > self.resp_len - 8:
                self.log(f"invalid packet length: {n}")
                return False

            n = min(n, self.CONFIG_LEN - i)
            self.cfg[i:i + n] = self.resp[8:8 + n]
            i += n

        if not self._send_init2():
            self.log("failed to init checksum")
            return False

        return self._checksum_valid()

    def write_config(self) -> bool:
        return self._mem_write_config() and self._send_cmd25() and self._flash_config()

    def write_config_mem(self) -> bool:
        return self._mem_write_config()

    def reset_config(self) -> bool:
        # v2 has some kind of reset sequence, but this should do for most cases
        self.cfg[self.HEADER:] = V2_RESET
        return self.write_config()

    # -- accessors ----------------------------------------------------------------------------

    def _u16(self, idx: int) -> int:
        return struct.unpack_from("<H", self.cfg, self.HEADER + idx * 2)[0]

    def _set_u16(self, idx: int, val: int) -> None:
        struct.pack_into("<H", self.cfg, self.HEADER + idx * 2, val & 0xFFFF)

    def _d(self, idx: int) -> int:
        return self.cfg[self.HEADER + idx]

    def _set_d(self, idx: int, val: int) -> None:
        self.cfg[self.HEADER + idx] = val & 0xFF

    def _di8(self, idx: int) -> int:
        return struct.unpack_from("<b", self.cfg, self.HEADER + idx)[0]

    def _set_di8(self, idx: int, val: int) -> None:
        struct.pack_into("<b", self.cfg, self.HEADER + idx, _clamp(val, -10, 10))

    def get_emulation_mode(self) -> str:
        return EMULATION_NAMES.get(self._d(959), "unknown")

    def get_button(self, btn: str) -> str:
        if btn not in V2_BUTTONS:
            return ""
        code = self._u16(V2_BUTTONS[btn])
        name = key_name(code, True)
        if not name:
            self.log(f"failed to find key: {code:x}")
        return name

    def set_button(self, btn: str, key: str) -> bool:
        if btn not in V2_BUTTONS:
            return False
        code = find_xinput_code(key) if btn.startswith("X_") else find_hid_code(key)
        if code is None:
            return False
        self._set_u16(V2_BUTTONS[btn], code)
        return True

    @staticmethod
    def _bb_mode_idx(num: int) -> int:
        return 160 + (num - 1) * 196

    @staticmethod
    def _bb_key_pos(num: int, slot: int) -> int:
        return 82 + (num - 1) * 98 + (slot - 1) * 3

    def get_back_button(self, num: int, slot: int) -> str:
        code = self._u16(self._bb_key_pos(num, slot))
        name = key_name(code, True)
        if not name:
            self.log(f"failed to find key: {code:x}")
        return name

    def set_back_button(self, num: int, slot: int, key: str) -> bool:
        code = find_hid_code(key)
        if code is None:
            code = find_xinput_code(key)
        if code is None:
            return False
        self._set_u16(self._bb_key_pos(num, slot), code)
        return True

    def get_back_button_active_slots(self, num: int) -> int:
        return self._d(self._bb_mode_idx(num) + 1)

    def set_back_button_active_slots(self, num: int, count: int) -> None:
        self._set_d(self._bb_mode_idx(num) + 1, _clamp(count, 0, 32))

    def get_back_button_start_time(self, num: int, slot: int) -> int:
        return self._u16(self._bb_key_pos(num, slot) + 1)

    def set_back_button_start_time(self, num: int, slot: int, ms: int) -> None:
        self._set_u16(self._bb_key_pos(num, slot) + 1, _clamp(ms, 0, 0xFFFF))

    def get_back_button_hold_time(self, num: int, slot: int) -> int:
        return self._u16(self._bb_key_pos(num, slot) + 2)

    def set_back_button_hold_time(self, num: int, slot: int, ms: int) -> None:
        self._set_u16(self._bb_key_pos(num, slot) + 2, _clamp(ms, 0, 0xFFFF))

    def get_rumble(self) -> str:
        v = self._d(944)
        return RUMBLE_NAMES[v] if v < len(RUMBLE_NAMES) else "unknown"

    def set_rumble(self, mode: str) -> None:
        if mode in RUMBLE_NAMES:
            self._set_d(944, RUMBLE_NAMES.index(mode))

    def get_center(self, left: bool) -> int:
        return self._di8(949 if left else 951)

    def set_center(self, v: int, left: bool) -> None:
        self._set_di8(949 if left else 951, v)

    def get_boundary(self, left: bool) -> int:
        return self._di8(950 if left else 952)

    def set_boundary(self, v: int, left: bool) -> None:
        self._set_di8(950 if left else 952, v)

    # -- json model ---------------------------------------------------------------------------

    def _back_button_nums(self) -> List[Tuple[int, str]]:
        nums = [(1, "L4"), (2, "R4")]
        if self.has_feature(BACK_BUTTON_4):
            nums.append((4, "R5"))
        return nums

    def get_config(self) -> dict:
        cfg = {
            "type": 2,
            "emulationMode": self.get_emulation_mode(),
            "buttons": {b: self.get_button(b) for b in V2_BUTTONS},
            "backButtons": [],
            "rumble": self.get_rumble(),
        }

        for num, name in self._back_button_nums():
            cfg["backButtons"].append({
                "num": num,
                "name": name,
                "active": self.get_back_button_active_slots(num),
                "slots": [
                    {
                        "key": self.get_back_button(num, s),
                        "start": self.get_back_button_start_time(num, s),
                        "hold": self.get_back_button_hold_time(num, s),
                    }
                    for s in range(1, 33)
                ],
            })

        if self.has_feature(DEADZONE):
            cfg["deadzone"] = {
                "left": {"center": self.get_center(True), "boundary": self.get_boundary(True)},
                "right": {"center": self.get_center(False), "boundary": self.get_boundary(False)},
            }

        return cfg
