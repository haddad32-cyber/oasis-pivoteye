# PivotEye Simple Build — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one cheap, working pivot-mounted system that photographs a potato field each rotation and shows water stress, hot spots, water advice, blight risk, growth stage, suspected disease and pest counts on a local dashboard.

**Architecture:** Camera units on the pivot (3 smart Pi 5 units, ~35 Pi Zero 2 W cameras) capture photos when the pivot has moved far enough, tag them with pivot angle and radius, and push them over Wi-Fi to a store-and-forward outbox. An office Raspberry Pi 5 ("hub") receives everything, stores it in SQLite + files, computes per-cell scores on a polar grid, runs the water, blight, growth, disease and trap logic, and serves a Leaflet dashboard. No cloud.

**Tech Stack:** Python 3.11, pytest, numpy, OpenCV (headless), FastAPI + Uvicorn + Jinja2, SQLite, httpx, PyYAML, astral (sunrise/sunset), Leaflet.js; on devices: Raspberry Pi OS Lite (64-bit), `picamera2`, FLIR Lepton via `pylepton`-style SPI read, systemd.

**Spec:** `G:\My Drive\oasisagritech.org\Documents\Oasis-Agritech\PivotEye\2026-12-01-pivoteye-simple-design.md`

**Code location:** a git repo at `C:\Users\hadda\code\pivoteye` (outside Google Drive — Drive sync corrupts git folders). All paths below are relative to that repo.

## Global Constraints

- No cloud for any processing; the hub works with no internet.
- All pivot units are solar + battery; nothing wired to pivot 380 V.
- Daylight-only capture.
- Polar grid cell size: ~10 m (`cell_m: 10` in config).
- Disease output is labelled "suspected — please check" until a model trained on own field photos is installed (`disease.model_is_field_trained: false`).
- Dashboard: Arabic and English.
- Hot-spot rule: a cell is flagged when clearly worse than the field average or worse than itself on the last pass; a thin full ring = sprinkler fault.
- Water advice output: "give X mm" and "set pivot to Y%".

## Review Focus

1. **Pivot reverses or stops** — a stopped pivot must not fill the disk with identical photos; reversing must still trigger captures. (Task 2 test `test_no_capture_when_stationary`, `test_capture_when_reversing`.)
2. **Angle wraps 359° → 1°** — must count as 2° of travel, not 358°. (Task 1 `test_angle_delta_wraps`.)
3. **Wi-Fi down for hours / days** — outbox keeps everything; when the disk is nearly full it deletes oldest *already-uploaded* files first, never un-uploaded ones. (Task 3 `test_prune_never_deletes_pending`.)
4. **Wet canopy or bad thermal reading** (sprinkler spray, dew) — such readings must be marked invalid, not reported as "no stress". (Task 4 `test_wet_canopy_is_invalid`.)
5. **No GPS fix** — photos are still saved and uploaded with `angle=None`; the hub stores them but leaves them off the map instead of crashing. (Task 6 `test_ingest_without_angle`.)

---

### Task 1: Repo, farm config and pivot geometry

**Files:**
- Create: `pyproject.toml`, `farm.example.yaml`, `pivoteye/__init__.py`, `pivoteye/config.py`, `pivoteye/geo.py`
- Test: `tests/test_geo.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `load_config(path: str) -> FarmConfig` — dataclass with `center_lat: float, center_lon: float, pivot_length_m: float, cell_m: float, units: list[UnitConfig], hub_url: str, mm_at_100pct: float, planting_date: date`
  - `UnitConfig(unit_id: str, kind: Literal["smart","cheap","trap"], radius_m: float)`
  - `angle_delta(a_deg: float, b_deg: float) -> float` — signed shortest difference in (-180, 180]
  - `bearing_deg(center_lat, center_lon, lat, lon) -> float` — 0–360, north = 0
  - `polar_to_latlon(center_lat, center_lon, angle_deg, radius_m) -> tuple[float, float]`
  - `cell_of(angle_deg: float, radius_m: float, cell_m: float) -> tuple[int, int]` — (ring, sector); sector count for a ring = `max(1, round(2π·ring_mid_radius / cell_m))`

- [ ] **Step 1:** `git init`, create `pyproject.toml` with the stack above (dev extra: pytest).
- [ ] **Step 2: Write failing tests**
```python
def test_angle_delta_wraps():
    assert angle_delta(359, 1) == 2
    assert angle_delta(1, 359) == -2
def test_bearing_east():
    assert abs(bearing_deg(30.0, 31.0, 30.0, 31.01) - 90) < 0.5
def test_polar_roundtrip():
    lat, lon = polar_to_latlon(30.0, 31.0, 45, 300)
    assert abs(bearing_deg(30.0, 31.0, lat, lon) - 45) < 0.5
def test_cell_of_inner_and_outer():
    assert cell_of(0, 5, 10) == (0, 0)
    ring, sector = cell_of(180, 405, 10)
    assert ring == 40 and 0 <= sector < round(2*3.14159*405/10)
def test_config_loads_units():
    cfg = load_config("farm.example.yaml")
    assert {u.kind for u in cfg.units} == {"smart", "cheap", "trap"}
```
- [ ] **Step 3:** Run `pytest tests/test_geo.py tests/test_config.py -v` → FAIL.
- [ ] **Step 4:** Implement (spherical-earth formulas are fine at field scale). `farm.example.yaml` lists 3 smart units (radius 100, 250, 400 m), cheap units every 12 m from 12 m to pivot length, 2 traps (radius 0).
- [ ] **Step 5:** Run tests → PASS. Commit `feat: config and pivot geometry`.

### Task 2: When to take a photo

**Files:** Create `pivoteye/node/trigger.py`; Test `tests/test_trigger.py`

**Interfaces:**
- Consumes: `angle_delta` (Task 1)
- Produces:
  - `should_capture(last_angle: float | None, angle: float | None, radius_m: float, step_m: float = 8.0) -> bool` — True when arc travelled `|angle_delta| · π/180 · radius_m ≥ step_m`, or `last_angle is None`. If `angle is None` (no GPS), fall back to a time rule handled by the caller.
  - `is_daylight(ts: datetime, lat: float, lon: float, margin_min: int = 30) -> bool` — between sunrise+margin and sunset−margin (astral).

- [ ] **Step 1: Failing tests**
```python
def test_no_capture_when_stationary():
    assert not should_capture(100.0, 100.0, 400)
def test_capture_after_8m_outer():
    assert should_capture(100.0, 101.2, 400)      # ~8.4 m
def test_inner_unit_needs_more_angle():
    assert not should_capture(100.0, 101.2, 50)   # ~1 m
def test_capture_when_reversing():
    assert should_capture(101.2, 100.0, 400)
def test_daylight_cairo_noon_and_midnight():
    assert is_daylight(datetime(2026,6,1,10,0,tzinfo=UTC), 30.0, 31.0)
    assert not is_daylight(datetime(2026,6,1,22,0,tzinfo=UTC), 30.0, 31.0)
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5:** Commit `feat: capture trigger`.

### Task 3: Store-and-forward outbox

**Files:** Create `pivoteye/node/outbox.py`; Test `tests/test_outbox.py`

**Interfaces:**
- Produces: `class Outbox(root: Path, max_bytes: int)` with
  - `add(file: Path, meta: dict) -> str` — moves file into `root/pending/`, writes `<id>.json` beside it, returns id
  - `flush(send: Callable[[Path, dict], bool]) -> int` — sends pending items oldest-first, moves each successful one to `root/sent/`, stops at first failure, returns count sent
  - `prune() -> int` — while total size > `max_bytes`, delete oldest files in `sent/` only; returns files deleted

- [ ] **Step 1: Failing tests** (use `tmp_path`)
```python
def test_flush_moves_to_sent(tmp_path): ...   # add 2, send returns True → flush()==2, pending empty
def test_flush_stops_on_failure(tmp_path): ... # send fails on 2nd → flush()==1, 1 left pending
def test_prune_never_deletes_pending(tmp_path):
    # 3 pending files of 1 KB, max_bytes=1 KB → prune()==0 and all 3 still pending
def test_prune_deletes_oldest_sent_first(tmp_path): ...
```
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: outbox`.

### Task 4: Plant vigor and water-stress math

**Files:** Create `pivoteye/node/indices.py`; Test `tests/test_indices.py`

**Interfaces:**
- Produces:
  - `ndvi(nir: np.ndarray, red: np.ndarray) -> np.ndarray` — (nir−red)/(nir+red), 0 where denominator is 0
  - `plant_mask(ndvi_img: np.ndarray, threshold: float = 0.3) -> np.ndarray[bool]`
  - `vpd_kpa(air_c: float, rh_pct: float) -> float` — Tetens: es = 0.6108·exp(17.27·T/(T+237.3)); VPD = es·(1−RH/100)
  - `cwsi(canopy_c: float, air_c: float, rh_pct: float, a: float = 2.0, b: float = -1.9, upper: float = 5.0) -> float | None` — lower limit `LL = a + b·VPD`, CWSI = ((Tc−Ta) − LL)/(upper − LL), clipped 0–1. Returns **None** (invalid) when `canopy_c < air_c − 8` (wet/sprayed) or `rh_pct > 90` (dew). Defaults are generic starting values, to be calibrated against soil probes in season 1.

- [ ] **Step 1: Failing tests**
```python
def test_vpd_30c_40pct():
    assert abs(vpd_kpa(30, 40) - 2.546) < 0.01
def test_ndvi_values():
    assert np.allclose(ndvi(np.array([200., 0.]), np.array([50., 0.])), [0.6, 0.0])
def test_cwsi_unstressed_is_low():
    assert cwsi(canopy_c=27.0, air_c=30.0, rh_pct=40) < 0.2
def test_cwsi_stressed_is_high():
    assert cwsi(canopy_c=34.5, air_c=30.0, rh_pct=40) > 0.8
def test_wet_canopy_is_invalid():
    assert cwsi(canopy_c=20.0, air_c=30.0, rh_pct=40) is None
```
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: ndvi and cwsi`.

### Task 5: Node agent (runs on every pivot unit)

**Files:** Create `pivoteye/node/agent.py`, `pivoteye/node/hardware.py`, `deploy/pivoteye-node.service`; Test `tests/test_agent.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `Protocol Camera: capture(path: Path) -> None`; `Protocol Thermal: read_c() -> np.ndarray` (120×160 °C); `Protocol AirSensor: read() -> tuple[float, float]` (°C, RH%); `Protocol AngleSource: angle() -> float | None`
  - Real implementations in `hardware.py` (`PiCamera(index)`, `Lepton()`, `SHT45()`, `GpsAngle(center)`, `HubAngle(hub_url)` — cheap units ask the hub for the latest angle from the end-tower unit via `GET /api/angle`).
  - `run_once(unit: UnitConfig, state: dict, devices: dict, outbox: Outbox, now: datetime) -> bool` — one loop iteration: skip if not daylight; read angle; if `should_capture` (or, with no angle, ≥5 min since last), capture color (+ NIR, thermal, air for smart units), compute plant-masked mean NDVI and mean canopy temperature → CWSI, then `outbox.add` with meta `{unit_id, kind, ts, angle, radius_m, ndvi_mean, canopy_cover_pct, canopy_c, air_c, rh, cwsi}` (`canopy_cover_pct` = share of plant-mask pixels; feeds growth stage in Task 9; flowers come from a `flower` label in the Task 10 detector); returns True if captured.
  - CLI: `python -m pivoteye.node.agent --config farm.yaml --unit S3` loops `run_once` every 10 s and `outbox.flush` / `prune` every 60 s (sends via `POST {hub_url}/api/upload`).

- [ ] **Step 1: Failing tests** with fake devices (fake camera writes a small JPEG; fake thermal returns a constant array):
  - `test_smart_unit_captures_with_cwsi` — meta contains `cwsi` and `ndvi_mean`
  - `test_cheap_unit_captures_color_only` — meta has no `cwsi`
  - `test_night_no_capture`
  - `test_no_gps_uses_time_rule` — angle None, two calls 6 min apart → 2 captures
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Add systemd unit (restart always). Commit `feat: node agent`.

### Task 6: Hub — receive, store, and group by pivot pass

**Files:** Create `pivoteye/hub/db.py`, `pivoteye/hub/app.py`, `pivoteye/hub/passes.py`; Test `tests/test_hub_ingest.py`, `tests/test_passes.py`

**Interfaces:**
- Produces:
  - SQLite tables: `photos(id TEXT PK, unit_id, kind, ts, angle REAL NULL, radius_m, pass_id INT, path, meta_json)`, `weather(ts, temp_c, rh, wind_ms, solar_wm2, rain_mm)`, `cells(pass_id, ring, sector, metric, value)`, `soil(ts, probe_id, vwc_pct)`
  - `assign_pass(prev: PassState | None, angle: float | None, ts: datetime) -> PassState` — `PassState(pass_id: int, start_angle: float, travelled_deg: float, last_angle: float, last_ts: datetime)`; new pass when `|travelled_deg| ≥ 360` or gap > 6 h. Only end-tower unit (largest-radius smart unit) photos drive passes; other photos take the pass current at their timestamp.
  - FastAPI `app`: `POST /api/upload` (multipart file + `meta` JSON) → 201; `GET /api/angle` → `{"angle": float|null, "ts": str}`; `POST /api/weather` (Ecowitt "customized upload" form fields, converted to metric); `POST /api/soil`.

- [ ] **Step 1: Failing tests** (FastAPI `TestClient`, tmp DB):
  - `test_upload_stores_photo_and_meta`
  - `test_ingest_without_angle` — angle null → 201, row stored, `pass_id` assigned from timestamp
  - `test_angle_endpoint_returns_latest_end_tower_angle`
  - `test_new_pass_after_full_turn` / `test_new_pass_after_long_gap` / `test_reverse_direction_same_pass`
  - `test_weather_ecowitt_fields_converted` — `tempf=86` → `temp_c≈30`
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: hub ingest and passes`.

### Task 7: Field grid, hot spots and sprinkler rings

**Files:** Create `pivoteye/hub/grid.py`, `pivoteye/hub/hotspots.py`; Test `tests/test_hotspots.py`

**Interfaces:**
- Consumes: `cell_of` (Task 1), `cells` table (Task 6).
- Produces:
  - `aggregate_pass(db, pass_id: int, cell_m: float) -> None` — writes mean `cwsi`, `ndvi`, `disease_score`, `pest_score` per cell into `cells`
  - `Hotspot(cells: list[tuple[int,int]], metric: str, severity: float, kind: Literal["patch","ring"], trend: Literal["new","growing","stable","shrinking"])`
  - `find_hotspots(current: dict[tuple[int,int], float], previous: dict[...] | None, higher_is_worse: bool, z: float = 2.0, jump: float = 0.15) -> list[Hotspot]` — flag a cell if its value is worse than the field median by `z`·MAD, or worse than the same cell last pass by `jump`; group flagged cells that touch (same ring ±1, sector ±1, wrapping sectors); a group covering ≥60% of the sectors of one or two adjacent rings becomes `kind="ring"` (sprinkler fault); trend from overlap with the previous pass's hot spots.

- [ ] **Step 1: Failing tests**
  - `test_single_bad_patch_found` — uniform 0.2 field with a 3×3 block at 0.8 → one patch hot spot
  - `test_uniform_field_no_hotspots`
  - `test_dry_ring_is_sprinkler_fault` — whole ring 25 at 0.8 → one hot spot with `kind=="ring"`
  - `test_worse_than_last_pass_flagged` — cell jumps 0.2 → 0.4 while still near median
  - `test_patch_across_sector_wrap_is_one_group`
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: hot spots`.

### Task 8: Water need and pivot setting

**Files:** Create `pivoteye/hub/water.py`; Test `tests/test_water.py`

**Interfaces:**
- Produces:
  - `et0_fao56(tmax_c, tmin_c, rh_max, rh_min, u2_ms, rs_mj, elev_m, lat_deg, doy) -> float` (mm/day, FAO-56 daily Penman-Monteith)
  - `kc_potato(stage: Stage) -> float` — FAO-56: initial 0.50, development linear 0.50→1.15, mid 1.15, late 1.15→0.75 (use stage midpoints; `Stage` from Task 9)
  - `irrigation_advice(et0: float, kc: float, soil_vwc_pct: float | None, field_capacity_pct: float = 22.0, refill_pct: float = 16.0, efficiency: float = 0.85) -> WaterAdvice` — `WaterAdvice(mm: float, pivot_percent: int | None, reason: str)`; mm = et0·kc/efficiency; if soil is at/above field capacity → mm 0 with reason "soil wet"; if below refill point → add 20%
  - `pivot_percent(mm: float, mm_at_100pct: float) -> int | None` — `round(100·mm_at_100pct/mm)`, clipped to 5–100; None if mm == 0

- [ ] **Step 1: Failing tests**
```python
def test_et0_fao56_example18():   # FAO-56 Example 18, Uccle 6 July
    assert abs(et0_fao56(21.5, 12.3, 84, 63, 2.078, 22.07, 100, 50.8, 187) - 3.9) < 0.15
def test_advice_wet_soil_is_zero(): ...
def test_pivot_percent_more_water_slower():
    assert pivot_percent(10.0, 4.0) == 40
def test_pivot_percent_clipped():
    assert pivot_percent(1.0, 4.0) == 100
```
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: water advice`.

### Task 9: Growth stage and late blight risk

**Files:** Create `pivoteye/hub/growth.py`, `pivoteye/hub/blight.py`; Test `tests/test_growth.py`, `tests/test_blight.py`

**Interfaces:**
- Produces:
  - `Stage` enum: `PRE_EMERGENCE, EMERGENCE, CANOPY_DEVELOPMENT, TUBER_BULKING, FLOWERING, SENESCENCE`
  - `growth_stage(days_since_planting: int, canopy_cover_pct: float, canopy_trend: float, flowers_seen: bool) -> Stage` — rules: cover <2% → PRE_EMERGENCE; <25% → EMERGENCE; rising and <80% → CANOPY_DEVELOPMENT; flowers seen → FLOWERING; ≥80% and not falling → TUBER_BULKING; falling by >5 points/week after day 70 → SENESCENCE
  - `DayWeather(date, min_temp_c: float, hours_rh90: float)`; `hutton_periods(days: list[DayWeather]) -> list[date]` — dates ending two consecutive days each with min temp ≥10 °C and ≥6 h at RH ≥90%
  - `blight_risk(days) -> Literal["low","medium","high"]` — high if a Hutton period ended in the last 2 days; medium if the last day alone meets the criteria; else low

- [ ] **Step 1: Failing tests** — one test per growth rule; `test_hutton_two_days_triggers`, `test_hutton_one_cold_day_breaks_it`, `test_blight_risk_levels`.
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: growth stage and blight risk`.

### Task 10: Suspected disease and pest trap counts

**Files:** Create `pivoteye/hub/disease.py`, `pivoteye/hub/traps.py`, `pivoteye/hub/worker.py`, `models/README.md`; Test `tests/test_disease.py`, `tests/test_traps.py`

**Interfaces:**
- Produces:
  - `tiles(width: int, height: int, size: int = 640, overlap: int = 64) -> list[tuple[int,int,int,int]]` — covers the whole image, last tiles flush to the edges
  - `Detection(label: str, score: float, box: tuple[int,int,int,int], suspected: bool)`
  - `Protocol Detector: detect(img: np.ndarray) -> list[Detection]`; `OnnxDetector(model_path, labels)` runs a YOLO-format ONNX model per tile on CPU (Hailo export is a later optimisation); `suspected = not cfg.disease.model_is_field_trained`
  - `count_insects(img: np.ndarray, min_area_px: int = 12, max_area_px: int = 400) -> int` — yellow-card mask (HSV), dark blobs inside it, count blobs within area limits
  - `worker.process_new(db, detector) -> int` — runs detector on unprocessed color photos, writes `disease_score` (max score) into the photo meta, saves crops of detections; runs `count_insects` on trap photos; then calls `aggregate_pass` for touched passes
- `models/README.md`: which starter model to use (a potato leaf-disease YOLO/classifier exported to ONNX from a public dataset), and how season-1 labeling + retraining replaces it (CVAT locally → train on an NVIDIA PC → export ONNX → copy to hub → set `model_is_field_trained: true`).

- [ ] **Step 1: Failing tests**
  - `test_tiles_cover_image` — every pixel of 4608×2592 is inside some tile; no tile exceeds the image
  - `test_detections_marked_suspected_by_default` (fake detector)
  - `test_count_insects_synthetic` — yellow image with 7 black dots of 6 px radius → 7; one huge blob ignored
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** Commit `feat: disease tiles and trap counting`.

### Task 11: Dashboard

**Files:** Create `pivoteye/hub/dashboard.py`, `pivoteye/hub/templates/index.html`, `pivoteye/hub/static/app.js`, `pivoteye/hub/i18n.py`, `deploy/pivoteye-hub.service`; Test `tests/test_dashboard.py`

**Interfaces:**
- Consumes: Tasks 6–10.
- Produces:
  - `GET /` — page with Leaflet map (satellite background tiles when online, plain circle offline), layer buttons (hot spots, water stress, vigor, disease, pests, growth stage, water need), pass history slider, side panel: ranked hot spots with photo thumbnails and "tower N, about X m" directions, water card ("give X mm / set pivot to Y%"), blight risk badge, trap trend chart
  - `GET /api/layers/{metric}?pass_id=` — GeoJSON polygons for grid cells with `value`
  - `GET /api/hotspots?pass_id=`, `GET /api/water/today`, `GET /api/blight`, `GET /api/passes`, `GET /api/traps`
  - `?lang=ar|en` — `i18n.t(key, lang)`; Arabic sets `dir="rtl"`
  - Disease items show "مشتبه به — يرجى الفحص / suspected — please check" while `suspected` is true

- [ ] **Step 1: Failing tests**
  - `test_layer_geojson_has_cells`
  - `test_hotspots_include_directions` — text contains the tower number
  - `test_arabic_page_is_rtl`
  - `test_suspected_label_shown`
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Manual check: run `uvicorn pivoteye.hub.app:app` with `scripts/fake_season.py` (generates one simulated field with a blight patch and a dry ring) and confirm both appear on the map. Commit `feat: dashboard`.

### Task 12: Bench build — 1 smart unit + office brain (hardware)

**Files:** Create `docs/build/smart-unit.md`, `docs/build/hub.md`, `scripts/install_node.sh`, `scripts/install_hub.sh`

- [ ] **Step 1:** Write the shopping list into `docs/build/` from spec §3 (smart unit, hub, 1 outdoor AP). **Before ordering: confirm import rules for the thermal camera and Wi-Fi gear in Egypt.**
- [ ] **Step 2:** Hub: flash Raspberry Pi OS Lite 64-bit to the SSD, install AI HAT+, run `install_hub.sh` (clones repo, venv, systemd). Verify: `curl http://hub.local:8000/api/passes` → `[]`.
- [ ] **Step 3:** Smart unit: assemble Pi 5 + 2 cameras + Lepton + SHT45 + solar kit in the box. Verify each device: `rpicam-still -o c.jpg --camera 0` and `--camera 1` give images; `python -m pivoteye.node.hardware --selftest` prints a 120×160 thermal frame with plausible °C and an air reading.
- [ ] **Step 4:** Run the node agent on the bench pointed at plants with `--fake-angle` stepping 1°/10 s. Verify photos and CWSI values appear on the dashboard within 2 minutes.
- [ ] **Step 5: Heat test:** 3 full days outside in the sun. Pass = no reboots, CPU temperature < 80 °C (log `vcgencmd measure_temp` every minute), battery never below 30%. If it fails: add shade or a fan, or improve venting, and repeat.

### Task 13: On the pivot — first unit, cheap cameras, fill-in (hardware)

**Files:** Create `docs/build/cheap-camera.md`, `docs/build/install.md`

- [ ] **Step 1:** Survey: mark the pivot center with a phone GPS (average 2 minutes) → `farm.yaml`; measure the radius of each planned mount point.
- [ ] **Step 2:** Mount the smart unit at the end tower on an arm ahead of the sprinklers, plus 1 AP at the pivot center and 1 on the unit. Verify: `/api/angle` updates as the pivot moves; photos are sharp and dry on forward passes.
- [ ] **Step 3:** Build and mount 6 cheap cameras (Pi Zero 2 W + 5 MP wide camera + 6 W solar). Verify on the dashboard: their rings show up and Wi-Fi uploads keep up (outbox pending stays < 50).
- [ ] **Step 4:** Mount the remaining cheap cameras and the other 2 smart units with their APs; install weather station (Ecowitt custom upload → `http://hub.local:8000/api/weather`), 2 soil probes, 2–3 traps with cheap cameras.
- [ ] **Step 5:** One full rotation check: every ring has photos; no ring is missing on the "coverage" view; water card shows a number; blight badge shows a level.

### Task 14: Season 1 data → field-trained disease model

**Files:** Create `docs/build/labeling-and-training.md`, `scripts/export_for_labeling.py`

- [ ] **Step 1:** `export_for_labeling.py --since <date> --top 500` exports the photos with the highest and most uncertain disease scores plus a random sample, in CVAT format.
- [ ] **Step 2:** Weekly field walk: check flagged spots, photograph the real disease, and label in CVAT (late blight, early blight, virus symptoms, wilting, healthy).
- [ ] **Step 3:** End of season: train a small YOLO model on an NVIDIA PC, export to ONNX, copy to the hub `models/`, set `model_is_field_trained: true`. Verify on held-out labeled photos: report precision/recall per disease in `docs/build/labeling-and-training.md`; only switch the flag if late blight precision ≥ 0.8.
