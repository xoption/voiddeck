import { DialogButton, Focusable, ModalRoot, showModal } from "@decky/ui";
import { useState } from "react";
import { KeyTab, PickMode, keyLabel, tabsFor } from "./keyboardLayout";

interface PickerProps {
  title: string;
  mode: PickMode;
  current: string;
  onDone: (key: string | null) => void;
  closeModal?: () => void;
}

const KEY_H = 46;
const GAP = 4;

function KeyRow({ row, current, pick }: { row: KeyTab["rows"][number]; current: string; pick: (k: string) => void }) {
  return (
    <Focusable style={{ display: "flex", gap: GAP, marginBottom: GAP }} flow-children="horizontal">
      {row.map((key) => {
        const selected = key.name === current;
        return (
          <DialogButton
            key={key.name}
            onClick={() => pick(key.name)}
            style={{
              flex: `${key.w} 1 0`,
              minWidth: 0,
              width: "auto",
              height: KEY_H,
              padding: "0 2px",
              fontSize: 13,
              overflow: "hidden",
              whiteSpace: "nowrap",
              textOverflow: "clip",
              background: selected ? "#1a9fff" : undefined,
              color: selected ? "#fff" : undefined,
            }}
          >
            {key.label}
          </DialogButton>
        );
      })}
    </Focusable>
  );
}

function KeyPickerModal({ title, mode, current, onDone, closeModal }: PickerProps) {
  const tabs = tabsFor(mode);
  // open on the tab that contains the current key, if any
  const initial = Math.max(0, tabs.findIndex((t) => t.rows.some((r) => r.some((k) => k.name === current))));
  const [tab, setTab] = useState(initial);
  const [done, setDone] = useState(false);

  const finish = (key: string | null) => {
    if (done) return;
    setDone(true);
    onDone(key);
    closeModal?.();
  };

  return (
    <ModalRoot onCancel={() => finish(null)} closeModal={() => finish(null)} bAllowFullSize>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <div style={{ fontSize: 18, fontWeight: 600 }}>
          {title} <span style={{ opacity: 0.6, fontWeight: 400 }}>· now: {keyLabel(current)}</span>
        </div>
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: GAP }}>
          <DialogButton onClick={() => finish("UNSET")} style={{ minWidth: 0, width: "auto", padding: "6px 14px" }}>
            Clear
          </DialogButton>
          <DialogButton onClick={() => finish(null)} style={{ minWidth: 0, width: "auto", padding: "6px 14px" }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>

      {tabs.length > 1 && (
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: GAP, marginBottom: 10 }}>
          {tabs.map((t, i) => (
            <DialogButton
              key={t.id}
              onClick={() => setTab(i)}
              style={{
                minWidth: 0,
                width: "auto",
                flex: 1,
                padding: "6px 4px",
                background: i === tab ? "#1a9fff" : undefined,
                color: i === tab ? "#fff" : undefined,
              }}
            >
              {t.title}
            </DialogButton>
          ))}
        </Focusable>
      )}

      <Focusable flow-children="vertical">
        {tabs[tab].rows.map((row, i) => (
          <KeyRow key={`${tabs[tab].id}-${i}`} row={row} current={current} pick={finish} />
        ))}
      </Focusable>
    </ModalRoot>
  );
}

/**
 * Opens the on-screen keyboard. Resolves with the chosen firmware key name ("UNSET" = cleared),
 * or null when cancelled.
 */
export function pickKey(title: string, mode: PickMode, current: string): Promise<string | null> {
  return new Promise((resolve) => {
    showModal(<KeyPickerModal title={title} mode={mode} current={current} onDone={resolve} />, undefined, {
      strTitle: title,
    });
  });
}
