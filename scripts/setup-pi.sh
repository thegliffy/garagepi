#!/usr/bin/env bash
# Run on the Raspberry Pi after flashing Raspberry Pi OS Lite (64-bit Bookworm).
set -euo pipefail

sudo apt update
sudo apt install -y python3-venv python3-pip bluetooth bluez bluez-tools rfkill git

sudo usermod -aG bluetooth,dialout "$USER" || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -e .

if [[ ! -f config.yaml ]]; then
  cp config.example.yaml config.yaml
  echo "Created config.yaml — edit OBD MAC, Ohmmu MAC, and alert settings."
fi

mkdir -p data
echo "Done. Log out/in for group membership, then:"
echo "  source .venv/bin/activate"
echo "  bluetoothctl   # pair + trust OBD adapter"
echo "  python -m garage_logger --scan-ble"
echo "  python -m garage_logger --once"
