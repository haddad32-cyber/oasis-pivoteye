#!/bin/sh
# Install PivotEye on a camera unit (Raspberry Pi OS Lite 64-bit).
# Usage: sudo scripts/install_node.sh <unit_id>      e.g. smart-3, cheap-07, trap-1
# Run from the source tree; it is copied to /opt/pivoteye. Follow docs/INSTALL.md first
# for raspi-config (camera, SPI, I2C, serial) and /etc/pivoteye/farm.yaml.
set -eu
unit="${1:?usage: install_node.sh <unit_id>}"
src=$(cd "$(dirname "$0")/.." && pwd)

apt-get install -y python3-venv python3-picamera2 chrony
mkdir -p /opt/pivoteye /etc/pivoteye /var/lib/pivoteye
[ "$src" = /opt/pivoteye ] || cp -r "$src"/. /opt/pivoteye/
cd /opt/pivoteye
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e ".[node-hw]"

[ -f /etc/pivoteye/farm.yaml ] || { cp farm.example.yaml /etc/pivoteye/farm.yaml; \
  echo "EDIT /etc/pivoteye/farm.yaml before starting"; }
cp deploy/chrony-node.conf /etc/chrony/chrony.conf && systemctl restart chrony
cp deploy/pivoteye-node@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "pivoteye-node@$unit"
echo "installed; logs: journalctl -u pivoteye-node@$unit -f"
