"""Presence detection via OBD adapter Bluetooth visibility / RSSI."""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from enum import Enum, auto

from garage_logger.config import PresenceConfig

log = logging.getLogger(__name__)


class PresenceState(Enum):
    ABSENT = auto()
    CONFIRMING = auto()
    PRESENT = auto()


@dataclass
class PresenceSample:
    seen: bool
    rssi: int | None
    ts: float


class PresenceMonitor:
    """Edge detector: absent → present after RSSI stays strong long enough."""

    def __init__(self, cfg: PresenceConfig) -> None:
        self.cfg = cfg
        self.state = PresenceState.ABSENT
        self._strong_since: float | None = None
        self._weak_since: float | None = None
        self._mac = cfg.obd_mac.strip().upper()

    def poll(self) -> PresenceSample:
        sample = read_device_rssi(self._mac)
        now = sample.ts
        strong = sample.seen and sample.rssi is not None and sample.rssi >= self.cfg.min_rssi

        if self.state is PresenceState.ABSENT:
            if strong:
                self.state = PresenceState.CONFIRMING
                self._strong_since = now
                self._weak_since = None
            return sample

        if self.state is PresenceState.CONFIRMING:
            if not strong:
                self.state = PresenceState.ABSENT
                self._strong_since = None
                return sample
            assert self._strong_since is not None
            if now - self._strong_since >= self.cfg.confirm_seconds:
                self.state = PresenceState.PRESENT
                self._weak_since = None
                log.info("Arrival confirmed (RSSI=%s)", sample.rssi)
            return sample

        # PRESENT
        if strong:
            self._weak_since = None
        else:
            if self._weak_since is None:
                self._weak_since = now
            elif now - self._weak_since >= self.cfg.absent_seconds:
                self.state = PresenceState.ABSENT
                self._strong_since = None
                self._weak_since = None
                log.info("Departure confirmed")
        return sample

    def just_arrived(self, previous: PresenceState) -> bool:
        return previous is not PresenceState.PRESENT and self.state is PresenceState.PRESENT


def read_device_rssi(mac: str) -> PresenceSample:
    """Best-effort RSSI using bluetoothctl / hcitool. Returns seen=False if unknown."""
    mac = mac.upper()
    ts = time.time()

    # Prefer bluetoothctl info (works when device is known / nearby).
    try:
        out = subprocess.check_output(
            ["bluetoothctl", "info", mac],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return PresenceSample(seen=False, rssi=None, ts=ts)

    connected = "Connected: yes" in out
    rssi = _parse_rssi(out)

    if rssi is None:
        # Fallback: hcitool rssi only works while connected.
        try:
            rssi_out = subprocess.check_output(
                ["hcitool", "rssi", mac],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            rssi = _parse_rssi(rssi_out)
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            rssi = None

    seen = connected or rssi is not None or "Name:" in out
    return PresenceSample(seen=seen, rssi=rssi, ts=ts)


def _parse_rssi(text: str) -> int | None:
    match = re.search(r"RSSI:\s*(-?\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    match = re.search(r"rssi[=:\s]+(-?\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


async def scan_ble(timeout: float = 8.0) -> list[tuple[str, str, int]]:
    """List nearby BLE devices (name, address, RSSI) for Ohmmu discovery."""
    from bleak import BleakScanner

    devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    rows: list[tuple[str, str, int]] = []
    for addr, (dev, adv) in devices.items():
        name = dev.name or adv.local_name or ""
        rssi = adv.rssi if adv.rssi is not None else -999
        rows.append((name, addr, rssi))
    rows.sort(key=lambda r: r[2], reverse=True)
    return rows


async def sleep_scan_interval(seconds: float) -> None:
    await asyncio.sleep(seconds)
