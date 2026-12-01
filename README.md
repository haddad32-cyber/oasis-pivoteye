# PivotEye · pivot-mounted crop scanner

**Oasis Agritech** · live page and field lab: <https://oasisagritech.org/products/pivoteye/>

PivotEye turns a centre-pivot irrigator into a field scanner. Small solar camera pods ride
along the pivot and photograph the whole potato field every rotation, in colour,
near-infrared and thermal. A Raspberry Pi in the farm office turns the photos into a map.
An Arabic/English dashboard on the farmer's phone shows:

- **water stress** from canopy temperature (Crop Water Stress Index) and **plant vigour**
  (near-infrared/red);
- **hot spots**: patches clearly worse than the rest of the field or than last pass, with
  walking directions to the nearest tower;
- **clogged sprinklers**: a thin dry ring all the way round;
- **suspected disease and pest damage** in the photos (marked "suspected — please check"
  until a model is trained on the farm's own photos), and **pest trap counts**;
- **today's water**: "give X mm, set the pivot to Y %, about H hours", from FAO-56 weather ×
  potato crop coefficient × growth stage, checked against soil probes;
- **late blight risk** from the weather (Hutton criteria).

Everything runs on the farm. There is no cloud and no internet is needed. Drones are not
allowed for this in Egypt and satellites are too coarse. The pivot already passes over every
square metre on a schedule.

## Layout

```
pivoteye/node/     camera pods: capture trigger, photo queue (survives power cuts),
                   NDVI and CWSI, hardware drivers (Pi cameras, FLIR Lepton, SHT45, GPS)
pivoteye/hub/      office hub (FastAPI + SQLite): ingest, pivot passes, angle
                   interpolation, grid, hot spots, water, growth stage, blight risk,
                   disease/trap worker, dashboard (Arabic/English, offline SVG map)
deploy/            systemd units and chrony (time sync from the hub) configs
scripts/           install scripts, fake season demo, heat-test logger, labelling export
docs/INSTALL.md    installing the hub and the pods
docs/build/        parts lists, wiring, bench test, on-pivot install, season-1 labelling
docs/design/       the design and its decisions
tests/             220 tests, no hardware needed
```

## Try it without hardware

```sh
python -m venv .venv && .venv/bin/pip install -e ".[dev]"     # Windows: .venv\Scripts\...
.venv/bin/python -m pytest -q                                  # 220 tests

# dashboard with a simulated field (blight patch + clogged sprinkler)
.venv/bin/python scripts/fake_season.py --config farm.example.yaml --db demo.db --data demo-data
PIVOTEYE_CONFIG=farm.example.yaml PIVOTEYE_DB=demo.db PIVOTEYE_DATA=demo-data \
  .venv/bin/uvicorn pivoteye.hub.app:app --port 8000
# open http://127.0.0.1:8000/  (?lang=en for English)
```

## Build it

Start with `docs/build/hub.md` and `docs/build/smart-unit.md` (bench stage), then
`docs/build/cheap-camera.md` and `docs/build/install.md` (on the pivot). The build kit with
the parts list and a printable enclosure (`pod.scad`) is on the
[product page](https://oasisagritech.org/products/pivoteye/#build).

**Before ordering:** confirm Egyptian import rules for the thermal camera and the Wi-Fi gear
(NTRA type approval, customs clearance).

## Status

Prototype. The software is complete and tested against simulated fields. The hardware
bench build, the on-pivot install and season-1 data collection are next. The CWSI baseline,
crop coefficients and disease model are calibrated in the first season.

## What it cannot tell you

- It sees the canopy from above. Tuber diseases, nematodes and root problems show only when
  the leaves change.
- Water stress is measured on the three smart-pod rings and inferred between them.
- Disease detection is weak until it is trained on the farm's own photos.
- Water advice is a guide. Without a flow meter it doesn't know what the pivot applied.

## License

MIT, see [LICENSE](LICENSE).
