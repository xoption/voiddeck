import { ButtonItem, DialogButton, Field, Navigation, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { addEventListener, callable, definePlugin, removeEventListener, routerHook, toaster } from "@decky/api";
import { ReactNode, useEffect, useState } from "react";
import { FaChevronDown, FaChevronRight, FaFan } from "react-icons/fa";
import { Editor } from "./controller/Editor";
import { WIRE_VIEW_ROUTE, WireView, WireViewSection, hasWireView } from "./controller/WireView";

const MAPPING_ROUTE = "/voiddeck/buttons";

type Status = {
  fan_supported: boolean;
  fan_driver: string | null;
  fan_preset: string;
  fan_rpm: number | null;
  temp_c: number | null;
  version: string;
  hwmon_names: string[];
  running_as_root: boolean;
  root_helper: boolean;
  last_error: string | null;
  raw_mode: number | null;
  raw_pwm: number | null;
  hwmon_path: string | null;
  hottest: string | null;
  safety_temp_c: number;
  sensors: {
    cpu_temp_c: number | null;
    gpu_temp_c: number | null;
    ssd_temp_c: number | null;
    apu_power_w: number | null;
    battery_draw_w: number | null;
    battery_time_min: number | null;
  };
  safety_trips: number;
  last_safety: string | null;
  device: { gpd: boolean; controller: string | null };
  battery: {
    supported: boolean;
    name: string | null;
    limit: number | null;
    current_limit: number | null;
    status: string | null;
    charge_rate_w: number | null;
    capacity: number | null;
    error: string | null;
    diagnostics: string[];
  };
};

const MODE_NAMES: Record<number, string> = { 0: "full speed", 1: "manual", 2: "auto" };

const fmt = (v: number | null | undefined, unit: string) => (v != null ? `${v} ${unit}` : "–");

const fmtDuration = (min: number) => (min >= 60 ? `${Math.floor(min / 60)} h ${min % 60} min` : `${min} min`);

const getStatus = callable<[], Status>("get_status");
const setFanPreset = callable<[preset: string], boolean>("set_fan_preset");
const setChargeLimit = callable<[limit: number], boolean>("set_charge_limit");

const CHARGE_LIMITS = [60, 70, 80, 90, 100];

const PRESETS: { id: string; label: string }[] = [
  { id: "silent", label: "1 · Silent" },
  { id: "25", label: "2 · 25%" },
  { id: "50", label: "3 · 50%" },
  { id: "75", label: "4 · 75%" },
  { id: "100", label: "5 · 100%" },
  { id: "auto", label: "Auto" },
];

type SectionId = "fan" | "sensors" | "battery" | "buttons" | "about";

function CollapsibleSection(props: { title: string; open: boolean; onToggle: () => void; children: ReactNode }) {
  return (
    <PanelSection>
      <PanelSectionRow>
        <DialogButton
          onClick={props.onToggle}
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            width: "100%",
            minWidth: 0,
            padding: "8px 12px",
            background: "transparent",
          }}
        >
          <span className={staticClasses.PanelSectionTitle} style={{ padding: 0, margin: 0 }}>
            {props.title}
          </span>
          {props.open ? <FaChevronDown /> : <FaChevronRight />}
        </DialogButton>
      </PanelSectionRow>
      {props.open && props.children}
    </PanelSection>
  );
}

function Content() {
  const [status, setStatus] = useState<Status | null>(null);
  const [open, setOpen] = useState<Record<SectionId, boolean>>({ fan: false, sensors: false, battery: false, buttons: false, about: false });
  const toggle = (id: SectionId) => () => setOpen((o) => ({ ...o, [id]: !o[id] }));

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

  const pickChargeLimit = async (limit: number) => {
    if (await setChargeLimit(limit)) setStatus(await getStatus());
    else toaster.toast({ title: "voiddeck", body: "Couldn't change the charge limit" });
  };

  const battery = status?.battery;

  return (
    <>
      <CollapsibleSection title="Fan" open={open.fan} onToggle={toggle("fan")}>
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
        {status && status.fan_driver && (
          <PanelSectionRow>
            <Field label={`Safety switch to Auto at ${status.safety_temp_c}°C`} description={status.last_safety ?? undefined} focusable={true}>
              {status.safety_trips}
            </Field>
          </PanelSectionRow>
        )}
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
      </CollapsibleSection>

      <CollapsibleSection title="Sensors" open={open.sensors} onToggle={toggle("sensors")}>
        <PanelSectionRow>
          <Field label="Fan speed" focusable={false}>
            {fmt(status?.fan_rpm, "RPM")}
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field label="CPU" focusable={false}>
            {fmt(status?.sensors.cpu_temp_c, "°C")}
          </Field>
        </PanelSectionRow>
        <PanelSectionRow>
          <Field label="GPU" focusable={false}>
            {fmt(status?.sensors.gpu_temp_c, "°C")}
          </Field>
        </PanelSectionRow>
        {status?.sensors.ssd_temp_c != null && (
          <PanelSectionRow>
            <Field label="SSD" focusable={false}>
              {fmt(status.sensors.ssd_temp_c, "°C")}
            </Field>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <Field label="APU power" focusable={false}>
            {fmt(status?.sensors.apu_power_w, "W")}
          </Field>
        </PanelSectionRow>
        {status?.sensors.battery_draw_w != null && (
          <PanelSectionRow>
            <Field label="Battery draw" focusable={false}>
              {fmt(status.sensors.battery_draw_w, "W")}
            </Field>
          </PanelSectionRow>
        )}
        {status?.sensors.battery_draw_w != null && status.sensors.battery_time_min != null && (
          <PanelSectionRow>
            <Field label="Battery time left" description="At the average draw over the last minute" focusable={false}>
              {`~${fmtDuration(status.sensors.battery_time_min)}`}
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
      </CollapsibleSection>

      {status?.device.gpd && (
        <CollapsibleSection title="Battery Management" open={open.battery} onToggle={toggle("battery")}>
          {battery && !battery.supported ? (
            <PanelSectionRow>
              <Field
                label="Charge limit isn't available on this device"
                description={`You can still set it in the BIOS (Battery Full Charge Settings). Details: ${battery.diagnostics.join("; ") || "no battery"}`}
                focusable={true}
              />
            </PanelSectionRow>
          ) : (
            <>
              <PanelSectionRow>
                <Field
                  label="Current limit"
                  description={battery?.limit == null ? "Not set by voiddeck (using the BIOS/EC setting)" : undefined}
                  focusable={false}
                >
                  {fmt(battery?.current_limit, "%")}
                </Field>
              </PanelSectionRow>
              {battery?.name && (
                <PanelSectionRow>
                  <Field label="Method" focusable={false}>
                    {battery.name}
                  </Field>
                </PanelSectionRow>
              )}
              {battery?.capacity != null && (
                <PanelSectionRow>
                  <Field label="Battery" focusable={false}>
                    {`${battery.capacity}%${battery.status ? ` · ${battery.status}` : ""}`}
                  </Field>
                </PanelSectionRow>
              )}
              {battery?.charge_rate_w != null && (
                <PanelSectionRow>
                  <Field label="Charge rate" description="Power going into the battery" focusable={false}>
                    {fmt(battery.charge_rate_w, "W")}
                  </Field>
                </PanelSectionRow>
              )}
              <PanelSectionRow>
                <Field
                  label="Changes take a moment"
                  description="After you change the limit, the charge rate may take a bit to update while the charger and battery renegotiate."
                  focusable={true}
                />
              </PanelSectionRow>
              {CHARGE_LIMITS.map((l) => (
                <PanelSectionRow key={l}>
                  <ButtonItem layout="below" onClick={() => pickChargeLimit(l)}>
                    {battery?.limit === l ? `✓ Stop at ${l}%` : `Stop at ${l}%`}
                  </ButtonItem>
                </PanelSectionRow>
              ))}
              {battery?.error && (
                <PanelSectionRow>
                  <Field label="Charge limit error" description={battery.error} focusable={true} />
                </PanelSectionRow>
              )}
            </>
          )}
        </CollapsibleSection>
      )}

      {status?.device.controller && (
        <CollapsibleSection title="Button Mapping" open={open.buttons} onToggle={toggle("buttons")}>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              description={`Choose what each button on the ${status.device.controller} does`}
              onClick={() => {
                Navigation.CloseSideMenus();
                Navigation.Navigate(MAPPING_ROUTE);
              }}
            >
              Open button mapping
            </ButtonItem>
          </PanelSectionRow>
          {hasWireView(status.device.controller) && <WireViewSection />}
        </CollapsibleSection>
      )}

      <CollapsibleSection title="About" open={open.about} onToggle={toggle("about")}>
        <PanelSectionRow>
          <Field label="Version" focusable={false}>
            {status?.version ? `v${status.version}` : "–"}
          </Field>
        </PanelSectionRow>
        {status && (
          <PanelSectionRow>
            <Field label="Running as root" focusable={false}>
              {status.running_as_root ? "yes" : "no"}
            </Field>
          </PanelSectionRow>
        )}
        {status && (
          <PanelSectionRow>
            <Field label="Fan helper" description="Sets the fan and the charge limit, as root" focusable={false}>
              {status.root_helper ? "running" : "stopped"}
            </Field>
          </PanelSectionRow>
        )}
        {status?.last_error && (
          <PanelSectionRow>
            <Field label="Last error" description={status.last_error} focusable={true} />
          </PanelSectionRow>
        )}
      </CollapsibleSection>
    </>
  );
}

export default definePlugin(() => {
  routerHook.addRoute(MAPPING_ROUTE, () => <Editor />, { exact: true });
  routerHook.addRoute(WIRE_VIEW_ROUTE, () => <WireView />, { exact: true });

  const safety = addEventListener<[temp: number | null]>("fan_safety", (temp) => {
    const why = temp != null ? `${temp}°C reached` : "No temperature readings";
    toaster.toast({ title: "voiddeck", body: `${why}, fan switched to Auto` });
  });

  return {
    name: "voiddeck",
    titleView: <div className={staticClasses.Title}>voiddeck</div>,
    content: <Content />,
    icon: <FaFan />,
    onDismount() {
      removeEventListener("fan_safety", safety);
      routerHook.removeRoute(MAPPING_ROUTE);
      routerHook.removeRoute(WIRE_VIEW_ROUTE);
    },
  };
});
