import { DialogButton, Focusable, Navigation, PanelSectionRow, staticClasses } from "@decky/ui";
import { useState } from "react";
import win4 from "../../assets/gpd-win4-button-map.png";
import win5 from "../../assets/gpd-win5-button-map.png";
import winMax2 from "../../assets/gpd-win-max2-button-map.png";
import winMax3 from "../../assets/gpd-win-max3-button-map.png";
import winMini2024 from "../../assets/gpd-win-mini-2024-button-map.png";
import winMini2025 from "../../assets/gpd-win-mini-2025-button-map.png";

export const WIRE_VIEW_ROUTE = "/voiddeck/wireview";

/** One picture per device; the names come from py_modules/owc/devices.py. */
const PICTURES: Record<string, string> = {
  "GPD Win 4": win4,
  "GPD Win 5": win5,
  "GPD Win Mini (2024)": winMini2024,
  "GPD Win Mini (2025)": winMini2025,
  "GPD Win Mini (2025, L)": winMini2025,
  "GPD Win Max 2 (2022)": winMax2,
  "GPD Win Max 2 (2025)": winMax2,
  "GPD Win Max 3": winMax3,
};

const altText = (device: string) => `${device} with every button that can be mapped labeled`;

/** The device whose picture is open full screen. */
let shown = "";

// Every picture has this size and the same division.
const WIDTH = 2400;
const HEIGHT = 2010;
// The picture is taller than the screen. Each part takes the focus in turn, so the D-pad scrolls through it.
const PARTS = [
  { top: 0, height: 1075 },
  { top: 1075, height: HEIGHT - 1075 },
];

/** Small preview in the panel; opens the picture full screen. */
export function WireViewSection({ device }: { device: string }) {
  if (!PICTURES[device]) return null;

  return (
    <>
      <PanelSectionRow>
        <div className={staticClasses.PanelSectionTitle}>wireView</div>
      </PanelSectionRow>
      <PanelSectionRow>
        <DialogButton
          onClick={() => {
            shown = device;
            Navigation.CloseSideMenus();
            Navigation.Navigate(WIRE_VIEW_ROUTE);
          }}
          style={{ width: "100%", minWidth: 0, height: "auto", padding: 6 }}
        >
          <img src={PICTURES[device]} alt={altText(device)} style={{ display: "block", width: "100%", borderRadius: 2 }} />
          <div style={{ paddingTop: 6 }}>View full screen</div>
        </DialogButton>
      </PanelSectionRow>
    </>
  );
}

/** The picture at full width, below Steam's top bar. */
export function WireView() {
  const [device] = useState(shown);

  return (
    <div style={{ marginTop: 40, height: "calc(100% - 40px)", overflowY: "auto", background: "#fff" }}>
      {PARTS.map((part) => (
        <Focusable
          key={part.top}
          onActivate={() => {}}
          noFocusRing
          style={{ position: "relative", width: "100%", aspectRatio: `${WIDTH} / ${part.height}`, overflow: "hidden" }}
        >
          <img src={PICTURES[device]} alt={part.top === 0 ? altText(device) : ""} style={{ position: "absolute", left: 0, top: `${(-100 * part.top) / part.height}%`, width: "100%" }} />
        </Focusable>
      ))}
    </div>
  );
}
