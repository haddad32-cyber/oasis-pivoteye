# Smart unit — parts, wiring, bench test

Three smart units ride on the pivot (e.g. at 100 m, 250 m and the end tower).
Each has a colour camera, a near-infrared camera, a thermal camera and an air
sensor. **Only the end-tower unit gets a GPS.**

> Prices are rough guides (USD, small quantities). Check local Egyptian
> suppliers and **confirm import rules for the thermal camera and Wi-Fi/radio
> parts (NTRA type approval, customs/security clearance) before ordering.**

## Shopping list (one unit)

| Part | Notes | ≈ USD |
|---|---|---|
| Raspberry Pi 5, 4 GB | 8 GB not needed on the pivot | 60 |
| NVMe base/HAT + 128 GB NVMe SSD | no microSD in the field — they fail in heat | 35 |
| Pi Camera Module 3 **Wide** | colour, CSI port 0 | 35 |
| Pi Camera Module 3 **Wide NoIR** | near-infrared, CSI port 1 | 35 |
| 720 nm IR-pass filter (Ø ~12–25 mm) | glued/held in front of the NoIR lens | 10 |
| 2 × Pi 5 camera cables (22→15 pin, 200–300 mm) | Pi 5 uses the small 22-pin connector | 6 |
| FLIR Lepton 3.5 + breakout board v2 | radiometric, 160×120, <9 Hz (export-friendly) | 230 |
| SHT45 temperature/humidity breakout | I²C, mount in shade with airflow | 15 |
| GPS module with UART (u-blox NEO-6M/M8N class) — **end tower only** | antenna facing the sky | 15 |
| Solar panel **50 W** 12 V | see power budget below | 45 |
| LiFePO4 battery 12 V 20 Ah | heat-tolerant chemistry | 90 |
| PWM/MPPT charge controller 10 A, 12 V, LiFePO4 profile | low-voltage disconnect on | 20 |
| 12 V → 5 V 5 A buck converter (USB-C PD or 5 V screw output) | Pi 5 wants 5 V 5 A | 12 |
| IP65 enclosure (white), sun hood, cable glands, vent membrane | camera windows with hydrophobic coating | 40 |
| Aluminium arm/bracket + U-bolts | holds the box ~1.5–2 m ahead of the drop hoses | 25 |
| Fuses, wire, connectors, heat-shrink | | 15 |
| **Total** | | **≈ 690** (≈ 675 without GPS) |

**Power budget (why 50 W, not the 30 W in the design):** the unit runs day and
night (capture is daylight-only, but it keeps uploading). Pi 5 + cameras
average ~4 W → ~100 Wh/day. A 50 W panel gives ~250–300 Wh on an Egyptian day;
a 20 Ah LiFePO4 (~250 Wh) carries two cloudy/dusty days. Re-size after the
3-day heat test (below) using the real battery readings.

## Wiring

| From | To (Pi 5 header) |
|---|---|
| Lepton breakout VIN / GND | 3.3 V (pin 1) / GND (pin 6) |
| Lepton SPI: CS, MISO, CLK | GPIO8 CE0 (pin 24), GPIO9 MISO (pin 21), GPIO11 SCLK (pin 23) |
| Lepton I²C (CCI): SDA, SCL | GPIO2 (pin 3), GPIO3 (pin 5) |
| SHT45 VIN / GND / SDA / SCL | 3.3 V (pin 17) / GND (pin 9) / GPIO2 / GPIO3 (shares the I²C bus) |
| GPS VCC / GND / TX / RX (end tower) | 5 V (pin 2) / GND (pin 14) / GPIO15 RXD (pin 10) / GPIO14 TXD (pin 8) |
| Colour camera | CAM/DISP **0** |
| NoIR camera + 720 nm filter | CAM/DISP **1** |
| Buck converter 5 V | USB-C (or 5 V pins 2/4 + GND) |

In `sudo raspi-config` → Interface Options: enable **SPI**, **I2C** and the
**serial port hardware** (no login shell on serial). On the Pi 5 the GPIO UART
appears as `/dev/ttyAMA0` (add `dtparam=uart0=on` to `/boot/firmware/config.txt`
if it doesn't).

Mount the colour and NoIR cameras side by side, both looking straight down,
lenses as close together as possible. Mount the Lepton next to them, also
pointing down. Put the SHT45 outside the box in a small shaded, ventilated
shield (not in direct sun, not inside the hot box).

## Bench test (Task 12)

1. Install the software: `scripts/install_node.sh` (see `docs/INSTALL.md`).
2. Device self-test:
   ```sh
   cd /opt/pivoteye && .venv/bin/python -m pivoteye.node.hardware --selftest
   ```
   Expect: a saved `selftest.jpg`, a 120×160 thermal frame with sensible °C
   (room/plant temperatures, not 0 or −273), and an air reading.
3. Point the cameras at potted plants and run the unit with a **simulated
   turning pivot** (the hub must be running, see `docs/build/hub.md`):
   ```sh
   .venv/bin/python -m pivoteye.node.agent --config /etc/pivoteye/farm.yaml \
       --unit smart-3 --bench-angle-step 2
   ```
   Within ~2 minutes the hub dashboard's health strip shows the unit
   reporting, and its ring appears on the water-stress and vigour layers.
4. **Heat test — 3 full days outside in the sun**, unit in its box on the
   battery and panel:
   ```sh
   scripts/heat_log.sh /var/lib/pivoteye/heat.csv &
   ```
   **Pass:** no reboots (uptime keeps growing), CPU temperature always
   < 80 °C, never throttled (`throttled=0x0`), and the charge controller
   shows the battery never below ~30 %. **If it fails:** add shade, a
   reflective cover, a small fan with a dust filter, or move the box out of
   direct sun — then repeat.
