import asyncio
import glob
import json
import os
import subprocess

import decky

# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------

# Preset id -> fraction of max fan speed. "auto" hands control back to the firmware/OS.
FAN_PRESETS = {
    "silent": 0.10,  # lowest speed; raise this if your fan stalls
    "25": 0.25,
    "50": 0.50,
    "75": 0.75,
    "100": 1.00,
    "auto": None,
}

# If any CPU/GPU temperature reaches this on a manual preset, switch back to Auto.
SAFETY_TEMP_C = 90.0
ENFORCE_INTERVAL_S = 2.0

# ---------------------------------------------------------------------------
# Fan drivers
#
#  * "pwm":       standard hwmon PWM interface (pwm1 0-255 + pwm1_enable 1=manual 2=auto).
#                 Used by the kernel's gpd-fan driver (GPD Win 5, Win 4, Win Mini, ...) and
#                 other handheld EC drivers (OneXPlayer, AYANEO, ...).
#  * "steamdeck": Steam Deck's fan1_target RPM interface + Valve's jupiter-fan-control service.
# ---------------------------------------------------------------------------

STEAMDECK_NAMES = ("steamdeck_hwmon", "jupiter")
PREFERRED_PWM_NAMES = ("gpdfan", "oxpec", "oxp_sensors", "ayaneo_ec", "ayaneo-ec", "asus_custom_fan_curve")
IGNORED_PWM_NAMES = ("amdgpu", "nvme")  # amdgpu pwm1 is a dGPU fan, not the system fan
VALVE_FAN_SERVICE = "jupiter-fan-control.service"
STEAMDECK_MAX_RPM = 7000

HWMON_ROOT = "/sys/class/hwmon"
POWER_SUPPLY_ROOT = "/sys/class/power_supply"
TEMP_SENSOR_NAMES = ("k10temp", "amdgpu", "acpitz", "zenpower")


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _read_int(path):
    v = _read(path)
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def _write(path, value):
    with open(path, "w") as f:
        f.write(str(value))


def hwmon_dirs():
    return sorted(glob.glob(os.path.join(HWMON_ROOT, "hwmon*")), key=lambda d: int(d.rsplit("hwmon", 1)[1] or 0))


def find_fan():
    """Return (kind, hwmon_dir, driver_name) for a controllable fan, or (None, None, None)."""
    dirs = [(d, _read(os.path.join(d, "name")) or "") for d in hwmon_dirs()]
    for d, name in dirs:
        if name in STEAMDECK_NAMES and os.path.exists(os.path.join(d, "fan1_target")):
            return "steamdeck", d, name
    pwm = [(d, n) for d, n in dirs
           if n not in IGNORED_PWM_NAMES
           and os.path.exists(os.path.join(d, "pwm1"))
           and os.path.exists(os.path.join(d, "pwm1_enable"))]
    pwm.sort(key=lambda x: x[1] not in PREFERRED_PWM_NAMES)
    if pwm:
        return "pwm", pwm[0][0], pwm[0][1]
    return None, None, None


def find_rpm_sensor(preferred_dir):
    """fan1_input of the controlled fan, else any non-GPU fan sensor (read-only)."""
    if preferred_dir and os.path.exists(os.path.join(preferred_dir, "fan1_input")):
        return os.path.join(preferred_dir, "fan1_input")
    for d in hwmon_dirs():
        if (_read(os.path.join(d, "name")) or "") in IGNORED_PWM_NAMES:
            continue
        p = os.path.join(d, "fan1_input")
        if os.path.exists(p):
            return p
    return None


def read_temps():
    """Return (display_temp, max_temp) in °C. Display prefers the CPU (k10temp Tctl)."""
    cpu, all_temps = None, []
    for d in hwmon_dirs():
        name = _read(os.path.join(d, "name"))
        if name not in TEMP_SENSOR_NAMES:
            continue
        for t in sorted(glob.glob(os.path.join(d, "temp*_input"))):
            v = _read_int(t)
            if v is not None and 0 < v < 150000:
                all_temps.append(v / 1000.0)
                if name in ("k10temp", "zenpower") and cpu is None:
                    cpu = v / 1000.0
    if not all_temps:
        v = _read_int("/sys/class/thermal/thermal_zone0/temp")
        if v:
            all_temps.append(v / 1000.0)
    if not all_temps:
        return None, None
    return (cpu if cpu is not None else max(all_temps)), max(all_temps)


def read_hottest():
    """Return (temp_c, "driver/sensor") of the hottest sensor the safety check uses."""
    best = (None, None)
    for d in hwmon_dirs():
        name = _read(os.path.join(d, "name"))
        if name not in TEMP_SENSOR_NAMES:
            continue
        for t in glob.glob(os.path.join(d, "temp*_input")):
            v = _read_int(t)
            if v is not None and 0 < v < 150000 and (best[0] is None or v / 1000.0 > best[0]):
                label = _read(t.replace("_input", "_label")) or os.path.basename(t).replace("_input", "")
                best = (v / 1000.0, f"{name}/{label}")
    return best


def _hwmon_by_name(name):
    for d in hwmon_dirs():
        if _read(os.path.join(d, "name")) == name:
            return d
    return None


def _labeled_temp(d, preferred_labels):
    """temp in °C of the first sensor whose label matches, else temp1."""
    if not d:
        return None
    inputs = sorted(glob.glob(os.path.join(d, "temp*_input")))
    for label in preferred_labels:
        for t in inputs:
            if (_read(t.replace("_input", "_label")) or "").lower() == label:
                v = _read_int(t)
                return round(v / 1000) if v else None
    v = _read_int(os.path.join(d, "temp1_input"))
    return round(v / 1000) if v else None


def _microwatts(path):
    v = _read_int(path)
    return round(v / 1_000_000, 1) if v else None


def read_battery_draw():
    """Battery discharge power in W (None while charging / unavailable)."""
    for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "BAT*"))):
        if (_read(os.path.join(b, "status")) or "").lower() != "discharging":
            continue
        w = _microwatts(os.path.join(b, "power_now"))
        if w is None:
            cur, volt = _read_int(os.path.join(b, "current_now")), _read_int(os.path.join(b, "voltage_now"))
            if cur and volt:
                w = round(abs(cur) * volt / 1e12, 1)
        if w is not None:
            return abs(w)
    return None


def read_battery_energy_wh():
    """Remaining battery energy in Wh (from energy_now, or charge_now x voltage)."""
    for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "BAT*"))):
        e = _read_int(os.path.join(b, "energy_now"))
        if e:
            return e / 1e6
        q, volt = _read_int(os.path.join(b, "charge_now")), _read_int(os.path.join(b, "voltage_now"))
        if q and volt:
            return q * volt / 1e12
    return None


BATTERY_AVG_WINDOW = 30  # samples x ENFORCE_INTERVAL_S = ~60 s average

# ---------------------------------------------------------------------------
# Battery charge limit
#
# steamos-manager has no BatteryChargeLimit1 backend for the GPD Win 5's EC, so we set
# the limit ourselves, through the first backend that works:
#
#  * "sysfs": the kernel's standard power_supply attribute charge_control_end_threshold,
#             when a kernel driver exposes it.
#  * "gpd_ec": GPD Win 5 only. EC RAM byte 0x1D holds the BIOS "Battery Full Charge
#             Settings" value as a plain percentage (found by dumping EC RAM with the
#             BIOS set to 60/90/100; no ACPI table names that byte). Written through
#             the kernel's ec_sys debugfs file, which uses the kernel's own EC locking.
#             Guards: exact DMI model match, and the byte must already hold one of the
#             BIOS values before we ever write it.
#
# The values match the Win 5 BIOS options.
# ---------------------------------------------------------------------------

CHARGE_LIMITS = (60, 70, 80, 90, 100)
CHARGE_END_ATTR = "charge_control_end_threshold"
CHARGE_CHECK_TICKS = 15  # re-check every ~30 s, e.g. after resume from sleep

EC_IO = "/sys/kernel/debug/ec/ec0/io"
EC_WRITE_SUPPORT = "/sys/module/ec_sys/parameters/write_support"
GPD_EC_CHARGE_LIMIT = 0x1D
# (sys_vendor, product_name) of models whose EC byte 0x1D was verified to be the charge limit.
GPD_EC_MODELS = {
    ("GPD", "G1618-05"),  # GPD Win 5
}


def _is_system_battery(b):
    """The device's own battery, not a peripheral's (e.g. hidpp_battery_* from a Logitech receiver)."""
    return _read(os.path.join(b, "type")) == "Battery" and _read(os.path.join(b, "scope")) != "Device"


def system_batteries():
    return [b for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "*"))) if _is_system_battery(b)]


def dmi_model():
    return (_read("/sys/class/dmi/id/sys_vendor") or "", _read("/sys/class/dmi/id/product_name") or "")


def is_gpd():
    """The charge limit stays off elsewhere. On a Steam Deck, for example, Steam already has
    its own battery charge limit, and the two would fight."""
    return dmi_model()[0] == "GPD"


class SysfsChargeLimit:
    def __init__(self, battery):
        self.path = os.path.join(battery, CHARGE_END_ATTR)
        self.name = f"{os.path.basename(battery)} {CHARGE_END_ATTR}"

    def read(self):
        return _read_int(self.path)

    def write(self, value):
        _write(self.path, value)


class GpdEcChargeLimit:
    name = f"GPD EC 0x{GPD_EC_CHARGE_LIMIT:02X}"

    @staticmethod
    def load_ec_sys():
        """Load ec_sys with write support (reloading it if it was loaded read-only)."""
        if _read(EC_WRITE_SUPPORT) == "Y" and os.path.exists(EC_IO):
            return
        if os.path.exists(EC_WRITE_SUPPORT):
            subprocess.run(["modprobe", "-r", "ec_sys"], capture_output=True, timeout=10)
        r = subprocess.run(["modprobe", "ec_sys", "write_support=1"], capture_output=True, text=True, timeout=10)
        if r.returncode != 0 or not os.path.exists(EC_IO):
            raise OSError(f"couldn't load ec_sys: {r.stderr.strip() or 'no ' + EC_IO}")

    def read(self):
        try:
            with open(EC_IO, "rb") as f:
                f.seek(GPD_EC_CHARGE_LIMIT)
                b = f.read(1)
            return b[0] if b else None
        except OSError:
            return None

    def write(self, value):
        if value not in CHARGE_LIMITS:
            raise ValueError(f"refusing to write {value} to the EC")
        self.load_ec_sys()
        with open(EC_IO, "r+b", buffering=0) as f:
            f.seek(GPD_EC_CHARGE_LIMIT)
            f.write(bytes([value]))
        seen = self.read()
        if seen != value:
            raise OSError(f"EC read back {seen}, expected {value}")


def find_charge_limiter():
    """Return (backend, why_not). backend is None when no way to set the limit was found."""
    if not is_gpd():
        return None, "charge limit is only managed on GPD devices"
    for b in system_batteries():
        if os.path.exists(os.path.join(b, CHARGE_END_ATTR)):
            return SysfsChargeLimit(b), None
    model = dmi_model()
    if model not in GPD_EC_MODELS:
        return None, f"model {model[0]} {model[1]} isn't in the EC charge-limit list"
    ec = GpdEcChargeLimit()
    try:
        ec.load_ec_sys()
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    current = ec.read()
    if current not in CHARGE_LIMITS:
        # Unknown firmware layout: never write.
        return None, f"EC byte 0x{GPD_EC_CHARGE_LIMIT:02X} is {current}, not a BIOS charge limit value"
    return ec, None


def battery_status(battery):
    """Battery status, corrected for the EC's charge-limit hold.

    While the limit holds the battery, the Win 5 EC still reports "Charging" (it means the
    charger is plugged in) although no current goes into the battery.
    """
    if not battery:
        return None
    status = _read(os.path.join(battery, "status"))
    if status == "Charging":
        cur = _read_int(os.path.join(battery, "current_now"))
        pwr = _read_int(os.path.join(battery, "power_now"))
        if (cur is not None and abs(cur) < 50_000) or (cur is None and pwr is not None and abs(pwr) < 500_000):
            return "Held at limit (powered by charger)"
    return status


def battery_charge_rate_w(battery):
    """Power going into the battery in W while the charger is plugged in (0 when held), else None."""
    if not battery or _read(os.path.join(battery, "status")) not in ("Charging", "Not charging", "Full"):
        return None
    pwr = _read_int(os.path.join(battery, "power_now"))
    if pwr is None:
        cur, volt = _read_int(os.path.join(battery, "current_now")), _read_int(os.path.join(battery, "voltage_now"))
        if cur is None or volt is None:
            return None
        pwr = cur * volt / 1e6
    return round(abs(pwr) / 1e6, 1)


def battery_diagnostics():
    """Battery names and their charge-related attributes, for the unsupported message."""
    out = []
    for b in system_batteries():
        attrs = sorted(a for a in os.listdir(b) if a.startswith("charge_"))
        out.append(f"{os.path.basename(b)}: {', '.join(attrs) or 'no charge_* attributes'}")
    return out


def read_sensors():
    gpu = _hwmon_by_name("amdgpu")
    cpu = _hwmon_by_name("k10temp") or _hwmon_by_name("zenpower")
    apu_power = None
    if gpu:
        apu_power = _microwatts(os.path.join(gpu, "power1_input")) or _microwatts(os.path.join(gpu, "power1_average"))
    return {
        "cpu_temp_c": _labeled_temp(cpu, ("tctl", "tdie")),
        "gpu_temp_c": _labeled_temp(gpu, ("edge",)),
        "ssd_temp_c": _labeled_temp(_hwmon_by_name("nvme"), ("composite",)),
        "apu_power_w": apu_power,
        "battery_draw_w": read_battery_draw(),
    }


def systemctl(action, unit):
    try:
        return subprocess.run(["systemctl", action, unit], capture_output=True, text=True, timeout=10)
    except Exception as e:  # noqa: BLE001
        decky.logger.error(f"systemctl {action} {unit} failed: {e}")
        return None


def service_active():
    r = systemctl("is-active", VALVE_FAN_SERVICE)
    return r is not None and r.stdout.strip() == "active"


class Plugin:
    fan_preset = "auto"
    kind = None
    hwmon = None
    driver = None
    rpm_path = None
    last_error = None
    takeovers = 0
    safety_trips = 0
    last_safety = None
    _manual_active = False
    _last_pwm = None
    overwrites = 0
    last_overwrite = None
    _task = None
    _ticks = 0
    charge_limit = None  # None = leave the EC/BIOS setting alone
    battery = None  # power_supply dir, for status/capacity
    charger = None  # SysfsChargeLimit / GpdEcChargeLimit
    charger_why_not = None
    charge_error = None

    # ---------- settings ----------
    def _settings_path(self):
        return os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "settings.json")

    def _load(self):
        try:
            with open(self._settings_path()) as f:
                s = json.load(f)
            if s.get("fan_preset") in FAN_PRESETS:
                self.fan_preset = s["fan_preset"]
            if s.get("charge_limit") in CHARGE_LIMITS:
                self.charge_limit = s["charge_limit"]
        except Exception as e:  # noqa: BLE001 - settings must never block fan control
            if not isinstance(e, FileNotFoundError):
                decky.logger.warning(f"loading settings failed: {e}")

    def _save(self):
        try:
            os.makedirs(decky.DECKY_PLUGIN_SETTINGS_DIR, exist_ok=True)
            with open(self._settings_path(), "w") as f:
                json.dump({"fan_preset": self.fan_preset, "charge_limit": self.charge_limit}, f)
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"saving settings failed: {e}")

    # ---------- fan ----------
    def _apply_fan(self, preset=None):
        preset = preset or self.fan_preset
        if not self.hwmon:
            return
        try:
            if self.kind == "pwm":
                self._apply_pwm(preset)
            elif self.kind == "steamdeck":
                self._apply_steamdeck(preset)
            self.last_error = None
        except Exception as e:  # noqa: BLE001
            msg = f"{preset}: {type(e).__name__}: {e}"
            if msg != self.last_error:
                decky.logger.error(f"applying fan preset {msg}")
            self.last_error = msg

    def _apply_pwm(self, preset):
        enable = os.path.join(self.hwmon, "pwm1_enable")
        if preset == "auto":
            self._manual_active = False
            self._last_pwm = None
            if _read_int(enable) != 2:
                _write(enable, 2)
            return
        # Only switch mode when needed: gpd-fan resets the speed to 100% on every switch to manual.
        if _read_int(enable) != 1:
            if self._manual_active:
                # We had it in manual and something else switched it back.
                self.takeovers += 1
                if self.takeovers in (1, 10, 100):
                    decky.logger.warning(f"fan mode was changed by something else ({self.takeovers} times)")
            _write(enable, 1)
        pwm_path = os.path.join(self.hwmon, "pwm1")
        target = max(1, round(255 * FAN_PRESETS[preset]))
        if self._manual_active and self._last_pwm is not None:
            seen = _read_int(pwm_path)
            if seen is not None and seen != self._last_pwm:
                # Mode stayed manual but someone else wrote a different speed.
                self.overwrites += 1
                self.last_overwrite = f"found {seen}/255, expected {self._last_pwm}/255"
                if self.overwrites in (1, 10, 100):
                    decky.logger.warning(f"fan speed overwritten by something else: {self.last_overwrite} "
                                         f"({self.overwrites} times)")
        self._manual_active = True
        _write(pwm_path, target)
        self._last_pwm = target

    def _apply_steamdeck(self, preset):
        recalc = os.path.join(self.hwmon, "recalculate")
        if preset == "auto":
            if os.path.exists(recalc):
                _write(recalc, 0)
            if not service_active():
                systemctl("start", VALVE_FAN_SERVICE)
            return
        if service_active():
            systemctl("stop", VALVE_FAN_SERVICE)
        if os.path.exists(recalc):
            _write(recalc, 1)
        _write(os.path.join(self.hwmon, "fan1_target"), int(STEAMDECK_MAX_RPM * FAN_PRESETS[preset]))

    def _sample_battery(self):
        draw = read_battery_draw()
        if draw is None:
            self._draw_samples = []  # charging/unplugged change: start a fresh average
            return
        self._draw_samples = (getattr(self, "_draw_samples", []) + [draw])[-BATTERY_AVG_WINDOW:]

    def _battery_time_min(self):
        samples = getattr(self, "_draw_samples", [])
        energy = read_battery_energy_wh()
        if not samples or energy is None:
            return None
        avg = sum(samples) / len(samples)
        return round(energy / avg * 60) if avg > 0.5 else None

    async def _enforce_loop(self):
        while True:
            try:
                self._sample_battery()
            except Exception as e:  # noqa: BLE001
                decky.logger.error(f"battery sample error: {e}")
            if self._ticks % CHARGE_CHECK_TICKS == 0:
                self._apply_charge_limit()
            self._ticks += 1
            try:
                if self.fan_preset != "auto":
                    temp, sensor = read_hottest()
                    if temp is None:
                        _, temp = read_temps()
                    if temp is not None and temp >= SAFETY_TEMP_C:
                        self.safety_trips += 1
                        self.last_safety = f"{temp:.0f}°C on {sensor or 'thermal_zone0'} (preset {self.fan_preset})"
                        decky.logger.warning(f"safety: {self.last_safety}; switching to Auto")
                        self.fan_preset = "auto"
                        self._save()
                        self._apply_fan()
                        await decky.emit("fan_safety", round(temp))
                    else:
                        self._apply_fan()  # firmware or other tools can take control back; reassert
            except Exception as e:  # noqa: BLE001
                decky.logger.error(f"fan loop error: {e}")
            await asyncio.sleep(ENFORCE_INTERVAL_S)

    async def set_fan_preset(self, preset: str) -> bool:
        if preset not in FAN_PRESETS or not self.hwmon:
            return False
        self.fan_preset = preset
        self._save()
        self._apply_fan()
        return True

    # ---------- battery charge limit ----------
    def _read_charge_limit(self):
        return self.charger.read() if self.charger else None

    def _apply_charge_limit(self):
        """Write the saved limit if it differs (some firmware resets it on boot or resume)."""
        if not self.charger or self.charge_limit is None:
            return
        if self._read_charge_limit() == self.charge_limit:
            self.charge_error = None
            return
        try:
            self.charger.write(self.charge_limit)
            self.charge_error = None
            decky.logger.info(f"charge limit set to {self.charge_limit}% via {self.charger.name}")
        except Exception as e:  # noqa: BLE001
            msg = f"{self.charge_limit}%: {type(e).__name__}: {e}"
            if msg != self.charge_error:
                decky.logger.error(f"setting charge limit {msg}")
            self.charge_error = msg

    async def set_charge_limit(self, limit: int) -> bool:
        if limit not in CHARGE_LIMITS or not self.charger:
            return False
        self.charge_limit = limit
        self._save()
        self._apply_charge_limit()
        return self.charge_error is None

    async def get_status(self) -> dict:
        rpm = _read_int(self.rpm_path) if self.rpm_path else None
        temp, _ = read_temps()
        return {
            "fan_supported": self.hwmon is not None,
            "fan_driver": self.driver,
            "fan_preset": self.fan_preset,
            "fan_rpm": rpm,
            "temp_c": round(temp) if temp is not None else None,
            "version": decky.DECKY_PLUGIN_VERSION,
            "running_as_root": os.geteuid() == 0,
            "hottest": (lambda h: f"{h[0]:.0f}°C ({h[1]})" if h[0] is not None else None)(read_hottest()),
            "safety_temp_c": round(SAFETY_TEMP_C),
            "sensors": {**read_sensors(), "battery_time_min": self._battery_time_min()},
            "safety_trips": self.safety_trips,
            "last_safety": self.last_safety,
            "last_error": self.last_error,
            "raw_mode": _read_int(os.path.join(self.hwmon, "pwm1_enable")) if self.kind == "pwm" else None,
            "raw_pwm": _read_int(os.path.join(self.hwmon, "pwm1")) if self.kind == "pwm" else None,
            "hwmon_path": self.hwmon,
            "hwmon_names": [(_read(os.path.join(d, "name")) or "?") for d in hwmon_dirs()],
            "device": {"gpd": is_gpd()},
            "battery": {
                "supported": self.charger is not None,
                "name": self.charger.name if self.charger else None,
                "limit": self.charge_limit,
                "current_limit": self._read_charge_limit(),
                "status": battery_status(self.battery),
                "charge_rate_w": battery_charge_rate_w(self.battery),
                "capacity": _read_int(os.path.join(self.battery, "capacity")) if self.battery else None,
                "error": self.charge_error,
                "diagnostics": [] if self.charger else
                [d for d in (*battery_diagnostics(), self.charger_why_not, "DMI: " + " / ".join(dmi_model())) if d],
            },
        }

    # ---------- lifecycle ----------
    async def _main(self):
        self.kind, self.hwmon, self.driver = find_fan()
        self.rpm_path = find_rpm_sensor(self.hwmon)
        bats = system_batteries()
        self.battery = bats[0] if bats else None
        self.charger, self.charger_why_not = find_charge_limiter()
        decky.logger.info(f"voiddeck {decky.DECKY_PLUGIN_VERSION}: fan driver={self.driver} kind={self.kind} "
                          f"path={self.hwmon} rpm={self.rpm_path} charge_limit={self.charger.name if self.charger else self.charger_why_not}")
        self._load()
        self._apply_fan()
        self._apply_charge_limit()
        self._task = asyncio.get_event_loop().create_task(self._enforce_loop())

    async def _unload(self):
        if self._task:
            self._task.cancel()
        # Never leave the fan pinned while the plugin isn't running to watch temps.
        self._apply_fan("auto")
        decky.logger.info("voiddeck unloaded; fan returned to Auto")

    async def _uninstall(self):
        self._apply_fan("auto")
