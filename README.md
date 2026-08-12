# Garage logger (Ioniq 5)

Headless Raspberry Pi app that detects when your car is parked under the Pi, takes a full Bluetooth OBD2 snapshot, optionally reads an Ohmmu 12V BLE battery, and alerts if HV SOC is below 30%.

## Recommended Pi OS

Use **Raspberry Pi OS Bookworm (64-bit) Lite**.

| Choice | Why |
| --- | --- |
| **Bookworm 64-bit Lite** | Current Debian 12 base, solid BlueZ, light enough for a garage box |
| Desktop image | Fine if you want a monitor; unnecessary overhead for this service |
| Ubuntu for Pi | Works, but BlueZ / `rfcomm` docs and community examples skew toward Pi OS |

Flash with [Raspberry Pi Imager](https://www.raspberrypi.com/software/):

1. OS → Raspberry Pi OS (other) → **Raspberry Pi OS Lite (64-bit)**
2. Gear icon → set hostname, user, Wi‑Fi, enable SSH, locale
3. Boot, SSH in, then run the setup steps below

Pi 4 or 5 recommended. Built-in Bluetooth is enough to start; a USB Bluetooth dongle later helps if OBD (classic SPP) and Ohmmu (BLE) fight over one radio.

## What you need on the car

- Bluetooth OBD2 adapter left plugged in (prefer one with **auto-sleep**, e.g. Vgate iCar Pro series — Ioniq 5 OBD power is always on)
- Optional: Ohmmu 12V LiFePO4 with Bluetooth BMS

## Pi setup (once)

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip bluetooth bluez rfkill git
sudo usermod -aG bluetooth,dialout "$USER"
# log out / back in after group change

cd ~
git clone <your-repo-url> garage-logger   # or copy this project
cd garage-logger
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp config.example.yaml config.yaml
# edit config.yaml: OBD MAC, thresholds, alert settings
```

Pair the OBD adapter (classic Bluetooth):

```bash
bluetoothctl
# power on
# agent on
# default-agent
# scan on
# pair AA:BB:CC:DD:EE:FF
# trust AA:BB:CC:DD:EE:FF
# quit
```

Bind RFCOMM (example; MAC from `config.yaml`):

```bash
sudo rfcomm bind /dev/rfcomm0 AA:BB:CC:DD:EE:FF 1
```

Quick test:

```bash
source .venv/bin/activate
python -m garage_logger --once
```

Bluetooth setup web UI (scan / pair OBD on the LAN):

```bash
source .venv/bin/activate
python -m garage_logger --webui
# open http://<pi-ip>:8080/
```

Install as a service (optional):

```bash
sudo cp systemd/garage-logger.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now garage-logger
```

## Project layout

```
src/garage_logger/
  app.py            # presence → snapshot → alert → store → sync loop
  presence.py       # OBD adapter RSSI / visibility
  obd_snapshot.py   # python-obd full snapshot (Ioniq PIDs grow here)
  ohmmu_ble.py      # Ohmmu BLE stub (protocol TBD)
  alerts.py         # HV SOC < threshold notifications
  store.py          # SQLite arrival sessions
  sync.py           # HTTP sync to garage-telemetry-api (+ outbox)
  pid_map.py        # OBD value names → PID hex
  config.py         # YAML config loader
```

## Server sync (Postgres + Grafana)

Shared ingest API lives in sibling repo `../garage-telemetry-api` (Docker Postgres + FastAPI).
Enable in `config.yaml`:

```yaml
sync:
  enabled: true
  base_url: "http://<server-lan-ip>:8000"
  api_key: "garagepi-dev-key"
```

Grafana connects read-only to Postgres — see `garage-telemetry-api/docs/grafana-notes.md`.
Android contract: `garage-telemetry-api/docs/ANDROID_CONTRACT.md`.

Pi on LAN: `10.2.31.6` (hostname `garagepi`).

## Config

See `config.example.yaml`. Important fields:

- `presence.obd_mac` — Bluetooth MAC of the OBD adapter
- `presence.min_rssi` — calibrate in-stall vs on-street
- `alerts.hv_soc_percent` — default `30`
- `alerts.ntfy_topic` — optional [ntfy.sh](https://ntfy.sh) push topic

## Status

Skeleton: presence gate, OBD snapshot stub, Ohmmu stub, SQLite store, ntfy alert stub.  
Next: calibrate RSSI on your Pi, wire real Ioniq Mode 22 PIDs, reverse-engineer Ohmmu BLE.
