# PivotEye: working notes for Claude

Pivot-mounted crop scanner for a potato field in Egypt (Oasis Agritech). Solar camera pods ride
a centre-pivot irrigator; an office Raspberry Pi hub builds the field map, hot spots, water
advice, blight risk, suspected disease and trap counts; Arabic/English dashboard; **no cloud**.
Owner: Hicham Haddad. Read `README.md` and `docs/design/2026-12-01-pivoteye-simple-design.md` first.

## The owner's priorities

- **Cheap, simple, one working machine for his own field first.** It is not a product to sell.
  A heavier "product for growers" design was shelved because it was too expensive and complex;
  don't drift back to it.
- Drones are illegal for this in Egypt and satellites too coarse. The pivot is the platform.
- No cloud processing. Everything works offline on the farm. Arabic first, English second.
- He is not a programmer: explain in plain words, lead with what it means for the field.
- Ask before anything public or outward: deploying the website, pushing to GitHub, buying.

## Commands

```sh
.venv\Scripts\python -m pytest -q                 # 220+ tests, no hardware (Windows)
.venv\Scripts\python scripts\fake_season.py --config farm.example.yaml --db demo.db --data demo-data
# then run the hub with PIVOTEYE_CONFIG / PIVOTEYE_DB / PIVOTEYE_DATA set:
.venv\Scripts\uvicorn pivoteye.hub.app:app --port 8000     # dashboard; ?lang=en for English
```

## Design decisions to keep (each was argued and reviewed)

- Coverage: 3 **smart** pods (Pi 5: colour + NoIR + FLIR Lepton + SHT45) at ~100 m, ~250 m
  and the end tower, plus ~35 **cheap** pods (Pi Zero 2 W, colour) every ~12 m, plus trap
  cameras. Only the end-tower smart pod has GPS; everything else gets its angle from the hub
  (`/api/angle`, stale after 5 min) and the hub interpolates angles at ingest from end-tower
  timestamps. Traps (radius 0) use a time rule, never the angle.
- All pods are solar + LiFePO4 and are not wired into the pivot's 380 V. Capture is
  daylight-only, every ~8 m of travel. Pods are mounted on an arm ahead of the drop hoses
  (wet leaves read cool).
- CWSI uses the 25th percentile of the thermal frame and is None when canopy cover is under
  30 % or the reading is wet/dew/non-finite. "Unknown" is never reported as "no stress".
- Hot spots (anti-goal: no false-alarm floods): z = 3 on 1.4826·MAD, floor 0.05; minimum
  2-cell groups; a "ring" (sprinkler fault) needs ≥ 6 cells and ≥ 60 % of a ring; top 10
  per metric; disease detections < 0.5 are ignored for hot spots.
- Passes split only on a full 360° turn or a gap of more than 36 h (night breaks don't split).
- Water: FAO-56 × potato Kc by stage (0.50 / 0.825 / 1.15 / 1.15 / 0.95). Output is
  "give X mm, set pivot to Y %, run H h", with a skip-a-day note when 100 % over-applies.
  No canopy data → stage from days since planting.
- Disease is always "suspected — please check" until `disease.model_is_field_trained: true`,
  which is set only after late-blight precision ≥ 0.8 on held-out farm photos.
- Ecowitt WH51 soil probes arrive through the weather upload as `wh51-N`.

## Status and next steps

The software is done (Tasks 1–11 plus a final review and fixes). The hardware is next:
`docs/build/` (bench → 3-day sun test → end tower → 6 cameras → the rest), then season-1
labelling (`scripts/export_for_labeling.py`, `docs/build/labeling-and-training.md`).
Before ordering: Egyptian import approval for the Lepton and the Wi-Fi gear.
Starter kit ≈ $1,730–2,420; full 450 m pivot ≈ $6,450–9,080.

## Related places

- GitHub: `oasisagritech/oasis-pivoteye` (this repo). Commits use the email
  `227237375+oasisagritech@users.noreply.github.com`; never commit the personal email.
- Website source: `C:\Users\hadda\code\oasisagritech-site` (Cloudflare Worker
  `oasis-agritech-project-catalog`, `npm run deploy`, ask first). The product page is
  `public/products/pivoteye/`. Its `kit/software/` is a **copy** of this repo: re-copy it when
  the code changes. `pivoteye-core.js` is a JS port of `geo.py`, `indices.cwsi`, `hotspots.py`
  and `water.py`, kept identical by `tests/pivoteye-parity.test.mjs`. Change both together.
- Drumline is a separate overlay Worker on the same domain that rewrites `products.json` and
  `home.js`. Keep the string `const visuals = {` intact in the site's `home.js`.
- GitHub link list: `oasisagritech/oasisagritech-website` (README only).
- Owner's notes and the shelved product design: `G:\My Drive\oasisagritech.org\Documents\Oasis-Agritech\PivotEye\`.

## Conventions

LF line endings (`.gitattributes`). TDD: a failing test first. Keep the suite green and
warning-free (one known third-party Starlette/httpx deprecation warning is accepted).
