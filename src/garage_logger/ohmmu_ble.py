"""Ohmmu 12V Bluetooth BMS reader (stub until GATT protocol is decoded)."""

from __future__ import annotations

import logging
import time
from typing import Any

from garage_logger.config import OhmmuConfig

log = logging.getLogger(__name__)


async def take_snapshot(cfg: OhmmuConfig, *, dry_run: bool = False) -> dict[str, Any]:
    started = time.time()

    if not cfg.enabled:
        return {
            "ok": True,
            "skipped": True,
            "reason": "ohmmu.enabled is false",
            "duration_s": 0.0,
            "values": {},
        }

    if dry_run:
        log.warning("dry_run: returning fake Ohmmu snapshot")
        return {
            "ok": True,
            "dry_run": True,
            "duration_s": 0.0,
            "mac": cfg.mac,
            "values": {
                "soc_percent": 88.0,
                "pack_voltage": 13.3,
                "current_a": 0.1,
                "temp_c": 24.0,
                "NOTE": "Replace after BLE reverse-engineering",
            },
        }

    if not cfg.mac:
        return {
            "ok": False,
            "duration_s": round(time.time() - started, 2),
            "mac": "",
            "values": {},
            "errors": ["ohmmu.mac not set — run: python -m garage_logger --scan-ble"],
        }

    # Protocol TBD: use bleak to connect, discover GATT, decode like the Ohmmu app.
    # Until then, only verify the device is advertisable.
    try:
        from bleak import BleakScanner

        device = await BleakScanner.find_device_by_address(cfg.mac, timeout=cfg.timeout_seconds)
        if device is None:
            return {
                "ok": False,
                "duration_s": round(time.time() - started, 2),
                "mac": cfg.mac,
                "values": {},
                "errors": [f"Ohmmu device not found: {cfg.mac}"],
            }
        return {
            "ok": True,
            "duration_s": round(time.time() - started, 2),
            "mac": cfg.mac,
            "values": {
                "name": device.name,
                "address": device.address,
                "protocol_status": "advertisement_seen_only",
                "NOTE": "GATT decode not implemented yet",
            },
            "errors": [],
        }
    except Exception as exc:  # noqa: BLE001
        log.exception("Ohmmu BLE error")
        return {
            "ok": False,
            "duration_s": round(time.time() - started, 2),
            "mac": cfg.mac,
            "values": {},
            "errors": [str(exc)],
        }
