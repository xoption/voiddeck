import asyncio
import glob
import json
import os
import pwd
import re
import subprocess

import decky

# ---------------------------------------------------------------------------
# Fan control
# ---------------------------------------------------------------------------

VALVE_FAN_SERVICE = "jupiter-fan-control.service"
HWMON_NAMES = ("steamdeck_hwmon", "jupiter")
DEFAULT_MAX_RPM = 7000
SILENT_RPM = 1200  # lowest preset; raise this if your fan stalls at this speed

# Preset id -> fraction of max RPM. "silent" uses SILENT_RPM, "auto" hands control back to SteamOS.
FAN_PRESETS = {
    "silent": None,
    "25": 0.25,
    "50": 0.50,
    "75": 0.75,
    "100": 1.00,
    "auto": None,
}

# If any CPU/GPU temperature reaches this while a manual preset is active,
# switch back to Auto so the Deck can't cook itself on the Silent preset.
SAFETY_TEMP_C = 90.0
ENFORCE_INTERVAL_S = 2.0

# ---------------------------------------------------------------------------
# Lossless Scaling (lsfg-vk)
# ---------------------------------------------------------------------------

# Games opt in with the launch option:  LSFGVK_PROFILE=voiddeck LSFG_PROCESS=voiddeck %command%
# (LSFGVK_PROFILE is lsfg-vk v2, LSFG_PROCESS is v1; setting both works with either version.)
LSFG_PROFILE = "voiddeck"
LSFG_MULTIPLIER = 2
BLOCK_START = "# >>> voiddeck managed block (do not edit) >>>"
BLOCK_END = "# <<< voiddeck managed block <<<"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _write(path, value):
    with open(path, "w") as f:
        f.write(str(value))


def find_fan_hwmon():
    for d in glob.glob("/sys/class/hwmon/hwmon*"):
        if _read(os.path.join(d, "name")) in HWMON_NAMES and os.path.exists(os.path.join(d, "fan1_target")):
            return d
    return None


def read_max_temp():
    temps = []
    for d in glob.glob("/sys/class/hwmon/hwmon*"):
        if _read(os.path.join(d, "name")) in ("k10temp", "amdgpu", "acpitz"):
            for t in glob.glob(os.path.join(d, "temp*_input")):
                v = _read(t)
                if v and v.lstrip("-").isdigit():
                    temps.append(int(v) / 1000.0)
    if not temps:
        v = _read("/sys/class/thermal/thermal_zone0/temp")
        if v and v.isdigit():
            temps.append(int(v) / 1000.0)
    return max(temps) if temps else None


def systemctl(action, unit):
    try:
        return subprocess.run(["systemctl", action, unit], capture_output=True, text=True, timeout=10)
    except Exception as e:  # noqa: BLE001
        decky.logger.error(f"systemctl {action} {unit} failed: {e}")
        return None


def service_active():
    r = systemctl("is-active", VALVE_FAN_SERVICE)
    return r is not None and r.stdout.strip() == "active"


def user_home():
    return decky.DECKY_USER_HOME


def lsfg_conf_path():
    return os.path.join(user_home(), ".config", "lsfg-vk", "conf.toml")


def lsfg_installed():
    dirs = [
        os.path.join(user_home(), ".local", "share", "vulkan", "implicit_layer.d"),
        "/usr/share/vulkan/implicit_layer.d",
        "/etc/vulkan/implicit_layer.d",
    ]
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*.json")):
            name = os.path.basename(f).lower()
            if "lsfg" in name or "ls_frame_generation" in name:
                return True
    return os.path.exists(os.path.join(user_home(), ".local", "bin", "lsfg-vk-cli"))


def lsfg_conf_version(text):
    m = re.search(r"^\s*version\s*=\s*(\d+)", text, re.M)
    return int(m.group(1)) if m else 2


def chown_to_user(path):
    try:
        pw = pwd.getpwnam(decky.DECKY_USER)
        os.chown(path, pw.pw_uid, pw.pw_gid)
    except Exception as e:  # noqa: BLE001
        decky.logger.warning(f"chown {path} failed: {e}")


def strip_block(text):
    if BLOCK_START not in text:
        return text
    before, rest = text.split(BLOCK_START, 1)
    after = rest.split(BLOCK_END, 1)[1] if BLOCK_END in rest else ""
    return before.rstrip() + "\n" + after.lstrip("\n")


class Plugin:
    fan_preset = "auto"
    lsfg_enabled = False
    hwmon = None
    _task = None

    # ---------- settings ----------
    def _settings_path(self):
        return os.path.join(decky.DECKY_SETTINGS_DIR, "settings.json")

    def _load(self):
        try:
            with open(self._settings_path()) as f:
                s = json.load(f)
            if s.get("fan_preset") in FAN_PRESETS:
                self.fan_preset = s["fan_preset"]
        except (OSError, ValueError):
            pass

    def _save(self):
        os.makedirs(decky.DECKY_SETTINGS_DIR, exist_ok=True)
        with open(self._settings_path(), "w") as f:
            json.dump({"fan_preset": self.fan_preset}, f)

    # ---------- fan ----------
    def _max_rpm(self):
        v = _read(os.path.join(self.hwmon, "fan1_max")) if self.hwmon else None
        return int(v) if v and v.isdigit() and int(v) > 0 else DEFAULT_MAX_RPM

    def _target_rpm(self, preset):
        if preset == "silent":
            return SILENT_RPM
        return int(self._max_rpm() * FAN_PRESETS[preset])

    def _apply_fan(self):
        if not self.hwmon:
            return
        if self.fan_preset == "auto":
            try:
                _write(os.path.join(self.hwmon, "recalculate"), 0)
            except OSError:
                pass
            if not service_active():
                systemctl("start", VALVE_FAN_SERVICE)
            return
        if service_active():
            systemctl("stop", VALVE_FAN_SERVICE)
        try:
            recalc = os.path.join(self.hwmon, "recalculate")
            if os.path.exists(recalc):
                _write(recalc, 1)
            _write(os.path.join(self.hwmon, "fan1_target"), self._target_rpm(self.fan_preset))
        except OSError as e:
            decky.logger.error(f"writing fan target failed: {e}")

    async def _enforce_loop(self):
        while True:
            try:
                if self.fan_preset != "auto":
                    temp = read_max_temp()
                    if temp is not None and temp >= SAFETY_TEMP_C:
                        decky.logger.warning(f"{temp:.0f}C reached on preset {self.fan_preset}; switching to Auto")
                        self.fan_preset = "auto"
                        self._save()
                        self._apply_fan()
                        await decky.emit("fan_safety", round(temp))
                    else:
                        self._apply_fan()  # SteamOS/EC can take control back; keep reasserting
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

    async def get_status(self) -> dict:
        rpm = _read(os.path.join(self.hwmon, "fan1_input")) if self.hwmon else None
        temp = read_max_temp()
        return {
            "fan_supported": self.hwmon is not None,
            "fan_preset": self.fan_preset,
            "fan_rpm": int(rpm) if rpm and rpm.isdigit() else None,
            "temp_c": round(temp) if temp is not None else None,
            "lsfg_installed": lsfg_installed(),
            "lsfg_enabled": self._lsfg_read_enabled(),
        }

    # ---------- lossless scaling ----------
    def _lsfg_read_enabled(self):
        text = _read(lsfg_conf_path()) or ""
        if BLOCK_START not in text:
            return False
        block = text.split(BLOCK_START, 1)[1].split(BLOCK_END, 1)[0]
        return f"multiplier = {LSFG_MULTIPLIER}" in block

    async def set_lossless(self, enabled: bool) -> bool:
        path = lsfg_conf_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            chown_to_user(os.path.dirname(path))
            text = _read(path) or ""
            if not text.strip():
                text = "version = 2\n\n[global]\n"
            version = lsfg_conf_version(text)
            text = strip_block(text).rstrip() + "\n\n"
            # multiplier 1 = no generated frames, i.e. off. In v2 the multiplier hot-reloads,
            # so the toggle also works while a game is running.
            mult = LSFG_MULTIPLIER if enabled else 1
            if version >= 2:
                body = (
                    "[[profile]]\n"
                    f'name = "{LSFG_PROFILE}"\n'
                    f"multiplier = {mult}\n"
                    "flow_scale = 1.0\n"
                    "performance_mode = true\n"
                )
            else:
                body = (
                    "[[game]]\n"
                    f'exe = "{LSFG_PROFILE}"\n'
                    f"multiplier = {mult}\n"
                    "flow_scale = 1.0\n"
                    "performance_mode = true\n"
                    "hdr_mode = false\n"
                )
            text += f"{BLOCK_START}\n{body}{BLOCK_END}\n"
            with open(path, "w") as f:
                f.write(text)
            chown_to_user(path)
            return True
        except OSError as e:
            decky.logger.error(f"writing {path} failed: {e}")
            return False

    # ---------- lifecycle ----------
    async def _main(self):
        self.hwmon = find_fan_hwmon()
        decky.logger.info(f"voiddeck loaded; fan hwmon: {self.hwmon}")
        self._load()
        self._apply_fan()
        self._task = asyncio.get_event_loop().create_task(self._enforce_loop())

    async def _unload(self):
        if self._task:
            self._task.cancel()
        # Never leave the fan pinned when the plugin isn't running to watch temps.
        saved = self.fan_preset
        self.fan_preset = "auto"
        self._apply_fan()
        self.fan_preset = saved
        decky.logger.info("voiddeck unloaded; fan returned to Auto")

    async def _uninstall(self):
        self.fan_preset = "auto"
        self._apply_fan()
        path = lsfg_conf_path()
        text = _read(path)
        if text and BLOCK_START in text:
            with open(path, "w") as f:
                f.write(strip_block(text))
