import { ButtonItem, PanelSection, PanelSectionRow, SidebarNavigation, Spinner } from "@decky/ui";
import { ReactNode, useEffect } from "react";
import { BackButtonsPage, ControllerPage, KeyboardPage, ProfilesPage, SettingsPage, XinputPage } from "./pages";
import { openEditor, reload, useMapping } from "./store";

// Steam's top bar overlays the first ~40px of every full page route
const frame = (child: ReactNode) => <div style={{ marginTop: 40, height: "calc(100% - 40px)" }}>{child}</div>;

export function Editor() {
  const s = useMapping();

  useEffect(openEditor, []);

  if (s.status === "idle" || s.status === "loading") {
    return frame(
      <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%", gap: 12 }}>
        <Spinner style={{ width: 32, height: 32 }} /> Reading the controller…
      </div>,
    );
  }

  if (s.status === "error" || !s.draft || !s.device) {
    return frame(
      <div style={{ padding: "20px 40px" }}>
        <PanelSection title="Button mapping">
          <PanelSectionRow>
            <div style={{ whiteSpace: "pre-wrap" }}>{s.error ?? "Controller not available."}</div>
          </PanelSectionRow>
          <ButtonItem layout="below" onClick={() => void reload()}>
            Try again
          </ButtonItem>
        </PanelSection>
      </div>,
    );
  }

  const has = (f: string) => s.device!.features.includes(f);

  return frame(
    <SidebarNavigation
      title="Button mapping"
      showTitle
      pages={[
        { title: "Keyboard & mouse", content: <KeyboardPage />, identifier: "kbd" },
        ...(has("xinput") ? [{ title: "Gamepad (Xinput)", content: <XinputPage />, identifier: "xinput" }] : []),
        { title: "Back buttons", content: <BackButtonsPage />, identifier: "back" },
        { title: "Settings", content: <SettingsPage />, identifier: "settings", visible: has("rumble") || has("deadzone") || has("leds") },
        "separator",
        { title: "Profiles", content: <ProfilesPage />, identifier: "profiles" },
        { title: "Controller", content: <ControllerPage />, identifier: "controller" },
      ]}
    />,
  );
}
