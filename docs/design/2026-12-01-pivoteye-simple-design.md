# PivotEye — Simple Build (one machine, own field)

*Oasis AgriTech · 1 December 2026 · Status: draft for approval*
*(The larger "product for growers" version is shelved in `2026-12-01-pivoteye-product-version-SHELVED.md`.)*

## 1. What and why

One cheap but working machine for one potato field on a center pivot. The pivot's rotation carries cameras over the field. AI on a small computer in the office finds **disease, pests, water stress, hot spots, growth stage and water needs**. No drones (illegal in Egypt), no cloud for the AI, and a simple web dashboard showing the field, its history and its stats. Later the same machine can be used for other crops by changing the AI models.

**Goals:** photograph the whole field every rotation; map water stress and hot spots; flag likely disease and pests with photos; advise how much water to give; show it all on one dashboard.
**Not now:** selling it, multiple farms, automatic spraying, yield prediction.
**Must not:** cost a lot, need an electrician, or bury you in false alarms.

## 2. Approach chosen

**3 smart units + ~35 cheap cameras + an office "brain."**
- Rejected: 3 units only. Cheaper, but leaves rings of the field never photographed. You can still start this way and add the cheap cameras later.
- Rejected: the full product version. Too expensive and complicated for one field.

```
 pivot center ─────────────────────────────────────────── end tower
   [AP]  c c c c c c [S1+AP] c c c c c c [S2+AP] c c c c c c [S3+GPS+AP] c c
         c = cheap camera every ~12 m (color photos for disease/pests)
         S = smart unit (color + near-infrared + thermal + air sensor)
         AP = outdoor Wi-Fi access point
                     │ Wi-Fi
                     ▼
   OFFICE BRAIN: Raspberry Pi 5 + AI chip + SSD → AI, maps, dashboard
   + 1 weather station + 2 soil-moisture probes + 2–3 camera pest traps
```

## 3. Hardware

All units run on **their own small solar panel and battery**, so nothing is wired into the pivot's 380 V. They work in daylight only, because photos need light. Everything goes in white boxes with sun shades, mounted on a short arm **ahead of the sprinklers** so the lenses stay drier and the leaves are photographed before they get wet.

| Item | Qty | What's in it | Approx. each | Total |
|---|---|---|---|---|
| Smart unit | 3 | Raspberry Pi 5 (4 GB), wide color camera, wide no-IR camera + filter (plant vigor), FLIR Lepton 3.5 thermal on breakout board, temperature/humidity sensor, 30 W panel + LiFePO4 battery, box & mount. The end-tower unit also gets a GPS module, which tells where the pivot is. | ~$480 | ~$1,450 |
| Cheap camera | ~35 | Raspberry Pi Zero 2 W, 5 MP wide camera, high-endurance memory card, 6 W panel + small battery, box & mount | ~$65 | ~$2,300 |
| Outdoor Wi-Fi access points | 4 | At the pivot center and on each smart unit (powered from its solar) | ~$70 | ~$280 |
| Office brain | 1 | Raspberry Pi 5 (8 GB) + AI HAT+ (Hailo) + 1 TB SSD + small UPS | ~$300 | ~$300 |
| Weather station | 1 | Consumer station with local data access (temperature, humidity, wind, sun, rain) | ~$180 | ~$180 |
| Soil-moisture probes | 2 | Read by the nearest unit or the office over Wi-Fi/LoRa | ~$60 | ~$120 |
| Pest traps | 2–3 | Pheromone trap (tuber moth) + yellow sticky card (aphids, whitefly, leafminer), each watched by a cheap camera | ~$80 | ~$240 |
| **Total** | | | | **≈ $4,500–5,000** |

*This is a little more than the $3.5–4k I guessed earlier. Pricing the cheap cameras properly (solar, battery and memory card) added about $1,000. Cheaper path: start with 1 smart unit + 12 cheap cameras on the outer part of the pivot (~$1,700), then add the rest.*

**Position of each photo:** the GPS gives the pivot's angle, each camera's distance from the center is measured once at install, and clocks are synced from the office brain. Together these give every photo a spot on the map.

## 4. What the AI does

| Task | How | Needs training? |
|---|---|---|
| **Water stress** | Thermal canopy temperature vs air temperature and humidity → stress index (only from dry leaves) | No |
| **Plant vigor** | Near-infrared vs red → vegetation index map | No |
| **Hot spots** | Field split into ~10 m cells; a cell is flagged when it's clearly worse than the field average or worse than last pass. Thin rings = clogged/broken sprinkler. Growing round patches = possible disease. | No |
| **Water need** | Daily crop water use from the weather station × potato factor for the current growth stage, checked against soil probes and thermal → "give X mm / set pivot to Y%" | No |
| **Late blight risk** | Weather rules (humidity + temperature hours) → warning before infection | No |
| **Growth stage** | Canopy cover + flower detection + days and heat since planting | Little |
| **Disease** | Start: ready-made potato leaf-disease model on the color photos, shown as "suspected — please check." After season 1: retrain on our own labeled field photos (late blight, early blight, virus symptoms, wilting). | Yes, by season 2 |
| **Pests** | Count insects on trap photos; detect leaf mines and damage in field photos | Starter model, improves with labels |

Everything runs on the office brain. The cameras only take and send photos (the smart units also do thermal math). Retraining happens once a season on any PC with an NVIDIA graphics card. All photos are kept, because they're the raw material for better models.

## 5. Dashboard (simple web page on the office brain)

- Circular field map with layers: hot spots, water stress, vigor, disease, pests, growth stage, water need
- History slider (each pivot pass) and season stats (water used vs advised, trap counts)
- Hot-spot list with photos and where to walk
- Arabic and English
- Viewable on farm Wi-Fi; can be linked to oasisagritech.org later

## 6. Build order

1. **Bench:** 1 smart unit + office brain on a table, then outside in the sun (heat test).
2. **On the pivot:** mount that unit at the end tower, plus ~6 cheap cameras. Check photos, wet lenses and Wi-Fi range.
3. **Dashboard:** map, water stress, hot spots, water advice.
4. **Fill in:** the remaining cheap cameras and the other 2 smart units, then traps, weather station and soil probes.
5. **Season 1:** collect and label photos. **Season 2:** trained disease model.

## 7. Calls I made (check these)

1. Solar + battery on every unit (no pivot wiring).
2. Cheap cameras are Pi Zero 2 W with a 5 MP wide camera (~4–5 mm per pixel; enough for blight lesions, not for tiny aphids, which is why there are traps).
3. Wi-Fi with 4 outdoor access points along the pivot.
4. AI runs on one office Raspberry Pi 5 with an AI chip, not on the cameras.
5. Daylight-only operation.
6. Arm mount ahead of the sprinklers.
7. Disease AI starts as "suspected" until it's trained on our own photos.

## 8. Left to the builder

Exact mount height and angle, lens choice, Wi-Fi antenna placement (test on site), battery sizing after a week of real data, choice of starter disease model.
