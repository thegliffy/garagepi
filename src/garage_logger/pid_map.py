"""Map garagepi / python-obd value names to OBD-II Mode 01 PID hex codes."""

from __future__ import annotations

from typing import Any

# Human / python-obd names → standard PID hex (uppercase, no spaces).
NAME_TO_PID: dict[str, str] = {
    "SPEED": "010D",
    "RPM": "010C",
    "COOLANT_TEMP": "0105",
    "THROTTLE_POS": "0111",
    "ENGINE_LOAD": "0104",
    "INTAKE_TEMP": "010F",
    "MAF": "0110",
    "FUEL_LEVEL": "012F",
    "ELM_VOLTAGE": "ATR",  # adapter meta — skip in readings (not a PID)
}


def _numeric(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict) and "magnitude" in value:
        try:
            return float(value["magnitude"])
        except (TypeError, ValueError):
            return None
    return None


def obd_values_to_readings(values: dict[str, Any], *, ts_iso: str) -> list[dict[str, Any]]:
    """Convert obd_snapshot values dict into API reading rows."""
    out: list[dict[str, Any]] = []
    for name, raw in values.items():
        pid = NAME_TO_PID.get(name)
        if not pid or len(pid) != 4 or not pid.startswith("01"):
            continue
        num = _numeric(raw)
        if num is None:
            continue
        out.append({"ts": ts_iso, "pid": pid, "value": num})
    return out
