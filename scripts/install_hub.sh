#!/bin/sh
# Install the PivotEye hub (Raspberry Pi OS Lite 64-bit on a Pi 5).
# Usage: sudo scripts/install_hub.sh     (run from the source tree; copied to /opt/pivoteye)
# Edit /etc/pivoteye/farm.yaml and the `allow` lines in /etc/chrony/chrony.conf afterwards.
set -eu
src=$(cd "$(dirname "$0")/.." && pwd)

apt-get install -y python3-venv chrony
mkdir -p /opt/pivoteye/models /etc/pivoteye /var/lib/pivoteye
[ "$src" = /opt/pivoteye ] || cp -r "$src"/. /opt/pivoteye/
cd /opt/pivoteye
python3 -m venv .venv
.venv/bin/pip install -e ".[ai]"

[ -f /etc/pivoteye/farm.yaml ] || { cp farm.example.yaml /etc/pivoteye/farm.yaml; \
  echo "EDIT /etc/pivoteye/farm.yaml before starting"; }
cp deploy/chrony-hub.conf /etc/chrony/chrony.conf && systemctl restart chrony
cp deploy/pivoteye-hub.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pivoteye-hub
echo "dashboard: http://$(hostname).local:8000/   logs: journalctl -u pivoteye-hub -f"
