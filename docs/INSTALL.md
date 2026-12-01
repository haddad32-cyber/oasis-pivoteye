# Installing PivotEye

PivotEye runs on one office hub (Raspberry Pi 5) and on every camera unit
(Pi 5 "smart" units, Pi Zero "cheap" units, trap cameras). Everything is
offline; nodes reach the hub as `hub.local` on the farm LAN.

Parts lists, wiring and the staged build are in `docs/build/`:
`hub.md` and `smart-unit.md` (bench stage), `cheap-camera.md` and `install.md`
(on the pivot), `labeling-and-training.md` (season 1). Quick installs:
`sudo scripts/install_hub.sh` and `sudo scripts/install_node.sh <unit_id>`.

## 1. Every machine: code and virtualenv

```sh
sudo mkdir -p /opt/pivoteye /etc/pivoteye /var/lib/pivoteye
sudo chown "$USER" /opt/pivoteye /var/lib/pivoteye
git clone <repo> /opt/pivoteye        # or copy the source tree there
cd /opt/pivoteye
python3 -m venv .venv
```

Camera units (needs the camera, SPI and I2C enabled in `raspi-config`):

```sh
# picamera2 comes from Raspberry Pi OS; let the venv see it
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e ".[node-hw]"
```

Hub:

```sh
.venv/bin/pip install -e ".[ai]"      # onnxruntime for the disease detector
```

## 2. Farm configuration

Copy `farm.example.yaml` to `/etc/pivoteye/farm.yaml` on **every** machine and
edit it: pivot centre, length, tower radii, `mm_at_100pct` (mm applied by one
full pass at 100 % speed, must be > 0), `rotation_hours_at_100pct`,
`trap_interval_h`, planting date and the list of units. Each unit's
`unit_id` must match the systemd instance name used below. The smart unit with
the largest radius is the end tower: it is the only unit that needs a GPS.

## 3. Time sync (chrony)

Photo angles for units without GPS are interpolated on the hub from the end
tower's timestamps, so all clocks must agree.

```sh
sudo apt install chrony
# hub:
sudo cp deploy/chrony-hub.conf /etc/chrony/chrony.conf
# every camera unit:
sudo cp deploy/chrony-node.conf /etc/chrony/chrony.conf
sudo systemctl restart chrony
chronyc tracking                      # check "Leap status: Normal"
```

The hub serves the LAN with `local stratum 8` even without internet; edit the
`allow` lines to match the farm subnet. A GPS refclock on the hub is optional
(commented in the file).

## 4. Disease model (hub only)

Put the ONNX model and its labels at:

```
/opt/pivoteye/models/disease.onnx
/opt/pivoteye/models/labels.txt
```

(`PIVOTEYE_MODEL` in `deploy/pivoteye-hub.service` points there.) Without a
model the hub still runs and simply finds no disease. See `models/README.md`.

## 5. Services

Hub:

```sh
sudo cp deploy/pivoteye-hub.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pivoteye-hub
journalctl -u pivoteye-hub -f
```

The hub refuses to start (clear error in the journal) if
`/etc/pivoteye/farm.yaml` is missing. The dashboard is at
`http://hub.local:8000/` (Arabic; `?lang=en` for English). `/api/health` shows
free disk, the photo backlog and the last photo from each unit.

Each camera unit, with its own `unit_id`:

```sh
sudo cp deploy/pivoteye-node@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pivoteye-node@smart-3     # e.g. the end tower
journalctl -u pivoteye-node@smart-3 -f
```

On a new Pi, `python -m pivoteye.node.hardware --selftest` checks the camera,
thermal camera and air sensor.

## 6. Weather station and soil probes

Point the Ecowitt station's custom upload at `http://hub.local:8000/api/weather`
(Ecowitt protocol). Ecowitt WH51 soil probes paired with the same gateway are
stored automatically as `wh51-1`, `wh51-2`, … Other soil probes can POST JSON
to `/api/soil`.
