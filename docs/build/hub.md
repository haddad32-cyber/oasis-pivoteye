# Office hub ("brain") — parts and setup

The hub runs the AI, the database and the dashboard. It stays in the farm
office, on mains power with a small UPS.

## Shopping list

| Part | Notes | ≈ USD |
|---|---|---|
| Raspberry Pi 5, 8 GB | | 80 |
| Official 27 W USB-C power supply | | 12 |
| NVMe HAT + **1 TB** NVMe SSD | photos: plan ~15–20 GB per full rotation; the dashboard warns below 10 % free | 85 |
| Active cooler (official) | | 5 |
| Small UPS (UPS HAT with 18650 cells, or a mini 12 V DC UPS) | clean shutdown on power cuts | 40 |
| Outdoor Wi-Fi access points × 4 (one at the pivot centre, one per smart unit) | 2.4 GHz, PoE or 12 V; **check NTRA approval** | 4 × 70 |
| Ecowitt weather station + gateway (e.g. GW1100/GW2000 + WS90 or WS69) | uploads to the hub with "Customized" upload | 180 |
| Ecowitt WH51 soil-moisture probes × 2 | report through the same gateway — no extra wiring | 2 × 25 |
| **Total** | | **≈ 730** |

The **AI HAT+ (Hailo)** in the design is **not needed yet**: the current
software runs the disease model on the Pi's CPU (ONNX). Add it later only if
processing can't keep up (the health strip shows a growing backlog).

## Setup

1. Install: `scripts/install_hub.sh` (see `docs/INSTALL.md`). Give the hub the
   name `hub` so units find it as `hub.local`.
2. Open `http://hub.local:8000/` on a phone on the farm Wi-Fi.
3. **Weather station:** in the Ecowitt app → *Customized* upload: protocol
   **Ecowitt**, server `hub.local` (or the hub's IP), path `/api/weather`,
   port `8000`, interval 60 s. The WH51 soil probes arrive automatically as
   `wh51-1`, `wh51-2`, …
4. **Soil probe placement:** two probes in representative spots (one in the
   inner half, one in the outer half of the circle), sensor at ~15–20 cm
   depth in the potato ridge (root zone). WH51 readings are a relative %;
   compare them with a hand feel/oven-dry check once early in the season.
5. **Try it before the hardware arrives:** `scripts/fake_season.py` fills a
   demo database (see `docs/INSTALL.md`).
