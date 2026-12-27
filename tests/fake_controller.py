"""Tiny firmware simulators for the GPD V1/V2 protocols, written from the C++ library behaviour.

They only check that our encoder/decoder is self-consistent with the documented framing; they are no
substitute for real hardware.
"""
import struct

from owc.hidraw import HidError
from owc.resetbufs import V1_RESET, V2_RESET


class FakeV1:
    def __init__(self, k_version=(5, 3), x_version=(1, 2)):
        self.flash = bytearray(V1_RESET)
        self.staging = bytearray(128)
        self.mode = 0
        self.resp = bytearray(64)
        self.k = k_version
        self.x = x_version
        self.commits = 0
        self.corrupt_checksum = False

    def send_feature_report(self, data: bytes) -> None:
        assert len(data) == 32 and data[0] == 1 and data[1] == 0xA5 and data[3] == 0x5A
        mode, cmd = data[2] >> 4, data[2] & 0xF
        assert data[4] == (((mode ^ 0xF) << 4) | (cmd ^ 0xF))
        page = data[6]
        self.resp = bytearray(64)
        self.resp[0] = 1

        if cmd == 0:  # init
            self.mode = mode
            self.resp[8] = 0xAA
            self.resp[9], self.resp[10] = self.x
            self.resp[11], self.resp[12] = self.k
        elif cmd == 1 and mode == 1:  # read page
            self.resp[:64] = self.flash[page * 64:(page + 1) * 64]
        elif cmd == 1 and mode == 2:  # write page
            self.staging[page * 16:(page + 1) * 16] = data[8:24]
        elif cmd == 2:  # checksum
            src = self.flash if self.mode == 1 else self.staging
            s = sum(src) & 0xFFFF
            if self.corrupt_checksum:
                s ^= 1
            struct.pack_into("<H", self.resp, 24, s)
        elif cmd == 3:  # commit
            self.flash[:] = self.staging
            self.commits += 1
        else:
            raise AssertionError(f"unexpected cmd {cmd} mode {mode}")

    def get_input_report(self, report_id: int, length: int) -> bytes:
        assert report_id == 1 and length == 64
        return bytes(self.resp)


class FakeV2:
    def __init__(self, k_version=(1, 0x23), x_version=(1, 0x10)):
        self.flash = bytearray(12) + bytearray(V2_RESET)
        self.mem = bytearray(self.flash)
        self.staging = bytearray(1024)
        self.resp = bytearray(64)
        self.queue = []
        self.k = k_version
        self.x = x_version
        self.flashes = 0
        self.mem_writes = 0
        self.dirty = False
        self.reject = set()

    @staticmethod
    def _resp(count=0):
        r = bytearray(64)
        r[0] = 1
        r[2] = count
        return r

    def send_feature_report(self, data: bytes) -> None:
        assert len(data) == 64 and data[0] == 1
        cmd, count = data[1], data[2]
        self.resp = self._resp()

        if cmd in self.reject:
            self.resp[8] = 0xE2
            return

        if cmd in (0x21, 0x2B):  # init1/init2: checksum of the payload must match
            payload = data[8:8 + count]
            assert struct.unpack_from("<H", data, 6)[0] == sum(payload) & 0xFFFF
            self.resp[8] = 0xAA
        elif cmd == 0x41:  # version
            self.resp[10], self.resp[11] = self.x
            self.resp[12], self.resp[13] = self.k
            struct.pack_into("<H", self.resp, 6, sum(self.resp[8:64]) & 0xFFFF)
        elif cmd == 0x44:  # read config: queue of packets, consumed by get_input_report
            self.queue = []
            for i in range(0, 1024, 56):
                n = min(1024 - i, 56)
                r = self._resp(n)
                r[8:8 + n] = self.mem[i:i + n]
                struct.pack_into("<H", r, 6, sum(r[8:64]) & 0xFFFF)
                self.queue.append(r)
        elif cmd == 0x43:  # write page
            page = struct.unpack_from("<H", data, 4)[0]
            payload = data[8:8 + count]
            assert struct.unpack_from("<H", data, 6)[0] == sum(payload) & 0xFFFF
            self.staging[page:page + count] = payload
            self.dirty = True
            if page + count >= 1024:
                self.mem_writes += 1
        elif cmd == 0x27:  # checksum: of the freshly written config if any, else of current memory
            if self.dirty:
                self.mem[:] = self.staging
                self.dirty = False
            struct.pack_into("<H", self.resp, 10, sum(self.mem) & 0xFFFF)
        elif cmd == 0x2A:  # flash unlock == commit
            self.flash[:] = self.mem
            self.flashes += 1
        elif cmd in (0x25, 0x22, 0x29):
            pass
        else:
            raise AssertionError(f"unexpected cmd {cmd:#x}")

    def get_input_report(self, report_id: int, length: int) -> bytes:
        assert report_id == 1 and length == 64
        if self.queue:
            return bytes(self.queue.pop(0))
        return bytes(self.resp)


class FailingTransport:
    def send_feature_report(self, data):
        raise HidError("boom")

    def get_input_report(self, report_id, length):
        raise HidError("boom")
