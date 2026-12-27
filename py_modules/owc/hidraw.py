"""Minimal Linux hidraw access, equivalent to what hidapi's hidraw backend does for libOpenWinControls.

Only the three operations the GPD protocol needs are implemented:
send a feature report, read an input report (via ioctl) and enumerate vendor-page interfaces.
"""
import fcntl
import glob
import os
import time
from typing import List, Optional

GPD_VID = 0x2F24
VENDOR_USAGE_PAGE = 0xFF00

_IOC_WRITE = 1
_IOC_READ = 2


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("H") << 8) | nr


def HIDIOCSFEATURE(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, 0x06, length)


def HIDIOCGINPUT(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, 0x0A, length)


class HidError(Exception):
    pass


def first_usage_page(descriptor: bytes) -> int:
    """Return the first global Usage Page item of a HID report descriptor (0 if none)."""
    i = 0
    n = len(descriptor)
    while i < n:
        prefix = descriptor[i]

        if prefix == 0xFE:  # long item: 0xFE, size, tag, data..
            if i + 1 >= n:
                break
            i += 3 + descriptor[i + 1]
            continue

        size = prefix & 0x03
        size = 4 if size == 3 else size

        if (prefix & 0xFC) == 0x04:  # Global / Usage Page
            return int.from_bytes(descriptor[i + 1:i + 1 + size], "little")

        i += 1 + size

    return 0


def find_device(vid: int, pid: int, sysfs: str = "/sys/class/hidraw", dev: str = "/dev") -> Optional[str]:
    """Find the /dev/hidrawN node of the vendor-page (0xff00) interface of vid:pid."""
    for node in sorted(glob.glob(os.path.join(sysfs, "hidraw*"))):
        try:
            with open(os.path.join(node, "device", "uevent")) as f:
                uevent = f.read()

            hid_id = next((ln.split("=", 1)[1] for ln in uevent.splitlines() if ln.startswith("HID_ID=")), "")
            parts = hid_id.split(":")

            if len(parts) != 3 or int(parts[1], 16) != vid or int(parts[2], 16) != pid:
                continue

            with open(os.path.join(node, "device", "report_descriptor"), "rb") as f:
                desc = f.read()

            if first_usage_page(desc) != VENDOR_USAGE_PAGE:
                continue

            return os.path.join(dev, os.path.basename(node))

        except (OSError, ValueError):
            continue

    return None


def list_gpd_pids(sysfs: str = "/sys/class/hidraw") -> List[int]:
    """PIDs of every GPD hidraw interface currently present (diagnostics)."""
    found = []

    for node in sorted(glob.glob(os.path.join(sysfs, "hidraw*"))):
        try:
            with open(os.path.join(node, "device", "uevent")) as f:
                for ln in f.read().splitlines():
                    if ln.startswith("HID_ID="):
                        parts = ln.split("=", 1)[1].split(":")
                        if len(parts) == 3 and int(parts[1], 16) == GPD_VID:
                            found.append(int(parts[2], 16))
        except (OSError, ValueError):
            continue

    return found


class HidrawDevice:
    def __init__(self, path: str):
        self.path = path
        self._fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __enter__(self) -> "HidrawDevice":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def send_feature_report(self, data: bytes) -> None:
        """data[0] is the report id (hidapi convention, same as libOpenWinControls on Linux)."""
        buf = bytearray(data)

        try:
            res = fcntl.ioctl(self._fd, HIDIOCSFEATURE(len(buf)), buf, True)
        except OSError as e:
            raise HidError(f"HIDIOCSFEATURE failed: {e}") from e

        if res < 0:
            raise HidError("HIDIOCSFEATURE failed")

    def get_input_report(self, report_id: int, length: int) -> bytes:
        """Returns the report including the leading report id byte."""
        buf = bytearray(length)
        buf[0] = report_id

        try:
            res = fcntl.ioctl(self._fd, HIDIOCGINPUT(length), buf, True)
        except OSError as e:
            raise HidError(f"HIDIOCGINPUT failed: {e}") from e

        if res < 0:
            raise HidError("HIDIOCGINPUT failed")

        return bytes(buf)


def sleep(seconds: float) -> None:
    time.sleep(seconds)
