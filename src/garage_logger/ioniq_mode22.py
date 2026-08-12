"""Ioniq 5 Mode 22 (UDS) PID helpers for python-obd.

Torque Pro CSV letters (Esprit1st / JejuSoul) are applied to the UDS data
bytes *after* the positive response header ``62`` + 2-byte DID. Empirically
validated against a live Ioniq 5 on python-obd (ISO-TP reassembled payload).
"""

from __future__ import annotations

from typing import Any, Callable

# Torque Pro letter index: a=0, b=1, ... z=25, aa=26, ab=27, ...
def _idx(letter: str) -> int:
    letter = letter.lower()
    if len(letter) == 1:
        return ord(letter) - ord("a")
    if len(letter) == 2 and letter.isalpha():
        return 26 * (ord(letter[0]) - ord("a") + 1) + (ord(letter[1]) - ord("a"))
    raise ValueError(f"bad Torque letter: {letter}")


def _u8(data: bytes, i: int) -> int:
    return data[i]


def _s8(data: bytes, i: int) -> int:
    v = data[i]
    return v - 256 if v > 127 else v


def _u16(data: bytes, hi: int, lo: int) -> int:
    return (data[hi] << 8) | data[lo]


def _s16(data: bytes, hi: int, lo: int) -> int:
    v = _u16(data, hi, lo)
    return v - 65536 if v > 32767 else v


def _u32(data: bytes, b0: int, b1: int, b2: int, b3: int) -> int:
    return (_u8(data, b0) << 24) | (_u8(data, b1) << 16) | (_u8(data, b2) << 8) | _u8(data, b3)


def _need(data: bytes, *letters: str) -> bool:
    return len(data) > max(_idx(L) for L in letters)


def concat_payload(messages: list[Any]) -> bytes:
    """Join python-obd Message.data buffers (starts with 0x62 for Mode 22)."""
    out = bytearray()
    for msg in messages:
        chunk = getattr(msg, "data", None)
        if chunk is None:
            continue
        out.extend(bytes(chunk))
    return bytes(out)


def uds_data(raw: bytes) -> bytes | None:
    """Strip ``62 <did_hi> <did_lo>``; return data bytes or None if short/bad."""
    if len(raw) < 4 or raw[0] != 0x62:
        return None
    return raw[3:]


def decode_220101(messages: list[Any]) -> dict[str, Any]:
    """BMS snapshot (header 7E4)."""
    raw = concat_payload(messages)
    data = uds_data(raw)
    if data is None or len(data) < 20:
        return {"_error": "short_or_bad_response", "_raw_len": len(raw), "_raw_hex": raw[:32].hex()}

    # Letters relative to first byte after 62 01 01 (see module docstring).
    e, k, l = _idx("e"), _idx("k"), _idx("l")
    m, n, o, p = _idx("m"), _idx("n"), _idx("o"), _idx("p")
    ad = _idx("ad")

    hv_soc = _u8(data, e) / 2.0
    current_a = _s16(data, k, l) / 10.0
    pack_v = _u16(data, m, n) / 10.0
    result: dict[str, Any] = {
        "HV_SOC": round(hv_soc, 1),
        "PACK_CURRENT_A": round(current_a, 2),
        "PACK_VOLTAGE_V": round(pack_v, 1),
        "PACK_POWER_KW": round(current_a * pack_v / 1000.0, 2),
        "BATT_TEMP_MAX_C": _s8(data, o),
        "BATT_TEMP_MIN_C": _s8(data, p),
    }
    if len(data) > ad:
        result["AUX_VOLTAGE_V"] = round(_u8(data, ad) * 0.1, 2)
    j = _idx("j")
    if len(data) > j:
        bits = _u8(data, j)
        result["MAIN_RELAY"] = bool(bits & 0x01)
        result["AC_PLUG"] = bool(bits & 0x20)
        result["CCS_PLUG"] = bool(bits & 0x40)
        result["HV_CHARGING"] = bool(bits & 0x80)
    # Cell voltage extremes (CSV x/50, z/50) — useful sanity check on web UI.
    x, z, aa = _idx("x"), _idx("z"), _idx("aa")
    if len(data) > aa:
        result["CELL_V_MAX"] = round(_u8(data, x) / 50.0, 3)
        result["CELL_V_MIN"] = round(_u8(data, z) / 50.0, 3)
        result["CELL_V_MIN_NO"] = _u8(data, aa)

    # Lifetime counters (Car Scanner / Torque CCC·CDC·CEC·CED·OpTime).
    if _need(data, "ae", "af", "ag", "ah"):
        result["CCC_AH"] = round(_u32(data, _idx("ae"), _idx("af"), _idx("ag"), _idx("ah")) / 10.0, 1)
    if _need(data, "ai", "aj", "ak", "al"):
        result["CDC_AH"] = round(_u32(data, _idx("ai"), _idx("aj"), _idx("ak"), _idx("al")) / 10.0, 1)
    if _need(data, "am", "an", "ao", "ap"):
        result["CEC_KWH"] = round(_u32(data, _idx("am"), _idx("an"), _idx("ao"), _idx("ap")) / 10.0, 1)
    if _need(data, "aq", "ar", "as", "at"):
        result["CED_KWH"] = round(_u32(data, _idx("aq"), _idx("ar"), _idx("as"), _idx("at")) / 10.0, 1)
    if _need(data, "au", "av", "aw", "ax"):
        optime_s = _u32(data, _idx("au"), _idx("av"), _idx("aw"), _idx("ax"))
        result["BATT_WORK_TIME_S"] = optime_s
        result["BATT_WORK_TIME_H"] = round(optime_s / 3600.0, 1)

    result["_pid"] = "220101"
    result["_header"] = "7E4"
    result["_raw_len"] = len(raw)
    return result


def decode_220105(messages: list[Any]) -> dict[str, Any]:
    """Extended BMS (display SOC, SOH, remaining energy, power limits)."""
    raw = concat_payload(messages)
    data = uds_data(raw)
    if data is None or len(data) < 32:
        return {"_error": "short_or_bad_response", "_raw_len": len(raw), "_raw_hex": raw[:32].hex()}

    # CSV lists display SOC as af/2 with a=0x62; after stripping the 3-byte
    # header that byte is at letter ac. SOH ((z<<8)+aa)/10 matches CSV letters
    # on the stripped payload.
    ac, ad = _idx("ac"), _idx("ad")
    z, aa = _idx("z"), _idx("aa")
    result: dict[str, Any] = {
        "HV_SOC_DISPLAY": round(_u8(data, ac) / 2.0, 1) if len(data) > ac else None,
        "HV_SOH": round(_u16(data, z, aa) / 10.0, 1) if len(data) > aa else None,
        "_pid": "220105",
        "_header": "7E4",
        "_raw_len": len(raw),
    }
    if len(data) > ad:
        # Remaining usable energy (Wh). Same ac byte as display SOC high nibble context.
        result["REMAINING_ENERGY_WH"] = _u16(data, ac, ad) * 2
        result["REMAINING_ENERGY_KWH"] = round(result["REMAINING_ENERGY_WH"] / 1000.0, 2)
    # Available charge / discharge power — CSV q,r / s,t with a=0x62 → n,o / p,q here.
    if _need(data, "n", "o"):
        result["AVAIL_CHARGE_KW"] = round(_u16(data, _idx("n"), _idx("o")) / 100.0, 2)
    if _need(data, "p", "q"):
        result["AVAIL_DISCHARGE_KW"] = round(_u16(data, _idx("p"), _idx("q")) / 100.0, 2)
    return result


def decode_22e011(messages: list[Any]) -> dict[str, Any]:
    """ICCU aux 12V SOC (header 7E5)."""
    raw = concat_payload(messages)
    data = uds_data(raw)
    if data is None or len(data) < 23:
        return {"_error": "short_or_bad_response", "_raw_len": len(raw), "_raw_hex": raw[:32].hex()}
    # CSV lists u with a=0x62; live payload puts a sane 0–100% value at w
    # after header strip (byte 0x62 in reassembled buffer ≈ 96–98%).
    w = _idx("w")
    return {
        "AUX_SOC": _u8(data, w) if len(data) > w else None,
        "_pid": "22E011",
        "_header": "7E5",
        "_raw_len": len(raw),
    }


def build_commands() -> list[tuple[str, Any]]:
    """Return (name, OBDCommand) Mode 22 queries for Ioniq 5."""
    from obd import OBDCommand
    from obd.protocols import ECU

    def _passthrough(decoder: Callable[[list[Any]], Any]) -> Callable[[list[Any]], Any]:
        return decoder

    cmds: list[tuple[str, Any]] = [
        (
            "IONIQ_220101",
            OBDCommand(
                "IONIQ_220101",
                "Ioniq BMS 220101",
                b"220101",
                0,
                _passthrough(decode_220101),
                ECU.ALL,
                False,
                header=b"7E4",
            ),
        ),
        (
            "IONIQ_220105",
            OBDCommand(
                "IONIQ_220105",
                "Ioniq BMS 220105",
                b"220105",
                0,
                _passthrough(decode_220105),
                ECU.ALL,
                False,
                header=b"7E4",
            ),
        ),
        (
            "IONIQ_22E011",
            OBDCommand(
                "IONIQ_22E011",
                "Ioniq ICCU aux SOC",
                b"22E011",
                0,
                _passthrough(decode_22e011),
                ECU.ALL,
                False,
                header=b"7E5",
            ),
        ),
    ]
    return cmds
