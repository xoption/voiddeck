"""The button mapping's root helper: a process of its own, only on supported GPD devices.

/dev/hidraw* needs root. This helper is separate from the fan helper so that a slow or stuck
controller can never hold up the fan's safety switch. It speaks the same line protocol and
accepts four operations; it finds the controller by itself and never takes a path or raw bytes:

    {"op": "load"}                                      read the configuration
    {"op": "apply", "config": <config>, "flash": bool}  write checked changes (see changes.py)
    {"op": "reset"}                                     write the known working configuration
    {"op": "log"}                                       recent traffic, for troubleshooting

It only talks to the controller when asked, and exits when the plugin does.
"""
import collections
import json
import socket

from . import hidraw
from .changes import BadConfig, apply_changes
from .controller import Controller
from .devices import Product, is_firmware_supported, make_controller

MAX_REQUEST = 64 * 1024


class ControllerError(Exception):
    pass


def _version(v) -> str:
    return f"{v[0]:x}.{v[1]:x}"


def _open_hidraw(pid: int):
    path = hidraw.find_device(hidraw.GPD_VID, pid)
    if path is None:
        seen = ", ".join(f"{p:04x}" for p in hidraw.list_gpd_pids())
        raise ControllerError(f"controller interface 2f24:{pid:04x} not found (GPD interfaces: {seen or 'none'})")
    try:
        return hidraw.HidrawDevice(path)
    except OSError as e:
        raise ControllerError(f"cannot open {path}: {e}") from e


class ControllerHelper:
    def __init__(self, product: Product, open_transport=_open_hidraw):
        self.product = product
        self._open_transport = open_transport
        self._log = collections.deque(maxlen=300)

    def _connect(self, transport) -> Controller:
        ctrl = make_controller(self.product, transport, log=self._log.append)
        if not ctrl.read_version():
            raise ControllerError("failed to read the controller's firmware version")
        if not is_firmware_supported(self.product, ctrl.k_version):
            raise ControllerError(f"controller firmware K{_version(ctrl.k_version)} is too old, please update it")
        if not ctrl.read_config():
            raise ControllerError("failed to read the controller's configuration")
        return ctrl

    def _with_controller(self, action) -> dict:
        transport = self._open_transport(0x135 if self.product.proto == 1 else 0x137)
        try:
            ctrl = self._connect(transport)
            action(ctrl)
            return {
                "device": {
                    "board": self.product.board,
                    "name": self.product.name,
                    "type": self.product.proto,
                    "features": list(self.product.features),
                    "kVersion": _version(ctrl.k_version),
                    "xVersion": _version(ctrl.x_version),
                },
                "config": ctrl.get_config(),
            }
        finally:
            transport.close()

    @staticmethod
    def _apply(ctrl: Controller, cfg, flash: bool) -> None:
        apply_changes(ctrl, cfg)
        if not (ctrl.write_config() if flash else ctrl.write_config_mem()):
            raise ControllerError("writing to the controller failed")

    @staticmethod
    def _reset(ctrl: Controller) -> None:
        if not ctrl.reset_config():
            raise ControllerError("restoring the controller failed")

    def handle(self, request: dict) -> dict:
        op = request.get("op")
        if op == "load":
            return self._with_controller(lambda ctrl: None)
        if op == "apply":
            flash = request.get("flash")
            if type(flash) is not bool:
                raise ControllerError("flash must be true or false")
            return self._with_controller(lambda ctrl: self._apply(ctrl, request.get("config"), flash))
        if op == "reset":
            return self._with_controller(self._reset)
        if op == "log":
            return {"log": list(self._log)}
        raise ControllerError("unknown operation")

    def reply_to(self, line: bytes) -> dict:
        request_id = None
        try:
            request = json.loads(line)
            request_id = request.get("id")
            return {"id": request_id, "ok": True, **self.handle(request)}
        except (ControllerError, BadConfig) as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001 - a bad request must not stop the helper
            error = f"{type(e).__name__}: {e}"
        self._log.append(f"error: {error}")
        return {"id": request_id, "ok": False, "error": error}

    def run(self, sock: socket.socket) -> None:
        buf = b""
        try:
            while True:
                data = sock.recv(65536)
                if not data:
                    return
                buf += data
                if b"\n" not in buf and len(buf) > MAX_REQUEST:
                    return
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    sock.sendall(json.dumps(self.reply_to(line)).encode() + b"\n")
        except OSError:
            pass  # the plugin is gone
