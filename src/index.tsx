import { ButtonItem, Field, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { addEventListener, callable, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useState } from "react";
import { FaFan } from "react-icons/fa";

type Status = {
  fan_supported: boolean;
  fan_driver: string | null;
  fan_preset: string;
  fan_rpm: number | null;
  temp_c: number | null;
  version: string;
  hwmon_names: string[];
  running_as_root: boolean;
  last_error: string | null;
  raw_mode: number | null;
  raw_pwm: number | null;
  hwmon_path: string | null;
  hottest: string | null;
  takeovers: number;
  overwrites: number;
  last_overwrite: string | null;
  safety_trips: number;
  last_safety: string | null;
};

const MODE_NAMES: Record<number, string> = { 0: "full speed", 1: "manual", 2: "auto" };

const getStatus = callable<[], Status>("get_status");
const setFanPreset = callable<[preset: string], boolean>("set_fan_preset");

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

  useEffect(() => {
    const refresh = async () => setStatus(await getStatus());
    refresh();
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, []);

  const pickPreset = async (id: string) => {
    if (await setFanPreset(id)) setStatus((s) => (s ? { ...s, fan_preset: id } : s));
    else toaster.toast({ title: "voiddeck", body: "Couldn't change fan speed" });
  };

  return (
    <>
      <PanelSection title="Status">
        <PanelSectionRow>
          <Field label="Fan speed" focusable={false}>
            {status?.fan_rpm != null ? `${status.fan_rpm} RPM` : "–"}
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field label="Temperature" focusable={false}>
            {status?.temp_c != null ? `${status.temp_c} °C` : "–"}
          </Field>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Fan">
        {status && !status.fan_supported ? (
          <PanelSectionRow>
            <Field
              label="Fan control isn't available on this device"
              description={`Sensors found: ${status.hwmon_names.join(", ") || "none"}`}
              focusable={true}
            />
          </PanelSectionRow>
        ) : (
          PRESETS.map((p) => (
            <PanelSectionRow key={p.id}>
              <ButtonItem layout="below" onClick={() => pickPreset(p.id)}>
                {status?.fan_preset === p.id ? `✓ ${p.label}` : p.label}
              </ButtonItem>
            </PanelSectionRow>
          ))
        )}
      </PanelSection>

      <PanelSection title="About">
        <PanelSectionRow>
          <Field label="Version" focusable={false}>
            {status?.version ? `v${status.version}` : "–"}
          </Field>
        </PanelSectionRow>
        {status?.fan_driver && (
          <PanelSectionRow>
            <Field label="Fan driver" focusable={false}>
              {status.fan_driver}
            </Field>
          </PanelSectionRow>
        )}
        {status?.raw_mode != null && (
          <PanelSectionRow>
            <Field label="Driver state" focusable={false}>
              {`${MODE_NAMES[status.raw_mode] ?? status.raw_mode} · PWM ${status.raw_pwm ?? "?"}/255`}
            </Field>
          </PanelSectionRow>
        )}
        {status && (
          <PanelSectionRow>
            <Field label="Running as root" focusable={false}>
              {status.running_as_root ? "yes" : "no"}
            </Field>
          </PanelSectionRow>
        )}
        {status?.hottest && (
          <PanelSectionRow>
            <Field label="Hottest sensor" focusable={false}>
              {status.hottest}
            </Field>
          </PanelSectionRow>
        )}
        {status && status.fan_driver && (
          <PanelSectionRow>
            <Field
              label="Taken back by another program"
              description="Times something else switched the fan off manual"
              focusable={true}
            >
              {status.takeovers}
            </Field>
          </PanelSectionRow>
        )}
        {status && status.fan_driver && (
          <PanelSectionRow>
            <Field
              label="Speed changed by another program"
              description={status.last_overwrite ?? "Times something else wrote a different fan speed"}
              focusable={true}
            >
              {status.overwrites}
            </Field>
          </PanelSectionRow>
        )}
        {status && status.fan_driver && (
          <PanelSectionRow>
            <Field label="Safety switches to Auto" description={status.last_safety ?? undefined} focusable={true}>
              {status.safety_trips}
            </Field>
          </PanelSectionRow>
        )}
        {status?.last_error && (
          <PanelSectionRow>
            <Field label="Last error" description={status.last_error} focusable={true} />
          </PanelSectionRow>
        )}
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
