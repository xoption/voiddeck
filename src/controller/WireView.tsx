import { DialogButton, Focusable, Navigation, PanelSectionRow, staticClasses } from "@decky/ui";
import image from "../../assets/gpd-win5-button-map.png";

export const WIRE_VIEW_ROUTE = "/voiddeck/wireview";

/** The picture shows this device only (the name comes from py_modules/owc/devices.py). */
export const hasWireView = (device: string) => device === "GPD Win 5";

const ALT = "GPD Win 5 front, top and back, with every button that can be mapped labeled";
const WIDTH = 2400;
const HEIGHT = 2010;
// The picture is taller than the screen. Each part takes the focus in turn, so the D-pad scrolls through it.
const PARTS = [
  { top: 0, height: 1075 },
  { top: 1075, height: HEIGHT - 1075 },
];

/** Small preview in the panel; opens the picture full screen. */
export function WireViewSection() {
  return (
    <>
      <PanelSectionRow>
        <div className={staticClasses.PanelSectionTitle}>wireView</div>
      </PanelSectionRow>
      <PanelSectionRow>
        <DialogButton
          onClick={() => {
            Navigation.CloseSideMenus();
            Navigation.Navigate(WIRE_VIEW_ROUTE);
          }}
          style={{ width: "100%", minWidth: 0, height: "auto", padding: 6 }}
        >
          <img src={image} alt={ALT} style={{ display: "block", width: "100%", borderRadius: 2 }} />
          <div style={{ paddingTop: 6 }}>View full screen</div>
        </DialogButton>
      </PanelSectionRow>
    </>
  );
}

/** The picture at full width, below Steam's top bar. */
export function WireView() {
  return (
    <div style={{ marginTop: 40, height: "calc(100% - 40px)", overflowY: "auto", background: "#fff" }}>
      {PARTS.map((part) => (
        <Focusable
          key={part.top}
          onActivate={() => {}}
          noFocusRing
          style={{ position: "relative", width: "100%", aspectRatio: `${WIDTH} / ${part.height}`, overflow: "hidden" }}
        >
          <img src={image} alt={part.top === 0 ? ALT : ""} style={{ position: "absolute", left: 0, top: `${(-100 * part.top) / part.height}%`, width: "100%" }} />
        </Focusable>
      ))}
    </div>
  );
}
