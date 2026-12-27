/**
 * On-screen keyboard layout. Every key name must be one of the firmware key names
 * (tests/test_protocol.py checks this against the generated key tables).
 */
export interface Key {
  name: string;
  label: string;
  /** relative width, 1 = a normal letter key */
  w: number;
}

export interface KeyTab {
  id: string;
  title: string;
  /** "kbd" tabs hold keyboard/mouse codes, "pad" tabs hold gamepad (xinput) codes */
  kind: "kbd" | "pad";
  rows: Key[][];
}

const k = (name: string, label?: string, w = 1): Key => ({ name, label: label ?? name, w });

const letters = (s: string): Key[] => s.split("").map((c) => k(c));

const KEYBOARD: Key[][] = [
  [k("ESC", "Esc", 1.5), ...Array.from({ length: 12 }, (_, i) => k(`F${i + 1}`)), k("SYSRQ", "PrtSc", 1.4), k("SCROLLLOCK", "ScrLk", 1.4), k("PAUSE", "Pause", 1.4)],
  [k("GRAVE", "`"), ...["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"].map((d) => k(d)), k("MINUS", "-"), k("EQUAL", "="), k("BACKSPACE", "Backspace", 2), k("INSERT", "Ins"), k("HOME", "Home"), k("PAGEUP", "PgUp")],
  [k("TAB", "Tab", 1.5), ...letters("QWERTYUIOP"), k("LEFTBRACE", "["), k("RIGHTBRACE", "]"), k("BACKSLASH", "\\", 1.5), k("DELETE", "Del"), k("END", "End"), k("PAGEDOWN", "PgDn")],
  [k("CAPSLOCK", "Caps", 1.8), ...letters("ASDFGHJKL"), k("SEMICOLON", ";"), k("APOSTROPHE", "'"), k("ENTER", "Enter", 2.2), k("HASHTILDE", "# ~ (ISO)", 2.6)],
  [k("LEFTSHIFT", "Shift", 2.3), ...letters("ZXCVBNM"), k("COMMA", ","), k("DOT", "."), k("SLASH", "/"), k("RIGHTSHIFT", "Shift", 2.7), k("UP", "↑", 1.2), k("102ND", "< > (ISO)", 1.6)],
  [k("LEFTCTRL", "Ctrl", 1.4), k("LEFTMETA", "Super", 1.4), k("LEFTALT", "Alt", 1.4), k("SPACE", "Space", 6), k("RIGHTALT", "Alt", 1.4), k("RIGHTMETA", "Super", 1.4), k("COMPOSE", "Menu", 1.4), k("RIGHTCTRL", "Ctrl", 1.4), k("LEFT", "←", 1.2), k("DOWN", "↓", 1.2), k("RIGHT", "→", 1.2)],
];

const NUMPAD: Key[][] = [
  [k("NUMLOCK", "Num", 1.4), k("KPSLASH", "/"), k("KPASTERISK", "*"), k("KPMINUS", "-")],
  [k("KP7", "7"), k("KP8", "8"), k("KP9", "9"), k("KPPLUS", "+")],
  [k("KP4", "4"), k("KP5", "5"), k("KP6", "6"), k("KPEQUAL", "=")],
  [k("KP1", "1"), k("KP2", "2"), k("KP3", "3"), k("KPENTER", "Enter")],
  [k("KP0", "0", 2), k("KPDOT", "."), k("KPCOMMA", ",")],
  [k("KPLEFTPAREN", "("), k("KPRIGHTPAREN", ")"), k("KPJPCOMMA", "JP ,", 1.4)],
];

const MOUSE: Key[][] = [
  [k("MOUSE_LEFT", "Left click", 2), k("MOUSE_MIDDLE", "Middle click", 2), k("MOUSE_RIGHT", "Right click", 2)],
  [k("MOUSE_WHEELUP", "Wheel up", 2), k("MOUSE_WHEELDOWN", "Wheel down", 2), k("MOUSE_FAST", "Fast cursor", 2)],
];

const EXTRA: Key[][] = [
  [k("MUTE", "Mute", 1.6), k("VOLUMEDOWN", "Vol -", 1.6), k("VOLUMEUP", "Vol +", 1.6), k("POWER", "Power", 1.6)],
  Array.from({ length: 12 }, (_, i) => k(`F${i + 13}`)),
  [k("OPEN", "Open", 1.4), k("HELP", "Help", 1.4), k("PROPS", "Props", 1.4), k("FRONT", "Front", 1.4), k("STOP", "Stop", 1.4), k("AGAIN", "Again", 1.4)],
  [k("UNDO", "Undo", 1.4), k("CUT", "Cut", 1.4), k("COPY", "Copy", 1.4), k("PASTE", "Paste", 1.4), k("FIND", "Find", 1.4)],
  [k("RO", "Ro"), k("YEN", "Yen"), k("HENKAN", "Henkan", 1.6), k("MUHENKAN", "Muhenkan", 1.8), k("KATAKANAHIRAGANA", "Kana", 1.6), k("ZENKAKUHANKAKU", "Zenkaku", 1.8)],
  [k("HANGEUL", "Hangeul", 1.6), k("HANJA", "Hanja", 1.4), k("KATAKANA", "Katakana", 1.8), k("HIRAGANA", "Hiragana", 1.8)],
];

const GAMEPAD: Key[][] = [
  [k("DPAD_UP", "D-Pad ↑", 2), k("DPAD_DOWN", "D-Pad ↓", 2), k("DPAD_LEFT", "D-Pad ←", 2), k("DPAD_RIGHT", "D-Pad →", 2)],
  [k("BTN_A", "A", 2), k("BTN_B", "B", 2), k("BTN_X", "X", 2), k("BTN_Y", "Y", 2)],
  [k("L1", "L1", 2), k("R1", "R1", 2), k("L2", "L2", 2), k("R2", "R2", 2)],
  [k("L3", "L3", 2), k("R3", "R3", 2), k("START", "Start", 2), k("SELECT", "Select", 2), k("MENU", "Menu", 2)],
  [k("LSTICK_UP", "L-Stick ↑", 2), k("LSTICK_DOWN", "L-Stick ↓", 2), k("LSTICK_LEFT", "L-Stick ←", 2), k("LSTICK_RIGHT", "L-Stick →", 2)],
  [k("RSTICK_UP", "R-Stick ↑", 2), k("RSTICK_DOWN", "R-Stick ↓", 2), k("RSTICK_LEFT", "R-Stick ←", 2), k("RSTICK_RIGHT", "R-Stick →", 2)],
];

export const KEY_TABS: KeyTab[] = [
  { id: "kbd", title: "Keyboard", kind: "kbd", rows: KEYBOARD },
  { id: "num", title: "Numpad", kind: "kbd", rows: NUMPAD },
  { id: "mouse", title: "Mouse", kind: "kbd", rows: MOUSE },
  { id: "extra", title: "Extra", kind: "kbd", rows: EXTRA },
  { id: "pad", title: "Gamepad", kind: "pad", rows: GAMEPAD },
];

/** which kinds of keys a mapping slot accepts */
export type PickMode = "keyboard" | "xinput" | "mixed";

export function tabsFor(mode: PickMode): KeyTab[] {
  if (mode === "keyboard") return KEY_TABS.filter((t) => t.kind === "kbd");
  if (mode === "xinput") return KEY_TABS.filter((t) => t.kind === "pad");
  return KEY_TABS;
}

const LABELS: Record<string, string> = {};
for (const tab of KEY_TABS) for (const row of tab.rows) for (const key of row) LABELS[`${tab.kind}:${key.name}`] = key.label;

/** human readable name of a firmware key name */
export function keyLabel(name: string): string {
  if (!name || name === "UNSET") return "Not set";
  const l = LABELS[`kbd:${name}`] ?? LABELS[`pad:${name}`];
  if (l && l !== name) return `${l}`;
  return name;
}
