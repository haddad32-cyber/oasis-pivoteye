# Installing on the pivot (Task 13)

Do this in stages. Don't mount everything on day one: each stage proves one
thing before you buy or climb for the next.

## 0. Survey (½ day)

1. **Pivot centre:** stand at the pivot point with a phone GPS app, average the
   position for 2 minutes, and put it in `farm.yaml` (`center_lat`,
   `center_lon`).
2. **Tower distances:** measure each tower's distance from the centre with a
   tape or measuring wheel along the span → `tower_radii_m`.
3. **Mount points:** mark where each unit goes and measure its distance from
   the centre → each unit's `radius_m`. Cheap cameras every ~12 m; smart
   units at about 100 m, 250 m and the end tower.
4. **Pivot numbers:** from the pivot panel or manual, `mm_at_100pct` (depth
   one full pass applies at 100 % speed) and `rotation_hours_at_100pct`.
5. Copy the same `farm.yaml` to the hub and every unit.

## 1. End-tower smart unit + Wi-Fi (1 day)

1. Mount the end-tower smart unit on an arm **~1.5–2 m ahead of the drop
   hoses** on one side of the span, cameras looking straight down, box
   ~5–6 m above the crop. The side you choose is the "forward" side: forward
   passes see the canopy dry, before it's watered.
2. Mount one outdoor access point at the pivot centre and one on the
   end-tower unit (powered from its battery through the 12 V output).
3. **Checks:**
   - the dashboard's health strip shows `smart-3` reporting;
   - `http://hub.local:8000/api/angle` changes while the pivot moves;
   - photos (open a hot-spot thumbnail, or the newest photo in the data
     folder) are sharp and dry on forward passes.

## 2. Six cheap cameras (1 day)

1. Mount six cheap cameras on the outer spans (same arm style).
2. **Checks:**
   - their rings appear on the dashboard map after a pass;
   - the health strip shows them all, and **"photos waiting"** stays low
     (uploads keep up over Wi-Fi). If uploads lag, add or move an access
     point.

## 3. Everything else (2–3 days)

1. Mount the remaining cheap cameras, the other two smart units, and their
   access points.
2. Set up the weather station, the two soil probes and the 2–3 traps (see
   `hub.md` and `cheap-camera.md`).
3. **One full rotation check:**
   - every ring of the map has data;
   - the water card shows a number and a pivot %;
   - the blight badge shows a level;
   - the trap card shows counts.

## Safety

- Never work on the pivot while it can move: switch off **and lock out** at
  the panel.
- The boxes are solar powered: nothing connects to the pivot's 380 V wiring.
- Ground the metal brackets to the pivot structure, and keep cable runs short
  (pivots attract lightning).
