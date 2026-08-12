"""Classic Bluetooth discovery / pairing helpers for OBD adapters."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

BLUETOOTHCTL = "/usr/bin/bluetoothctl"
RFKILL = "/usr/sbin/rfkill"
RFCOMM = "/usr/bin/rfcomm"
_SAFE_ENV = {**os.environ, "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}


_DEVICE_RE = re.compile(
    r"^Device\s+([0-9A-Fa-f:]{17})\s+(.*)$",
    re.MULTILINE,
)


@dataclass
class BtDevice:
    mac: str
    name: str
    paired: bool = False
    trusted: bool = False
    connected: bool = False


def _run(args: list[str], *, timeout: float = 30, input_text: str | None = None) -> str:
    try:
        completed = subprocess.run(
            args,
            input=input_text,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=_SAFE_ENV,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"command not found: {args[0]} — install bluez / bluez-tools") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"command timed out: {' '.join(args)}") from exc
    out = (completed.stdout or "") + (completed.stderr or "")
    return out


def ensure_adapter_on() -> None:
    _run([BLUETOOTHCTL, "power", "on"], timeout=10)
    _run([RFKILL, "unblock", "bluetooth"], timeout=5)


def list_known_devices() -> list[BtDevice]:
    out = _run([BLUETOOTHCTL, "devices"], timeout=10)
    devices: dict[str, BtDevice] = {}
    for match in _DEVICE_RE.finditer(out):
        mac = match.group(1).upper()
        name = match.group(2).strip() or "(unknown)"
        devices[mac] = BtDevice(mac=mac, name=name)

    for mac, dev in list(devices.items()):
        info = _run([BLUETOOTHCTL, "info", mac], timeout=8)
        dev.paired = "Paired: yes" in info
        dev.trusted = "Trusted: yes" in info
        dev.connected = "Connected: yes" in info
        name_match = re.search(r"Name:\s*(.+)", info)
        if name_match and name_match.group(1).strip():
            dev.name = name_match.group(1).strip()
    return sorted(devices.values(), key=lambda d: (not d.connected, d.name.lower(), d.mac))


def scan_devices(duration: float = 12.0) -> list[BtDevice]:
    """Classic inquiry scan, then return known+discovered devices."""
    ensure_adapter_on()
    # Non-interactive scan for a fixed window.
    try:
        subprocess.run(
            [BLUETOOTHCTL, "--timeout", str(int(duration)), "scan", "on"],
            text=True,
            capture_output=True,
            timeout=duration + 5,
            check=False,
            env=_SAFE_ENV,
        )
    except subprocess.TimeoutExpired:
        pass
    time.sleep(0.5)
    return list_known_devices()


def pair_trust_connect(mac: str, pins: tuple[str, ...] = ("1234", "0000", "12345")) -> dict[str, Any]:
    """Pair + trust + connect using blocking bluetoothctl commands.

    Classic OBD adapters often need PIN 1234/0000. We scan first so the device
    is in BlueZ's cache, then try each PIN via bt-agent.
    """
    mac = mac.strip().upper()
    ensure_adapter_on()
    logs: list[str] = []
    info = ""

    logs.append(_run([BLUETOOTHCTL, "power", "on"], timeout=10))
    logs.append(_run([BLUETOOTHCTL, "pairable", "on"], timeout=10))

    logs.append("starting discovery scan…")
    try:
        subprocess.run(
            [BLUETOOTHCTL, "--timeout", "15", "scan", "on"],
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
            env=_SAFE_ENV,
        )
    except subprocess.TimeoutExpired:
        pass
    logs.append(_run([BLUETOOTHCTL, "scan", "off"], timeout=10))
    time.sleep(0.5)

    known = _run([BLUETOOTHCTL, "devices"], timeout=10)
    logs.append(f"$ bluetoothctl devices\n{known}")
    if mac not in known.upper():
        raise RuntimeError(
            f"OBD {mac} not seen during scan. Power the adapter and retry Pair."
        )

    last_error = ""
    for pin in pins:
        pin_file = Path(f"/tmp/garagepi-bt-pin-{os.getpid()}.txt")
        # bt-agent pin file: "<mac|*> <pin>"
        pin_file.write_text(f"* {pin}\n{mac} {pin}\n", encoding="utf-8")
        agent = subprocess.Popen(
            ["bt-agent", "-c", "KeyboardOnly", "-p", str(pin_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=_SAFE_ENV,
        )
        try:
            time.sleep(0.5)
            # Drop a failed half-pair so we can retry with another PIN.
            logs.append(_run([BLUETOOTHCTL, "disconnect", mac], timeout=10))
            out_pair = _run([BLUETOOTHCTL, "pair", mac], timeout=90)
            logs.append(f"$ bluetoothctl pair (pin={pin})\n{out_pair}".strip())
            if "Failed to pair" in out_pair and "AuthenticationFailed" in out_pair:
                last_error = out_pair
                continue
            if "Failed to pair" in out_pair and "Already Exists" not in out_pair:
                # Other failures — still try trust/connect
                last_error = out_pair

            out_trust = _run([BLUETOOTHCTL, "trust", mac], timeout=20)
            logs.append(f"$ bluetoothctl trust\n{out_trust}".strip())
            out_conn = _run([BLUETOOTHCTL, "connect", mac], timeout=45)
            logs.append(f"$ bluetoothctl connect\n{out_conn}".strip())
            time.sleep(1.0)
            info = _run([BLUETOOTHCTL, "info", mac], timeout=10)
            logs.append(f"$ bluetoothctl info\n{info}")
            if "Paired: yes" in info or "Connected: yes" in info:
                break
            last_error = out_pair + "\n" + out_conn
        finally:
            agent.terminate()
            try:
                agent.wait(timeout=3)
            except subprocess.TimeoutExpired:
                agent.kill()
            try:
                pin_file.unlink(missing_ok=True)
            except OSError:
                pass

    if not info:
        info = _run([BLUETOOTHCTL, "info", mac], timeout=10)

    result = {
        "mac": mac,
        "paired": "Paired: yes" in info,
        "trusted": "Trusted: yes" in info,
        "connected": "Connected: yes" in info,
        "log": "\n\n".join(logs)[-5000:],
    }
    # Connected with SPP is enough for OBD even if bonding/pairing flag is quirky.
    if result["connected"] or result["paired"]:
        return result
    raise RuntimeError(
        f"Pair/connect failed for {mac}. "
        f"Tried PINs {', '.join(pins)}. "
        f"Last error:\n{(last_error or result['log'])[-1500:]}"
    )


def bind_rfcomm(mac: str, device: str = "/dev/rfcomm0", channel: int = 1) -> dict[str, str]:
    """Bind RFCOMM for ELM327 SPP. Needs root (sudo)."""
    mac = mac.strip().upper()
    # Release existing bind if present.
    subprocess.run(
        [RFCOMM, "release", device],
        text=True,
        capture_output=True,
        check=False,
        env=_SAFE_ENV,
    )
    completed = subprocess.run(
        [RFCOMM, "bind", device, mac, str(channel)],
        text=True,
        capture_output=True,
        check=False,
        env=_SAFE_ENV,
    )
    if completed.returncode != 0:
        err = (completed.stdout or "") + (completed.stderr or "")
        raise RuntimeError(
            f"rfcomm bind failed (try: sudo rfcomm bind {device} {mac} {channel}): {err}"
        )
    return {"device": device, "mac": mac, "channel": str(channel)}


def save_obd_mac(config_path: Path, mac: str, *, rfcomm_port: str = "/dev/rfcomm0") -> None:
    mac = mac.strip().upper()
    raw: dict[str, Any]
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    else:
        raw = {}
    raw.setdefault("presence", {})
    raw["presence"]["obd_mac"] = mac
    raw.setdefault("obd", {})
    raw["obd"]["port"] = rfcomm_port
    config_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
