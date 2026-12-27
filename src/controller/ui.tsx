import { ButtonItem, DialogButton, Focusable, PanelSection, PanelSectionRow } from "@decky/ui";
import { ReactNode } from "react";
import { applyChanges, edit, isDirty, revert, useMapping } from "./store";
import { PickMode, keyLabel } from "./keyboardLayout";
import { pickKey } from "./KeyPicker";
import type { ButtonGroup } from "./buttons";

const BAR_BUTTON = { flex: 1, minWidth: 0 };

/** One row: label on the left, the currently mapped key on the right; opens the on-screen keyboard. */
export function KeyRow(props: { label: string; value: string; mode: PickMode; title: string; onPick: (key: string) => void }) {
  return (
    <ButtonItem
      layout="inline"
      label={props.label}
      onClick={async () => {
        const key = await pickKey(props.title, props.mode, props.value);
        if (key !== null) props.onPick(key);
      }}
    >
      {keyLabel(props.value)}
    </ButtonItem>
  );
}

export function ButtonGroups({ groups, mode }: { groups: ButtonGroup[]; mode: PickMode }) {
  const { draft } = useMapping();
  if (!draft) return null;

  return (
    <>
      {groups.map((g) => (
        <PanelSection key={g.title} title={g.title}>
          {g.buttons.map((b) => (
            <KeyRow
              key={b.id}
              label={b.label}
              title={`${g.title} · ${b.label}`}
              mode={mode}
              value={draft.buttons[b.id] ?? ""}
              onPick={(key) => edit((c) => void (c.buttons[b.id] = key))}
            />
          ))}
        </PanelSection>
      ))}
    </>
  );
}

/** Shown at the top of every editor page: pending changes and what to do with them. */
function ApplyBar() {
  const s = useMapping();
  const dirty = isDirty(s);
  const v2 = s.device?.type === 2;
  const text = s.busy
    ? "Talking to the controller…"
    : dirty
      ? "You have changes that aren't on the controller yet."
      : s.trying
        ? "You are trying a mapping. It goes away on sleep or reboot unless you save it."
        : "No pending changes.";

  return (
    <PanelSection>
      <PanelSectionRow>
        <div style={{ fontSize: 13, opacity: 0.85, paddingBottom: 6 }}>{text}</div>
      </PanelSectionRow>
      <PanelSectionRow>
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: 8 }}>
          {v2 && (
            <DialogButton style={BAR_BUTTON} disabled={!dirty || s.busy} onClick={() => void applyChanges(false)}>
              Try it
            </DialogButton>
          )}
          <DialogButton style={BAR_BUTTON} disabled={!(dirty || s.trying) || s.busy} onClick={() => void applyChanges(true)}>
            Save permanently
          </DialogButton>
          <DialogButton style={BAR_BUTTON} disabled={!dirty || s.busy} onClick={() => revert()}>
            Undo changes
          </DialogButton>
        </Focusable>
      </PanelSectionRow>
    </PanelSection>
  );
}

export function Page({ children }: { children: ReactNode }) {
  return (
    <div style={{ paddingBottom: 40 }}>
      <ApplyBar />
      {children}
    </div>
  );
}
