import {
  ButtonItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { addEventListener, callable, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useState } from "react";
import { FaFan } from "react-icons/fa";

type Status = {
  fan_supported: boolean;
  fan_preset: string;
  fan_rpm: number | null;
  temp_c: number | null;
  lsfg_installed: boolean;
  lsfg_enabled: boolean;
};

const getStatus = callable<[], Status>("get_status");
const setFanPreset = callable<[preset: string], boolean>("set_fan_preset");
const setLossless = callable<[enabled: boolean], boolean>("set_lossless");

const PRESETS: { id: string; label: string }[] = [
  { id: "silent", label: "1 · Silent" },
  { id: "25", label: "2 · 25%" },
  { id: "50", label: "3 · 50%" },
  { id: "75", label: "4 · 75%" },
  { id: "100", label: "5 · 100%" },
  { id: "auto", label: "Auto" },
];

function Content() {
  const [status, setStatus] = useState<Status | null>(null);

  const refresh = async () => setStatus(await getStatus());

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, []);

  const pickPreset = async (id: string) => {
    if (await setFanPreset(id)) setStatus((s) => (s ? { ...s, fan_preset: id } : s));
    else toaster.toast({ title: "voiddeck", body: "Couldn't change fan speed" });
  };

  const toggleLossless = async (on: boolean) => {
    if (await setLossless(on)) setStatus((s) => (s ? { ...s, lsfg_enabled: on } : s));
    else toaster.toast({ title: "voiddeck", body: "Couldn't update lsfg-vk config" });
  };

  return (
    <>
      <PanelSection title="Fan">
        {status && !status.fan_supported ? (
          <PanelSectionRow>
            <Field label="Fan control isn't available on this device" />
          </PanelSectionRow>
        ) : (
          <>
            <PanelSectionRow>
              <Field label="Fan" focusable={false}>
                {status?.fan_rpm != null ? `${status.fan_rpm} RPM` : "–"}
                {status?.temp_c != null ? ` · ${status.temp_c}°C` : ""}
              </Field>
            </PanelSectionRow>
            {PRESETS.map((p) => (
              <PanelSectionRow key={p.id}>
                <ButtonItem layout="below" onClick={() => pickPreset(p.id)}>
                  {status?.fan_preset === p.id ? `✓ ${p.label}` : p.label}
                </ButtonItem>
              </PanelSectionRow>
            ))}
          </>
        )}
      </PanelSection>

      <PanelSection title="Lossless Scaling">
        <PanelSectionRow>
          <ToggleField
            label="Lossless Scaling"
            description={
              status && !status.lsfg_installed
                ? "lsfg-vk is not installed"
                : "Games need launch option: LSFGVK_PROFILE=voiddeck LSFG_PROCESS=voiddeck %command%"
            }
            checked={status?.lsfg_enabled ?? false}
            disabled={!status?.lsfg_installed}
            onChange={toggleLossless}
          />
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => {
  const safety = addEventListener<[temp: number]>("fan_safety", (temp) => {
    toaster.toast({ title: "voiddeck", body: `${temp}°C reached, fan switched to Auto` });
  });

  return {
    name: "voiddeck",
    titleView: <div className={staticClasses.Title}>voiddeck</div>,
    content: <Content />,
    icon: <FaFan />,
    onDismount() {
      removeEventListener("fan_safety", safety);
    },
  };
});
