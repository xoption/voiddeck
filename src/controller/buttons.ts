export interface ButtonDef {
  /** id sent to the backend, e.g. KBD_A / X_A */
  id: string;
  label: string;
}

export interface ButtonGroup {
  title: string;
  buttons: ButtonDef[];
}

type Entry = [name: string, label: string];

const groups = (prefix: string, defs: [string, Entry[]][]): ButtonGroup[] =>
  defs.map(([title, entries]) => ({
    title,
    buttons: entries.map(([name, label]) => ({ id: `${prefix}${name}`, label })),
  }));

const COMMON: [string, Entry[]][] = [
  ["D-Pad", [["DPAD_UP", "Up"], ["DPAD_DOWN", "Down"], ["DPAD_LEFT", "Left"], ["DPAD_RIGHT", "Right"]]],
  ["Face buttons", [["A", "A"], ["B", "B"], ["X", "X"], ["Y", "Y"]]],
  ["Shoulders & triggers", [["L1", "L1 (bumper)"], ["L2", "L2 (trigger)"], ["R1", "R1 (bumper)"], ["R2", "R2 (trigger)"]]],
  ["Left stick", [["LANALOG_UP", "Up"], ["LANALOG_DOWN", "Down"], ["LANALOG_LEFT", "Left"], ["LANALOG_RIGHT", "Right"], ["L3", "Click (L3)"]]],
];

const SYSTEM: [string, Entry[]] = ["System", [["START", "Start"], ["SELECT", "Select"], ["MENU", "Menu"]]];
const RIGHT_STICK: [string, Entry[]] = ["Right stick", [["RANALOG_UP", "Up"], ["RANALOG_DOWN", "Down"], ["RANALOG_LEFT", "Left"], ["RANALOG_RIGHT", "Right"], ["R3", "Click (R3)"]]];

/** keyboard / mouse mode (right stick only has its click, the stick itself is the mouse) */
export const KEYBOARD_GROUPS: ButtonGroup[] = groups("KBD_", [
  ...COMMON.slice(0, 3),
  ["Left stick", [...COMMON[3][1]]],
  ["Right stick", [["R3", "Click (R3)"]]],
  SYSTEM,
]);

/** xinput mode (controller v2 only) */
export const XINPUT_GROUPS: ButtonGroup[] = groups("X_", [...COMMON, RIGHT_STICK, SYSTEM]);
