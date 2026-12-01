"""Real device drivers. Hardware libraries are imported lazily (Pi only)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

from pivoteye.geo import bearing_deg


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
    W, H, PKT, SEG_LINES = 160, 120, 164, 60

    def __init__(self, bus: int = 0, device: int = 0):
        import spidev
        self._spi = spidev.SpiDev()
        self._spi.open(bus, device)
        self._spi.max_speed_hz = 10_000_000
        self._spi.mode = 0b11

    def read_c(self) -> np.ndarray:
        # Lepton 3.5 sends 4 segments of 60 lines; each packet is 164 bytes
        # (2 ID bytes, 2 CRC bytes, 160 payload bytes). Line 20 of a segment
        # carries the segment number in the top bits of byte 0.
        frame = np.zeros((self.H, self.W), dtype=np.float32)
        done: set[int] = set()
        seg = 0
        deadline = time.monotonic() + 10
        while len(done) < 4 and time.monotonic() < deadline:
            pkt = bytes(self._spi.readbytes(self.PKT))
            if pkt[0] & 0x0F == 0x0F:  # discard packet
                continue
            line = pkt[1]
            if line >= self.SEG_LINES:
                continue
            if line == 20:
                seg = (pkt[0] >> 4) & 0x7
            if not 1 <= seg <= 4:
                continue
            raw = np.frombuffer(pkt[4:], dtype=">u2")
            frame[(seg - 1) * self.SEG_LINES + line] = raw / 100.0 - 273.15
            if line == self.SEG_LINES - 1:
                done.add(seg)
        if len(done) < 4:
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
    """Cheap units: latest angle from the end-tower unit, via the hub."""

    def __init__(self, hub_url: str):
        self.url = f"{hub_url.rstrip('/')}/api/angle"

    def angle(self) -> float | None:
        import httpx
        try:
            r = httpx.get(self.url, timeout=3.0)
            r.raise_for_status()
            a = r.json().get("angle")
            return None if a is None else float(a)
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
