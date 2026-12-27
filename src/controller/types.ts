export interface SlotV1 {
  key: string;
  start: number;
}

export interface SlotV2 extends SlotV1 {
  hold: number;
}

export interface BackButtonCfg {
  num: number;
  name: string;
  /** v2 only: number of active key slots */
  active?: number;
  /** v1 only: start time of the whole macro */
  macroStart?: number;
  slots: (SlotV1 | SlotV2)[];
}

export interface StickDeadzone {
  center: number;
  boundary: number;
}

export interface Config {
  type: 1 | 2;
  emulationMode?: string;
  buttons: Record<string, string>;
  backButtons: BackButtonCfg[];
  rumble: string;
  led?: { mode: string; color: [number, number, number] };
  deadzone?: { left: StickDeadzone; right: StickDeadzone };
}

export interface DeviceInfo {
  board: string;
  name: string;
  type: 1 | 2;
  features: string[];
  kVersion?: string;
  xVersion?: string;
}

export interface Result {
  ok: boolean;
  error?: string;
  warnings?: string[];
}

export interface LoadResult extends Result {
  device?: DeviceInfo;
  config?: Config;
}

export interface ConfigResult extends Result {
  config?: Config;
}

export interface LogResult extends Result {
  log?: string[];
}

export interface ProfilesResult extends Result {
  profiles?: string[];
}
