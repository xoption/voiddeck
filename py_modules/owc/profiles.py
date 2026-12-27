"""Mapping profile import/export, compatible with OpenWinControls yaml profiles.

Profiles are flat `KEY: VALUE` files, so a tiny parser is enough (no PyYAML on SteamOS).
Only mappings are stored in profiles (buttons + back buttons), never settings like deadzone/leds.
"""
import copy
import re
from typing import Dict, List, Optional, Tuple

from .controller import ALL_BUTTONS, V1_BUTTONS, V2_BUTTONS, find_hid_code, find_xinput_code

# Unindented lines only: indented ones are the text of a multi-line description.
_LINE = re.compile(r"^([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$")


def button_yaml_key(btn: str) -> str:
    """KBD_LANALOG_UP -> L_ANALOG_UP, X_RANALOG_UP -> X_R_ANALOG_UP, KBD_A -> A, X_A -> X_A."""
    key = btn[4:] if btn.startswith("KBD_") else btn
    return key.replace("LANALOG", "L_ANALOG").replace("RANALOG", "R_ANALOG")


YAML_TO_BUTTON = {button_yaml_key(b): b for b in ALL_BUTTONS}


def parse_flat_yaml(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}

    for raw in text.splitlines():
        line = raw.split(" #", 1)[0] if " #" in raw else raw
        if line.lstrip().startswith("#"):
            continue

        m = _LINE.match(line)
        if not m:
            continue

        val = m.group(2)
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]

        out[m.group(1).upper()] = val

    return out


def _valid_key(btn_id: str, key: str) -> bool:
    if btn_id.startswith("X_"):
        return find_xinput_code(key) is not None
    return find_hid_code(key) is not None


def export_yaml(cfg: dict) -> str:
    lines = [f"MAPPING_TYPE: {cfg['type']}"]
    buttons = V1_BUTTONS if cfg["type"] == 1 else V2_BUTTONS

    for btn in ALL_BUTTONS:
        if btn in buttons and btn in cfg["buttons"]:
            lines.append(f"{button_yaml_key(btn)}: {cfg['buttons'][btn]}")

    for bb in cfg["backButtons"]:
        n = bb["name"]

        for i, slot in enumerate(bb["slots"], start=1):
            lines.append(f"{n}_K{i}: {slot['key']}")
            lines.append(f"{n}_K{i}_START_TIME: {slot['start']}")

            if cfg["type"] == 2:
                lines.append(f"{n}_K{i}_HOLD_TIME: {slot['hold']}")

        if cfg["type"] == 2:
            lines.append(f"{n}_ACTIVE_SLOTS: {bb['active']}")
        else:
            lines.append(f"{n}_MACRO_START_TIME: {bb['macroStart']}")

    return "\n".join(lines) + "\n"


def _to_int(val: str) -> Optional[int]:
    try:
        return int(val.strip(), 0)
    except ValueError:
        return None


def import_yaml(cfg: dict, text: str) -> Tuple[dict, List[str]]:
    """Merge a profile into a copy of cfg. Returns (new cfg, warnings). Unknown keys are ignored."""
    data = parse_flat_yaml(text)
    warnings: List[str] = []
    new = copy.deepcopy(cfg)

    mt = data.get("MAPPING_TYPE")
    if mt is not None and _to_int(mt) != cfg["type"]:
        raise ValueError(f"profile is for controller type {mt}, this controller is type {cfg['type']}")

    for yk, btn in YAML_TO_BUTTON.items():
        if yk not in data or btn not in new["buttons"]:
            continue

        key = data[yk].upper()
        if _valid_key(btn, key):
            new["buttons"][btn] = key
        else:
            warnings.append(f"{yk}: unknown key {data[yk]!r}")

    for bb in new["backButtons"]:
        n = bb["name"]

        for i, slot in enumerate(bb["slots"], start=1):
            k = data.get(f"{n}_K{i}")
            if k is not None:
                if find_hid_code(k) is not None or (cfg["type"] == 2 and find_xinput_code(k) is not None):
                    slot["key"] = k.upper()
                else:
                    warnings.append(f"{n}_K{i}: unknown key {k!r}")

            start = _to_int(data[f"{n}_K{i}_START_TIME"]) if f"{n}_K{i}_START_TIME" in data else None
            if start is not None:
                slot["start"] = max(0, min(start, 0x7FFE))

            if cfg["type"] == 2:
                hold = _to_int(data[f"{n}_K{i}_HOLD_TIME"]) if f"{n}_K{i}_HOLD_TIME" in data else None
                if hold is not None:
                    slot["hold"] = max(0, min(hold, 0xFFFF))

        if cfg["type"] == 2 and f"{n}_ACTIVE_SLOTS" in data:
            v = _to_int(data[f"{n}_ACTIVE_SLOTS"])
            if v is not None:
                bb["active"] = max(0, min(v, 32))

        if cfg["type"] == 1 and f"{n}_MACRO_START_TIME" in data:
            v = _to_int(data[f"{n}_MACRO_START_TIME"])
            if v is not None:
                bb["macroStart"] = max(0, min(v, 0x7FFE))

    return new, warnings
