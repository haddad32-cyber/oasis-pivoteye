"""Real device drivers. Hardware libraries are imported lazily (Pi only)."""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, UTC
from pathlib import Path

import numpy as np

from pivoteye.geo import bearing_deg


LEPTON_PKT = 164
LEPTON_W, LEPTON_H, LEPTON_SEG_LINES = 160, 120, 60


def assemble_lepton_frame(packets) -> np.ndarray | None:
    """Build a 120x160 degC frame from Lepton 3.5 VoSPI packets, or None.

    Packet (80 pixels = half a row): 2 ID bytes (byte0 low nibble 0xF = discard; line number in byte1;
    on line 20 of a segment byte0 bits 4-6 hold the segment number 1-4, 0 =
    invalid), 2 CRC bytes, 160 payload bytes (80 x u16). A segment's 60 lines are buffered
    until line 59 and only written if line 20 gave a valid number and no line
    was missing; incomplete or invalid segments are dropped.
    """
    frame = np.zeros((LEPTON_H, LEPTON_W), dtype=np.float32)
    done: set[int] = set()
    buf: dict[int, bytes] = {}
    seg = 0
    for pkt in packets:
        if len(pkt) < LEPTON_PKT or pkt[0] & 0x0F == 0x0F:
            continue
        line = pkt[1]
        if line >= LEPTON_SEG_LINES:
            continue
        if line == 0:
            buf, seg = {}, 0
        buf[line] = pkt[4:]
        if line == 20:
            seg = (pkt[0] >> 4) & 0x7
        if line == LEPTON_SEG_LINES - 1:
            if 1 <= seg <= 4 and len(buf) == LEPTON_SEG_LINES:
                for ln, payload in buf.items():
                    raw = np.frombuffer(payload, dtype=">u2")
                    row = (seg - 1) * (LEPTON_SEG_LINES // 2) + ln // 2
                    col = (ln % 2) * 80  # each packet carries half a row
                    frame[row, col:col + 80] = raw / 100.0 - 273.15
                done.add(seg)
                if len(done) == 4:
                    return frame
            buf, seg = {}, 0
    return None


class PiCamera:
    def __init__(self, index: int = 0):
        from picamera2 import Picamera2
        self._cam = Picamera2(index)
        self._cam.configure(self._cam.create_still_configuration())
        self._cam.start()

    def capture(self, path: Path) -> None:
        self._cam.capture_file(str(path))


class Lepton:
    """FLIR Lepton 3.5 (160x120 radiometric) over SPI; centi-Kelvin -> C."""
    def __init__(self, bus: int = 0, device: int = 0):
        import spidev
        self._spi = spidev.SpiDev()
        self._spi.open(bus, device)
        self._spi.max_speed_hz = 10_000_000
        self._spi.mode = 0b11

    def _packets(self, timeout_s: float = 10.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            yield bytes(self._spi.readbytes(LEPTON_PKT))

    def read_c(self) -> np.ndarray:
        frame = assemble_lepton_frame(self._packets())
        if frame is None:
            raise TimeoutError("Lepton frame incomplete")
        return frame


class SHT45:
    ADDR = 0x44

    def __init__(self, bus: int = 1):
        self._bus = bus

    def read(self) -> tuple[float, float]:
        from smbus2 import SMBus, i2c_msg
        with SMBus(self._bus) as b:
            b.i2c_rdwr(i2c_msg.write(self.ADDR, [0xFD]))  # high-precision measurement
            time.sleep(0.02)
            rd = i2c_msg.read(self.ADDR, 6)
            b.i2c_rdwr(rd)
        d = list(rd)
        t = d[0] << 8 | d[1]
        h = d[3] << 8 | d[4]
        return -45 + 175 * t / 65535, min(100.0, max(0.0, -6 + 125 * h / 65535))


class GpsAngle:
    """Bearing from the pivot centre to this unit, from a serial NMEA GPS."""

    def __init__(self, center_lat: float, center_lon: float, port: str = "/dev/ttyAMA0"):
        import serial
        self._ser = serial.Serial(port, 9600, timeout=1)
        self.center = (center_lat, center_lon)

    @staticmethod
    def _deg(v: str, hemi: str) -> float:
        dot = v.index(".") - 2
        d = float(v[:dot]) + float(v[dot:]) / 60.0
        return -d if hemi in ("S", "W") else d

    def angle(self) -> float | None:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            line = self._ser.readline().decode("ascii", "ignore").strip()
            if line[3:6] != "RMC":
                continue
            f = line.split(",")
            if len(f) < 7 or f[2] != "A":
                return None  # no fix
            try:
                lat, lon = self._deg(f[3], f[4]), self._deg(f[5], f[6])
            except (ValueError, IndexError):
                return None
            return bearing_deg(self.center[0], self.center[1], lat, lon)
        return None


class HubAngle:
    """Units without GPS: latest angle from the end-tower unit, via the hub.

    An angle older than max_age_s is ignored (None), so the caller's time-based
    fallback applies instead of shooting on a stale position.
    """

    def __init__(self, hub_url: str, max_age_s: float = 300.0):
        self.url = f"{hub_url.rstrip('/')}/api/angle"
        self.max_age = timedelta(seconds=max_age_s)

    def angle(self) -> float | None:
        import httpx
        try:
            r = httpx.get(self.url, timeout=3.0)
            r.raise_for_status()
            body = r.json()
            a, ts = body.get("angle"), body.get("ts")
            if a is None or not ts:
                return None
            when = datetime.fromisoformat(str(ts))
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            if datetime.now(UTC) - when > self.max_age:
                return None
            return float(a)
        except Exception:
            return None


def _selftest() -> None:
    def cam():
        PiCamera(0).capture(Path("selftest.jpg"))
        return "saved selftest.jpg"

    def lep():
        f = Lepton().read_c()
        return f"{f.min():.1f}..{f.max():.1f} C"

    for name, fn in (("camera", cam), ("lepton", lep), ("sht45", lambda: SHT45().read())):
        try:
            print(name, fn())
        except Exception as e:
            print(name, "FAILED", repr(e))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
