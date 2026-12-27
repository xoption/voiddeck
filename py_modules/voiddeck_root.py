"""voiddeck's root helper for the fan and the charge limit.

Decky starts the whole plugin as root. split_off() forks this helper, and on supported GPD
devices a second one for the button mapping (owc/helper.py), then permanently drops the
plugin itself to the normal user. Only the helpers keep root. Each talks to the plugin over
a private socket pair, one JSON object per line. This helper accepts
four operations and never takes a path, a command or a raw value from the plugin:

    {"op": "info"}                      what was found on this device
    {"op": "fan", "preset": <preset>}   one of FAN_PRESETS
    {"op": "charge", "limit": <limit>}  one of CHARGE_LIMITS
    {"op": "charge_read"}               the limit currently set

It hands the fan back to Auto by itself when the plugin exits, crashes or goes quiet.

Everything the helper needs is imported at the top: it can outlive Decky, whose bundled
Python files are deleted when Decky exits.
"""
import glob
import json
import os
import pwd
import select
import signal
import socket
import subprocess
import time

from owc.devices import find_product
from owc.helper import ControllerHelper

# Preset id -> fraction of max fan speed. "auto" hands control back to the firmware/OS.
FAN_PRESETS = {
    "silent": 0.10,  # lowest speed; raise this if your fan stalls
    "25": 0.25,
    "50": 0.50,
    "75": 0.75,
    "100": 1.00,
    "auto": None,
}

# The plugin re-sends a manual preset every 2 s. If it stops, the fan goes back to Auto.
MANUAL_TIMEOUT_S = 10.0
RETRY_S = 1.0
EXIT_RETRIES = 30

# ---------------------------------------------------------------------------
# Fan drivers
#
#  * "pwm":       standard hwmon PWM interface (pwm1 0-255 + pwm1_enable 1=manual 2=auto).
#                 Only known handheld drivers: another chip's pwm1 could be anything, such as
#                 a pump on a desktop motherboard.
#  * "steamdeck": Steam Deck's fan1_target RPM interface + Valve's jupiter-fan-control service.
# ---------------------------------------------------------------------------

STEAMDECK_NAMES = ("steamdeck_hwmon", "jupiter")
PWM_NAMES = ("gpdfan", "oxp_ec", "oxpec", "oxp_sensors", "ayaneo_ec", "ayaneo-ec", "asus_custom_fan_curve")
VALVE_FAN_SERVICE = "jupiter-fan-control.service"
STEAMDECK_MAX_RPM = 7000

HWMON_ROOT = "/sys/class/hwmon"
POWER_SUPPLY_ROOT = "/sys/class/power_supply"
DMI_ROOT = "/sys/class/dmi/id"

# Not Decky's environment: it points LD_LIBRARY_PATH at Decky's bundled libraries.
COMMAND_ENV = {"PATH": "/usr/bin:/usr/sbin:/bin:/sbin", "LC_ALL": "C"}


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return None


def read_int(path):
    v = read_text(path)
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def _write(path, value):
    with open(path, "w") as f:
        f.write(str(value))


def _run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=10, env=COMMAND_ENV)


def hwmon_dirs():
    return sorted(glob.glob(os.path.join(HWMON_ROOT, "hwmon*")), key=lambda d: int(d.rsplit("hwmon", 1)[1] or 0))


def find_fan():
    """Return (kind, hwmon_dir, driver_name) for a controllable fan, or (None, None, None)."""
    dirs = [(d, read_text(os.path.join(d, "name")) or "") for d in hwmon_dirs()]
    for d, name in dirs:
        if name in STEAMDECK_NAMES and os.path.exists(os.path.join(d, "fan1_target")):
            return "steamdeck", d, name
    for d, name in dirs:
        if name in PWM_NAMES and all(os.path.exists(os.path.join(d, a)) for a in ("pwm1", "pwm1_enable")):
            return "pwm", d, name
    return None, None, None


class Fan:
    def __init__(self):
        self.kind, self.hwmon, self.driver = find_fan()
        self.manual = False
        self.last_pwm = None
        self.takeovers = 0
        self.overwrites = 0

    def _path(self, attr):
        return os.path.join(self.hwmon, attr)

    def apply(self, preset):
        """Apply a preset. Returns a message worth logging, or None. Raises when it didn't work."""
        if preset not in FAN_PRESETS:
            raise ValueError("unknown fan preset")
        if self.hwmon and read_text(self._path("name")) != self.driver:
            # The driver was reloaded and got another hwmon number.
            self.kind, self.hwmon, self.driver = find_fan()
        if not self.hwmon:
            raise OSError("no supported fan")
        if preset == "auto":
            (self._auto_pwm if self.kind == "pwm" else self._auto_steamdeck)()
            self.manual = False
            self.last_pwm = None
            return None
        was_manual, self.manual = self.manual, True  # set first: a half-applied preset must also be undone
        if self.kind == "pwm":
            return self._manual_pwm(preset, was_manual)
        return self._manual_steamdeck(preset)

    def _auto_pwm(self):
        enable = self._path("pwm1_enable")
        if read_int(enable) != 2:
            _write(enable, 2)
            seen = read_int(enable)
            if seen != 2:
                raise OSError(f"fan mode is {seen} after switching to Auto")

    def _manual_pwm(self, preset, was_manual):
        note = None
        enable, pwm = self._path("pwm1_enable"), self._path("pwm1")
        # Only switch mode when needed: gpd-fan resets the speed to 100% on every switch to manual.
        if read_int(enable) != 1:
            if was_manual:
                self.takeovers += 1
                if self.takeovers in (1, 10, 100):
                    note = f"fan mode was changed by something else ({self.takeovers} times)"
            _write(enable, 1)
        elif was_manual and self.last_pwm is not None:
            seen = read_int(pwm)
            if seen is not None and seen != self.last_pwm:
                self.overwrites += 1
                if self.overwrites in (1, 10, 100):
                    note = (f"fan speed overwritten by something else: found {seen}/255, "
                            f"expected {self.last_pwm}/255 ({self.overwrites} times)")
        target = max(1, round(255 * FAN_PRESETS[preset]))
        _write(pwm, target)
        self.last_pwm = target
        return note

    @staticmethod
    def _service_active():
        return _run("systemctl", "is-active", VALVE_FAN_SERVICE).stdout.strip() == "active"

    def _auto_steamdeck(self):
        if os.path.exists(self._path("recalculate")):
            _write(self._path("recalculate"), 0)
        if not self._service_active():
            r = _run("systemctl", "start", VALVE_FAN_SERVICE)
            if r.returncode != 0:
                raise OSError(f"couldn't start {VALVE_FAN_SERVICE}: {r.stderr.strip()}")

    def _manual_steamdeck(self, preset):
        if self._service_active():
            _run("systemctl", "stop", VALVE_FAN_SERVICE)
        if os.path.exists(self._path("recalculate")):
            _write(self._path("recalculate"), 1)
        _write(self._path("fan1_target"), int(STEAMDECK_MAX_RPM * FAN_PRESETS[preset]))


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
#             Guards: exact DMI model match, the byte must hold one of the BIOS values
#             before every write, and ec_sys only accepts writes while we make one.
#
# The values match the Win 5 BIOS options.
# ---------------------------------------------------------------------------

CHARGE_LIMITS = (60, 70, 80, 90, 100)
CHARGE_END_ATTR = "charge_control_end_threshold"

EC_IO = "/sys/kernel/debug/ec/ec0/io"
EC_WRITE_SUPPORT = "/sys/module/ec_sys/parameters/write_support"
GPD_EC_CHARGE_LIMIT = 0x1D
# (sys_vendor, product_name) of models whose EC byte 0x1D was verified to be the charge limit.
GPD_EC_MODELS = {
    ("GPD", "G1618-05"),  # GPD Win 5
}


def _is_system_battery(b):
    """The device's own battery, not a peripheral's (e.g. hidpp_battery_* from a Logitech receiver)."""
    return read_text(os.path.join(b, "type")) == "Battery" and read_text(os.path.join(b, "scope")) != "Device"


def system_batteries():
    return [b for b in sorted(glob.glob(os.path.join(POWER_SUPPLY_ROOT, "*"))) if _is_system_battery(b)]


def dmi_model():
    return (read_text(os.path.join(DMI_ROOT, "sys_vendor")) or "", read_text(os.path.join(DMI_ROOT, "product_name")) or "")


def controller_product():
    """The GPD device whose buttons can be remapped (see owc/devices.py), or None."""
    vendor, product = dmi_model()
    return find_product(vendor, read_text(os.path.join(DMI_ROOT, "board_name")) or "", product)


def is_gpd():
    """The charge limit stays off elsewhere. On a Steam Deck, for example, Steam already has
    its own battery charge limit, and the two would fight."""
    return dmi_model()[0] == "GPD"


class SysfsChargeLimit:
    def __init__(self, battery):
        self.path = os.path.join(battery, CHARGE_END_ATTR)
        self.name = f"{os.path.basename(battery)} {CHARGE_END_ATTR}"

    def read(self):
        return read_int(self.path)

    def write(self, value):
        _write(self.path, value)


class GpdEcChargeLimit:
    name = f"GPD EC 0x{GPD_EC_CHARGE_LIMIT:02X}"

    @staticmethod
    def _allow_writes(on):
        # The kernel checks this on every write, so the module doesn't need reloading.
        _write(EC_WRITE_SUPPORT, "Y" if on else "N")
        if read_text(EC_WRITE_SUPPORT) != ("Y" if on else "N"):
            raise OSError(f"couldn't turn ec_sys writes {'on' if on else 'off'}")

    def load(self):
        """Load ec_sys, with writes off (voiddeck before 0.6 left them on)."""
        if not os.path.exists(EC_IO):
            r = _run("modprobe", "ec_sys")
            if r.returncode != 0 or not os.path.exists(EC_IO):
                raise OSError(f"couldn't load ec_sys: {r.stderr.strip() or 'no ' + EC_IO}")
        if read_text(EC_WRITE_SUPPORT) != "N":
            self._allow_writes(False)

    def read(self):
        try:
            with open(EC_IO, "rb", buffering=0) as f:
                f.seek(GPD_EC_CHARGE_LIMIT)
                b = f.read(1)
            return b[0] if b else None
        except OSError:
            return None

    def write(self, value):
        self.load()
        current = self.read()
        if current not in CHARGE_LIMITS:
            # Unknown firmware layout: never write.
            raise OSError(f"EC byte is {current}, not a BIOS charge limit value")
        self._allow_writes(True)
        try:
            with open(EC_IO, "r+b", buffering=0) as f:
                f.seek(GPD_EC_CHARGE_LIMIT)
                f.write(bytes([value]))
        finally:
            self._allow_writes(False)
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
        ec.load()
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    current = ec.read()
    if current not in CHARGE_LIMITS:
        return None, f"EC byte 0x{GPD_EC_CHARGE_LIMIT:02X} is {current}, not a BIOS charge limit value"
    return ec, None


# ---------------------------------------------------------------------------
# Helper process
# ---------------------------------------------------------------------------

class Helper:
    def __init__(self):
        self.fan = Fan()
        self.charger, self.charger_why_not = find_charge_limiter()

    def handle(self, request):
        op = request.get("op")
        if op == "info":
            return {"kind": self.fan.kind, "hwmon": self.fan.hwmon, "driver": self.fan.driver,
                    "charger": self.charger.name if self.charger else None, "charger_why_not": self.charger_why_not}
        if op == "fan":
            preset = request.get("preset")
            if not isinstance(preset, str):
                raise ValueError("unknown fan preset")
            note = self.fan.apply(preset)
            return {"note": note, "hwmon": self.fan.hwmon}
        if op == "charge_read":
            return {"limit": self.charger.read() if self.charger else None}
        if op == "charge":
            limit = request.get("limit")
            if type(limit) is not int or limit not in CHARGE_LIMITS:
                raise ValueError("charge limit not allowed")
            if not self.charger:
                raise OSError(self.charger_why_not)
            self.charger.write(limit)
            return {"limit": self.charger.read()}
        raise ValueError("unknown operation")

    def reply_to(self, line):
        request_id = None
        try:
            request = json.loads(line)
            request_id = request.get("id")
            return {"id": request_id, "ok": True, **self.handle(request)}
        except Exception as e:  # noqa: BLE001 - a bad request must not stop the helper
            return {"id": request_id, "ok": False, "error": f"{type(e).__name__}: {e}"}

    def release_fan(self):
        """Back to Auto if a preset is active. Returns whether the fan is released."""
        if not self.fan.manual:
            return True
        try:
            self.fan.apply("auto")
            return True
        except Exception:  # noqa: BLE001
            return False

    def serve(self, sock):
        buf = b""
        # Monotonic time stands still during sleep, so resuming doesn't count as silence.
        deadline = time.monotonic() + MANUAL_TIMEOUT_S
        while True:
            wait = max(0.0, deadline - time.monotonic()) if self.fan.manual else None
            if not select.select([sock], [], [], wait)[0]:
                deadline = time.monotonic() + (MANUAL_TIMEOUT_S if self.release_fan() else RETRY_S)
                continue
            data = sock.recv(4096)
            if not data:
                return
            buf += data
            if b"\n" not in buf and len(buf) > 4096:
                return
            *lines, buf = buf.split(b"\n")
            for line in lines:
                start = time.monotonic()
                reply = self.reply_to(line)
                if reply["ok"] and "note" in reply:  # a fan request: the plugin is alive
                    deadline = time.monotonic() + MANUAL_TIMEOUT_S
                else:
                    deadline += time.monotonic() - start  # our own slow work isn't its silence
                sock.sendall(json.dumps(reply).encode() + b"\n")

    def run(self, sock):
        try:
            self.serve(sock)
        except OSError:
            pass  # the plugin is gone
        finally:
            for _ in range(EXIT_RETRIES):
                if self.release_fan():
                    break
                time.sleep(RETRY_S)


def _helper_main(sock, helper_class, *args):
    # Only the plugin going away stops a helper, so it can always release the fan.
    signal.set_wakeup_fd(-1)
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, signal.SIG_IGN)
    # Drop every inherited file, such as Decky's web server socket, which would block its restart.
    fd = os.dup2(sock.fileno(), 3) if sock.fileno() != 3 else 3
    os.closerange(4, os.sysconf("SC_OPEN_MAX"))
    null = os.open(os.devnull, os.O_RDWR)
    for n in (0, 1, 2):
        os.dup2(null, n)
    os.close(null)
    os.set_inheritable(fd, False)  # not for modprobe or systemctl
    os.chdir("/")
    os.environ.clear()
    helper_class(*args).run(socket.socket(fileno=fd))


def _fork_helper(helper_class, *args):
    """Start a helper in its own process. Returns the plugin's end of the socket."""
    ours, theirs = socket.socketpair()
    pid = os.fork()
    if pid == 0:
        try:
            ours.close()
            _helper_main(theirs, helper_class, *args)
        finally:
            os._exit(0)
    theirs.close()
    return ours


def split_off(user):
    """Fork the helpers, then drop this process to `user` for good.

    Returns the plugin's sockets to the fan helper and to the controller helper, which is None
    when this device's buttons can't be remapped.
    """
    fan = _fork_helper(Helper)
    product = controller_product()
    controller = _fork_helper(ControllerHelper, product) if product else None
    if os.geteuid() == 0:
        u = pwd.getpwnam(user)
        os.initgroups(u.pw_name, u.pw_gid)
        os.setresgid(u.pw_gid, u.pw_gid, u.pw_gid)
        os.setresuid(u.pw_uid, u.pw_uid, u.pw_uid)
        os.environ.update(HOME=u.pw_dir, USER=u.pw_name)
    return fan, controller
