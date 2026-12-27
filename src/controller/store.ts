import { useEffect, useState } from "react";
import { toaster } from "@decky/api";
import * as api from "./backend";
import type { Config, ConfigResult, DeviceInfo } from "./types";

export interface State {
  status: "idle" | "loading" | "ready" | "error";
  error?: string;
  device?: DeviceInfo;
  /** what is currently in the controller */
  original?: Config;
  /** what the user is editing */
  draft?: Config;
  busy: boolean;
  /** v2 only: the controller runs a mapping that was only tried, not saved to its flash */
  trying: boolean;
}

let state: State = { status: "idle", busy: false, trying: false };
const listeners = new Set<() => void>();

function set(patch: Partial<State>): void {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

export function useMapping(): State {
  const [, force] = useState(0);

  useEffect(() => {
    const l = () => force((n) => n + 1);
    listeners.add(l);
    return () => {
      listeners.delete(l);
    };
  }, []);

  return state;
}

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));

export function isDirty(s: State): boolean {
  return !!s.draft && !!s.original && JSON.stringify(s.draft) !== JSON.stringify(s.original);
}

export function toast(body: string): void {
  toaster.toast({ title: "voiddeck", body });
}

export async function reload(): Promise<void> {
  if (state.busy) return;
  set({ status: "loading", busy: true, error: undefined });

  try {
    const res = await api.load();
    if (res.ok && res.config && res.device) {
      set({ status: "ready", device: res.device, original: res.config, draft: clone(res.config), busy: false });
    } else {
      set({ status: "error", error: res.error ?? "unknown error", busy: false });
    }
  } catch (e) {
    set({ status: "error", error: String(e), busy: false });
  }
}

/** Called when the editor opens. Re-reads the controller (a tried mapping is gone after sleep), but keeps unsaved edits. */
export function openEditor(): void {
  if (!isDirty(state)) void reload();
}

async function write(call: () => Promise<ConfigResult>, trying: boolean, done: string, failed: string): Promise<void> {
  if (state.busy) return;
  set({ busy: true });

  try {
    const res = await call();
    if (res.ok && res.config) {
      set({ original: res.config, draft: clone(res.config), busy: false, trying });
      toast(done);
      return;
    }
    toast(`${failed}: ${res.error ?? "unknown error"}`);
  } catch (e) {
    toast(`${failed}: ${e}`);
  }
  set({ busy: false });
}

export async function applyChanges(permanent: boolean): Promise<void> {
  const draft = state.draft;
  if (!draft) return;
  await write(
    () => api.apply(draft, permanent),
    !permanent,
    permanent ? "Mapping saved to the controller" : "Mapping active until sleep or reboot",
    "Writing to the controller failed",
  );
}

export async function restoreDefaults(): Promise<void> {
  await write(() => api.reset(), false, "Controller configuration restored", "Restoring the controller failed");
}

export function revert(): void {
  if (state.original && !state.busy) set({ draft: clone(state.original) });
}

/** Apply a mutation to a copy of the draft. Ignored while a write is running, whose result replaces the draft. */
export function edit(fn: (cfg: Config) => void): void {
  if (!state.draft || state.busy) return;
  const next = clone(state.draft);
  fn(next);
  set({ draft: next });
}

export function replaceDraft(cfg: Config): void {
  if (!state.busy) set({ draft: cfg });
}
