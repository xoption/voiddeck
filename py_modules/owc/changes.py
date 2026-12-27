"""Applies an edited config from the panel to a Controller's buffer.

The helper that calls this runs as root and the config comes from the unprivileged plugin, so
every value is checked. Only values that differ from the controller's own are touched: a value the
controller holds but we don't know (shown as "" or "unknown") survives an edit elsewhere.
Nothing is sent to the controller here, so a refused config changes nothing.
"""
from .controller import LED_NAMES, RUMBLE_NAMES, Controller

MAX_TIME_V1 = 0x7FFE
MAX_TIME_V2 = 0xFFFF


class BadConfig(Exception):
    pass


def _changed(new: dict, old: dict, what: str):
    """Yield (name, value) for every entry of `new` that differs from `old`."""
    if not isinstance(new, dict):
        raise BadConfig(f"{what}: not a mapping")
    for name, value in new.items():
        if name not in old:
            raise BadConfig(f"{what}: unknown entry {name!r}")
        if value != old[name] or type(value) is not type(old[name]):
            yield name, value


def _int(value, lo: int, hi: int, what: str) -> int:
    if type(value) is not int or not lo <= value <= hi:
        raise BadConfig(f"{what}: {value!r} is not between {lo} and {hi}")
    return value


def _choice(value, names, what: str) -> str:
    if not isinstance(value, str) or value not in names:
        raise BadConfig(f"{what}: unknown value {value!r}")
    return value


def _apply_slot(ctrl: Controller, num: int, i: int, new, old: dict, what: str) -> None:
    max_time = MAX_TIME_V1 if ctrl.controller_type == 1 else MAX_TIME_V2
    for field, value in _changed(new, old, what):
        if field == "key":
            if not isinstance(value, str) or not ctrl.set_back_button(num, i, value):
                raise BadConfig(f"{what}: unknown key {value!r}")
        elif field == "start":
            ctrl.set_back_button_start_time(num, i, _int(value, 0, max_time, what))
        else:
            ctrl.set_back_button_hold_time(num, i, _int(value, 0, max_time, what))


def _apply_back_button(ctrl: Controller, new, old: dict) -> None:
    num, what = old["num"], f"back button {old['name']}"
    for field, value in _changed(new, old, what):
        if field == "slots":
            if not isinstance(value, list) or len(value) != len(old["slots"]):
                raise BadConfig(f"{what}: wrong number of slots")
            for i, (slot, old_slot) in enumerate(zip(value, old["slots"]), start=1):
                _apply_slot(ctrl, num, i, slot, old_slot, f"{what} slot {i}")
        elif field == "active":
            ctrl.set_back_button_active_slots(num, _int(value, 0, len(old["slots"]), what))
        elif field == "macroStart":
            ctrl.set_back_button_start_time(num, 4, _int(value, 0, MAX_TIME_V1, what))
        else:
            raise BadConfig(f"{what}: {field} can't be changed")


def _apply_led(ctrl: Controller, new, old: dict) -> None:
    changed = dict(_changed(new, old, "LEDs"))
    if "mode" in changed:
        ctrl.set_led_mode(_choice(changed["mode"], LED_NAMES, "LED mode"))
    if "color" in changed:
        color = changed["color"]
        if not isinstance(color, list) or len(color) != 3:
            raise BadConfig("LED color: not three numbers")
        ctrl.set_led_color(*(_int(c, 0, 255, "LED color") for c in color))


def _apply_deadzone(ctrl: Controller, new, old: dict) -> None:
    for side, stick in _changed(new, old, "dead zone"):
        for field, value in _changed(stick, old[side], "dead zone"):
            setter = ctrl.set_center if field == "center" else ctrl.set_boundary
            setter(_int(value, -10, 10, f"{side} stick {field}"), side == "left")


def apply_changes(ctrl: Controller, cfg) -> None:
    """Copy the differences between cfg and the controller's config into its buffer, or raise BadConfig."""
    current = ctrl.get_config()
    if not isinstance(cfg, dict) or cfg.get("type") != ctrl.controller_type:
        raise BadConfig("the configuration is for another type of controller")

    for section, value in _changed(cfg, current, "configuration"):
        if section == "buttons":
            for btn, key in _changed(value, current["buttons"], "buttons"):
                if not isinstance(key, str) or not ctrl.set_button(btn, key):
                    raise BadConfig(f"{btn}: unknown key {key!r}")
        elif section == "backButtons":
            if not isinstance(value, list) or len(value) != len(current["backButtons"]):
                raise BadConfig("wrong number of back buttons")
            for new, old in zip(value, current["backButtons"]):
                _apply_back_button(ctrl, new, old)
        elif section == "rumble":
            ctrl.set_rumble(_choice(value, RUMBLE_NAMES, "vibration"))
        elif section == "led":
            _apply_led(ctrl, value, current["led"])
        elif section == "deadzone":
            _apply_deadzone(ctrl, value, current["deadzone"])
        elif section != "emulationMode":  # set by the switch on the device; read-only here
            raise BadConfig(f"{section} can't be changed")
