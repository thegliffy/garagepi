"""OBD2 full snapshot via python-obd (Ioniq custom PIDs added over time)."""

from __future__ import annotations

import logging
import time
from typing import Any

from garage_logger.config import ObdConfig

log = logging.getLogger(__name__)

# Standard commands that often work even on EVs. Expand with Mode 22 Ioniq PIDs.
STANDARD_COMMAND_NAMES = (
    "SPEED",
    "ELM_VOLTAGE",
    "GET_DTC",
)


def take_snapshot(cfg: ObdConfig, *, dry_run: bool = False) -> dict[str, Any]:
    """Connect, query known commands, disconnect. Returns a JSON-serializable dict."""
    started = time.time()
    if dry_run:
        log.warning("dry_run: returning fake OBD snapshot")
        return {
            "ok": True,
            "dry_run": True,
            "duration_s": 0.0,
            "port": cfg.port,
            "hv_soc_percent": 42.0,
            "values": {
                "SPEED": 0,
                "HV_SOC": 42.0,
                "HV_SOH": 98.0,
                "PACK_VOLTAGE": 650.0,
                "NOTE": "Replace with live python-obd queries",
            },
            "errors": [],
        }

    try:
        import obd
    except ImportError as exc:
        return _fail(cfg, started, f"python-obd not installed: {exc}")

    errors: list[str] = []
    values: dict[str, Any] = {}

    try:
        conn = obd.OBD(cfg.port, fast=False, timeout=cfg.timeout_seconds)
    except Exception as exc:  # noqa: BLE001 — surface adapter errors to session log
        return _fail(cfg, started, f"connect failed: {exc}")

    try:
        if not conn.is_connected():
            return _fail(cfg, started, f"not connected ({conn.status()})")

        values["protocol"] = conn.protocol_name()
        values["status"] = str(conn.status())

        for name in STANDARD_COMMAND_NAMES:
            cmd = getattr(obd.commands, name, None)
            if cmd is None:
                errors.append(f"unknown command {name}")
                continue
            try:
                resp = conn.query(cmd, force=cfg.force_custom)
                values[name] = _serialize_response(resp)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {exc}")

        # Ioniq Mode 22 PIDs (BMS / ICCU).
        for name, cmd in ioniq_custom_commands():
            try:
                resp = conn.query(cmd, force=True)
                if resp is None or resp.is_null():
                    values[name] = None
                    errors.append(f"{name}: null response")
                    continue
                decoded = resp.value
                values[name] = decoded
                if isinstance(decoded, dict):
                    for k, v in decoded.items():
                        if not str(k).startswith("_") and v is not None:
                            values[k] = v
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {exc}")

        hv_soc = _extract_hv_soc(values)
        return {
            "ok": True,
            "dry_run": False,
            "duration_s": round(time.time() - started, 2),
            "port": cfg.port,
            "hv_soc_percent": hv_soc,
            "values": values,
            "errors": errors,
        }
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def ioniq_custom_commands() -> list[tuple[str, Any]]:
    """Ioniq 5 Mode 22 OBDCommand list (header 7E4 / 7E5)."""
    from garage_logger.ioniq_mode22 import build_commands

    return build_commands()


def _extract_hv_soc(values: dict[str, Any]) -> float | None:
    for key in ("HV_SOC_DISPLAY", "HV_SOC", "HV_SOC_DISP", "IONIQ5_HVBAT_SOC"):
        if key in values and isinstance(values[key], (int, float)):
            return float(values[key])
        if key in values and isinstance(values[key], dict) and "magnitude" in values[key]:
            return float(values[key]["magnitude"])
    return None


def _serialize_response(resp: Any) -> Any:
    if resp is None or getattr(resp, "is_null", lambda: True)():
        return None
    value = resp.value
    if value is None:
        return None
    # Pint quantities
    magnitude = getattr(value, "magnitude", None)
    units = getattr(value, "units", None)
    if magnitude is not None:
        return {"magnitude": float(magnitude), "units": str(units) if units is not None else None}
    if isinstance(value, (list, tuple)):
        return list(value)
    return str(value)


def _fail(cfg: ObdConfig, started: float, message: str) -> dict[str, Any]:
    log.error("OBD snapshot failed: %s", message)
    return {
        "ok": False,
        "dry_run": False,
        "duration_s": round(time.time() - started, 2),
        "port": cfg.port,
        "hv_soc_percent": None,
        "values": {},
        "errors": [message],
    }
