import { ButtonItem, ConfirmModal, DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, TextField, showModal } from "@decky/ui";
import { ReactNode, useEffect, useState } from "react";
import * as api from "./backend";
import { KEYBOARD_GROUPS, XINPUT_GROUPS } from "./buttons";
import { ButtonGroups, KeyRow, Page } from "./ui";
import { edit, reload, replaceDraft, restoreDefaults, toast, useMapping } from "./store";
import type { BackButtonCfg, SlotV2 } from "./types";

// ---------------------------------------------------------------------------------------------
// Mapping pages
// ---------------------------------------------------------------------------------------------

function Note({ children }: { children: ReactNode }) {
  return (
    <PanelSection>
      <PanelSectionRow>
        <div style={{ fontSize: 13, opacity: 0.85 }}>{children}</div>
      </PanelSectionRow>
    </PanelSection>
  );
}

export function KeyboardPage() {
  const { draft } = useMapping();
  return (
    <Page>
      <Note>
        Used while the controller is in keyboard and mouse mode.
        {draft?.type === 2 && " Known firmware bug: L2 and R2 may ignore the key you pick here."}
      </Note>
      <ButtonGroups groups={KEYBOARD_GROUPS} mode="keyboard" />
    </Page>
  );
}

export function XinputPage() {
  return (
    <Page>
      <Note>Used while the controller is in gamepad (Xinput) mode.</Note>
      <ButtonGroups groups={XINPUT_GROUPS} mode="xinput" />
    </Page>
  );
}

// ---------------------------------------------------------------------------------------------
// Back buttons
// ---------------------------------------------------------------------------------------------

/** R5 has no "R5" marking on either device that has it, so say which button it is. */
const R5_BUTTON: Record<string, string> = {
  "GPD Win 5": "mode switch button",
  "GPD Win Max 3": "MODE button",
};

function useButtonLabel(name: string) {
  const { device } = useMapping();
  const where = name === "R5" && device && R5_BUTTON[device.name];
  return where ? `${name} (${where})` : name;
}

function MsSlider(props: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <SliderField
      label={props.label}
      value={props.value}
      min={0}
      max={Math.max(2000, props.value)}
      step={10}
      showValue
      editableValue
      valueSuffix=" ms"
      onChange={props.onChange}
    />
  );
}

function BackButtonV1({ bb, index }: { bb: BackButtonCfg; index: number }) {
  const label = useButtonLabel(bb.name);

  return (
    <PanelSection title={`${label}: macro of up to 3 keys`}>
      {bb.slots.map((slot, i) => (
        <div key={i}>
          <KeyRow
            label={`Key ${i + 1}`}
            title={`${label} · key ${i + 1}`}
            mode="keyboard"
            value={slot.key}
            onPick={(key) => edit((c) => void (c.backButtons[index].slots[i].key = key))}
          />
          <MsSlider label={`Key ${i + 1} start`} value={slot.start} onChange={(v) => edit((c) => void (c.backButtons[index].slots[i].start = v))} />
        </div>
      ))}
      <MsSlider label="Macro start" value={bb.macroStart ?? 0} onChange={(v) => edit((c) => void (c.backButtons[index].macroStart = v))} />
    </PanelSection>
  );
}

function BackButtonV2({ bb, index }: { bb: BackButtonCfg; index: number }) {
  const label = useButtonLabel(bb.name);
  const active = bb.active ?? 0;

  return (
    <PanelSection title={`${label}: up to 32 chained keys`}>
      <SliderField
        label="Active slots"
        description="Single click = 1 slot. A shortcut = one slot per key."
        value={active}
        min={0}
        max={32}
        step={1}
        showValue
        onChange={(v) => edit((c) => void (c.backButtons[index].active = v))}
      />
      {bb.slots.slice(0, active).map((slot, i) => (
        <div key={i} style={{ marginTop: 6 }}>
          <KeyRow
            label={`Slot ${i + 1}`}
            title={`${label} · slot ${i + 1}`}
            mode="mixed"
            value={slot.key}
            onPick={(key) => edit((c) => void (c.backButtons[index].slots[i].key = key))}
          />
          <MsSlider label="Start time" value={slot.start} onChange={(v) => edit((c) => void (c.backButtons[index].slots[i].start = v))} />
          <MsSlider label="Hold time" value={(slot as SlotV2).hold} onChange={(v) => edit((c) => void ((c.backButtons[index].slots[i] as SlotV2).hold = v))} />
        </div>
      ))}
    </PanelSection>
  );
}

export function BackButtonsPage() {
  const { draft } = useMapping();
  if (!draft) return null;

  return (
    <Page>
      <Note>Known firmware bug: mouse actions on back buttons only work after the device was switched to mouse mode once.</Note>
      {draft.backButtons.map((bb, i) => (draft.type === 1 ? <BackButtonV1 key={bb.num} bb={bb} index={i} /> : <BackButtonV2 key={bb.num} bb={bb} index={i} />))}
    </Page>
  );
}

// ---------------------------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------------------------

const cap = (v: string) => v[0].toUpperCase() + v.slice(1);
const RUMBLE_OPTIONS = ["off", "low", "high"].map((v) => ({ data: v, label: cap(v) }));
const LED_OPTIONS = ["off", "solid", "breathe", "rotate"].map((v) => ({ data: v, label: cap(v) }));

function Stick({ side, label }: { side: "left" | "right"; label: string }) {
  const { draft } = useMapping();
  const dz = draft?.deadzone?.[side];
  if (!dz) return null;

  return (
    <PanelSection title={label}>
      <SliderField
        label="Center"
        description="Offset from the stick center (dead zone)"
        value={dz.center}
        min={-10}
        max={10}
        step={1}
        showValue
        onChange={(v) => edit((c) => void (c.deadzone![side].center = v))}
      />
      <SliderField
        label="Boundary"
        description="Offset of the outer edge (circularity)"
        value={dz.boundary}
        min={-10}
        max={10}
        step={1}
        showValue
        onChange={(v) => edit((c) => void (c.deadzone![side].boundary = v))}
      />
    </PanelSection>
  );
}

export function SettingsPage() {
  const { draft, device } = useMapping();
  if (!draft || !device) return null;

  const has = (f: string) => device.features.includes(f);
  const led = draft.led;
  const hasColor = led && (led.mode === "solid" || led.mode === "breathe");

  return (
    <Page>
      {has("rumble") && (
        <PanelSection title="Vibration">
          <DropdownItem
            label="Intensity"
            rgOptions={RUMBLE_OPTIONS}
            selectedOption={draft.rumble}
            onChange={(o) => edit((c) => void (c.rumble = o.data))}
          />
        </PanelSection>
      )}

      {led && (
        <PanelSection title="Shoulder LEDs">
          <DropdownItem label="Mode" rgOptions={LED_OPTIONS} selectedOption={led.mode} onChange={(o) => edit((c) => void (c.led!.mode = o.data))} />
          {hasColor && (
            <>
              {(["Red", "Green", "Blue"] as const).map((name, i) => (
                <SliderField
                  key={name}
                  label={name}
                  value={led.color[i]}
                  min={0}
                  max={255}
                  step={1}
                  showValue
                  onChange={(v) => edit((c) => void (c.led!.color[i] = v))}
                />
              ))}
              <Field label="Preview">
                <div style={{ width: 80, height: 24, borderRadius: 4, border: "1px solid #888", background: `rgb(${led.color.join(",")})` }} />
              </Field>
            </>
          )}
        </PanelSection>
      )}

      {has("deadzone") && (
        <>
          <Stick side="left" label="Left stick dead zone" />
          <Stick side="right" label="Right stick dead zone" />
        </>
      )}
    </Page>
  );
}

// ---------------------------------------------------------------------------------------------
// Profiles
// ---------------------------------------------------------------------------------------------

export function ProfilesPage() {
  const { draft } = useMapping();
  const [local, setLocal] = useState<string[] | null>(null);
  const [community, setCommunity] = useState<string[] | null>(null);
  const [name, setName] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const refreshLocal = async () => {
    const r = await api.listProfiles();
    setLocal(r.ok ? (r.profiles ?? []) : []);
    if (!r.ok) setMsg(r.error ?? "");
  };

  useEffect(() => {
    void refreshLocal();
  }, []);

  if (!draft) return null;

  const mergeInto = (res: Awaited<ReturnType<typeof api.loadProfile>>, what: string) => {
    if (res.ok && res.config) {
      replaceDraft(res.config);
      const skipped = res.warnings?.length ? ` ${res.warnings.length} entries were skipped.` : "";
      setMsg(`${what} loaded. Review it, then try or save it with the buttons at the top.${skipped}`);
    } else {
      setMsg(res.error ?? "failed");
      toast(res.error ?? "Couldn't load the profile");
    }
  };

  const save = async () => {
    const n = name.trim();
    if (!n) return;
    const r = await api.saveProfile(n, draft);
    if (r.ok) {
      setMsg(`Saved “${n}”.`);
      setName("");
      await refreshLocal();
    } else {
      setMsg(r.error ?? "failed");
    }
  };

  const openLocal = (p: string) =>
    showModal(
      <ConfirmModal
        strTitle={p}
        strDescription="Load this profile into the editor? Your current unsaved mapping will be replaced."
        strOKButtonText="Load"
        strMiddleButtonText="Delete"
        onOK={async () => mergeInto(await api.loadProfile(p, draft), `“${p}”`)}
        onMiddleButton={async () => {
          const r = await api.deleteProfile(p);
          if (!r.ok) toast(r.error ?? "Couldn't delete the profile");
          await refreshLocal();
        }}
      />,
    );

  const browse = async () => {
    setBusy(true);
    const r = await api.communityList(draft.type);
    setBusy(false);
    if (r.ok) {
      setCommunity(r.profiles ?? []);
      setMsg(r.profiles?.length ? "" : "No community profiles for this controller yet.");
    } else {
      setMsg(r.error ?? "failed");
    }
  };

  const openCommunity = (p: string) =>
    showModal(
      <ConfirmModal
        strTitle={p}
        strDescription="Download this community profile into the editor?"
        strOKButtonText="Download"
        onOK={async () => mergeInto(await api.communityGet(draft.type, p, draft), `“${p}”`)}
      />,
    );

  return (
    <Page>
      <PanelSection title="Save current mapping">
        <PanelSectionRow>
          <TextField label="Profile name" value={name} onChange={(e) => setName(e.target.value)} />
        </PanelSectionRow>
        <ButtonItem layout="below" disabled={!name.trim()} onClick={() => void save()}>
          Save as profile
        </ButtonItem>
        {msg && (
          <PanelSectionRow>
            <div style={{ fontSize: 13, opacity: 0.9 }}>{msg}</div>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="My profiles">
        {local && local.length === 0 && (
          <PanelSectionRow>
            <div style={{ opacity: 0.7 }}>No saved profiles yet.</div>
          </PanelSectionRow>
        )}
        {(local ?? []).map((p) => (
          <ButtonItem key={p} layout="below" onClick={() => openLocal(p)}>
            {p}
          </ButtonItem>
        ))}
      </PanelSection>

      <PanelSection title="Community profiles">
        <ButtonItem layout="below" disabled={busy} onClick={() => void browse()}>
          {busy ? "Loading…" : community ? "Refresh list" : "Browse community profiles"}
        </ButtonItem>
        {(community ?? []).map((p) => (
          <ButtonItem key={p} layout="below" onClick={() => openCommunity(p)}>
            {p}
          </ButtonItem>
        ))}
      </PanelSection>
    </Page>
  );
}

// ---------------------------------------------------------------------------------------------
// Controller info / maintenance
// ---------------------------------------------------------------------------------------------

const EMULATION: Record<string, string> = {
  xinput: "Xinput",
  keyboard_mouse: "Keyboard & mouse",
  keyboard_special: "Keyboard (special mode)",
};

export function ControllerPage() {
  const { device, draft, busy } = useMapping();
  const [logs, setLogs] = useState<string[]>([]);

  return (
    <Page>
      <PanelSection title="Controller">
        <Field label="Device">{device?.name ?? "–"}</Field>
        <Field label="Board">{device?.board ?? "–"}</Field>
        <Field label="Protocol">{device ? `V${device.type}` : "–"}</Field>
        <Field label="Firmware">{device?.kVersion ? `X${device.xVersion}, K${device.kVersion}` : "–"}</Field>
        {draft?.emulationMode && <Field label="Current mode">{EMULATION[draft.emulationMode] ?? draft.emulationMode}</Field>}
        <ButtonItem layout="below" disabled={busy} onClick={() => void reload()}>
          Re-read from controller
        </ButtonItem>
      </PanelSection>

      <PanelSection title="Maintenance">
        <ButtonItem
          layout="below"
          disabled={busy}
          description="Writes a known working configuration. Only needed if other software corrupted the controller memory. Your mappings will be lost."
          onClick={() =>
            showModal(
              <ConfirmModal
                strTitle="Restore controller configuration?"
                strDescription="This overwrites all mappings and settings stored in the controller."
                strOKButtonText="Restore"
                bDestructiveWarning
                onOK={() => void restoreDefaults()}
              />,
            )
          }
        >
          Restore controller configuration
        </ButtonItem>
      </PanelSection>

      <PanelSection title="Log">
        <ButtonItem layout="below" onClick={async () => setLogs((await api.getLog()).log ?? [])}>
          Refresh log
        </ButtonItem>
        {logs.length > 0 && (
          <PanelSectionRow>
            <pre style={{ fontSize: 10, whiteSpace: "pre-wrap", wordBreak: "break-all", maxHeight: 260, overflow: "auto", margin: 0 }}>
              {logs.slice(-40).join("\n")}
            </pre>
          </PanelSectionRow>
        )}
      </PanelSection>
    </Page>
  );
}
