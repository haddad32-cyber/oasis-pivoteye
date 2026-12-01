# Cheap camera unit — parts and build

About 35 of these ride along the pivot, one every ~12 m, so every ring of the
field is photographed each rotation. They take colour photos only; the hub
looks for disease and pest damage in them. The same build, mounted on a post
over a sticky card, is a **trap camera**.

## Shopping list (one unit)

| Part | Notes | ≈ USD |
|---|---|---|
| Raspberry Pi Zero 2 W | | 15 |
| 5 MP wide-angle camera (OV5647, ~120–160°) + Zero camera cable | ~4–5 mm per pixel from 5–6 m; enough for blight lesions | 12 |
| 32 GB **high-endurance** microSD | dashcam-grade; ordinary cards die in heat | 10 |
| Solar panel **10 W** 12 V | | 15 |
| LiFePO4 battery 12 V 6–7 Ah | | 25 |
| Small PWM charge controller with LiFePO4 profile | | 8 |
| 12 V → 5 V 2–3 A buck converter (micro-USB out) | | 4 |
| IP65 box (white), sun hood, clear window, cable glands, bracket, U-bolts | | 20 |
| **Total** | | **≈ 110** |

**Power budget (why it costs more than the $65 in the design):** a Zero 2 W
with camera averages ~1 W, day and night → ~24 Wh/day. A 10 W panel gives
~50–60 Wh on an Egyptian day, and a 6–7 Ah LiFePO4 (~80 Wh) covers dusty
days. The design's tiny 6 W panel + small cells was too tight. If cost
matters, build the **outer half first** (more field area per camera) and add
the rest later — the software doesn't care how many there are.

## Build

1. Flash Raspberry Pi OS Lite (64-bit) with Wi-Fi set to the farm network and
   hostname = the unit id (e.g. `cheap-07`).
2. Connect the camera to the Zero's camera port.
3. `sudo raspi-config` → enable the camera.
4. `sudo scripts/install_node.sh cheap-07` (from a copy of the source tree).
5. Self-test: `cd /opt/pivoteye && .venv/bin/python -m pivoteye.node.hardware --selftest`
   → `selftest.jpg` should show a sharp, wide view.
6. Bench check with the hub running:
   `.venv/bin/python -m pivoteye.node.agent --config /etc/pivoteye/farm.yaml --unit cheap-07 --bench-angle-step 2`
   — the unit appears in the dashboard's health strip within ~2 minutes.

## Trap camera

Same parts; mount the box on a post ~30 cm above a **yellow sticky card**
(aphids, whitefly, leafminer) or under a **pheromone trap** lid (potato tuber
moth), camera pointing at the card, card shaded from glare. Its `kind` in
`farm.yaml` is `trap`; it takes one photo every `trap_interval_h` hours in
daylight and the hub counts the insects. **Change the card weekly** (the
dashboard detects the count dropping and starts a new tally). Check the first
week's counts against a manual count — the insect-size limits in the counter
were set on synthetic images and may need adjusting on real cards.
