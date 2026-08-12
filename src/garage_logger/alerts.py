"""Alert when HV SOC is below threshold."""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Any

from garage_logger.config import AlertsConfig

log = logging.getLogger(__name__)


def maybe_alert_low_hv_soc(
    cfg: AlertsConfig,
    *,
    hv_soc_percent: float | None,
    arrival_id: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate HV SOC against threshold and notify configured channels."""
    result: dict[str, Any] = {
        "evaluated": True,
        "triggered": False,
        "hv_soc_percent": hv_soc_percent,
        "threshold": cfg.hv_soc_percent,
        "channels": [],
        "errors": [],
    }

    if hv_soc_percent is None:
        result["errors"].append("HV SOC unavailable — no alert")
        return result

    if hv_soc_percent >= cfg.hv_soc_percent:
        return result

    result["triggered"] = True
    title = "Ioniq 5 HV battery low"
    body = (
        f"HV SOC is {hv_soc_percent:.1f}% (threshold {cfg.hv_soc_percent:g}%). "
        f"Arrival id={arrival_id}."
    )
    if extra:
        body += " " + json.dumps(extra, default=str)

    if cfg.ntfy_topic:
        try:
            _ntfy(cfg.ntfy_topic, title, body)
            result["channels"].append("ntfy")
        except Exception as exc:  # noqa: BLE001
            log.exception("ntfy failed")
            result["errors"].append(f"ntfy: {exc}")

    if cfg.telegram_bot_token and cfg.telegram_chat_id:
        try:
            _telegram(cfg.telegram_bot_token, cfg.telegram_chat_id, f"*{title}*\n{body}")
            result["channels"].append("telegram")
        except Exception as exc:  # noqa: BLE001
            log.exception("telegram failed")
            result["errors"].append(f"telegram: {exc}")

    if not result["channels"] and not result["errors"]:
        log.warning("Low HV SOC but no alert channels configured: %s", body)
        result["errors"].append("no alert channels configured")

    return result


def _ntfy(topic: str, title: str, body: str) -> None:
    url = f"https://ntfy.sh/{topic}"
    req = urllib.request.Request(
        url,
        data=body.encode("utf-8"),
        method="POST",
        headers={"Title": title, "Priority": "high", "Tags": "battery,car"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"ntfy HTTP {resp.status}")


def _telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}).encode()
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"telegram HTTP {resp.status}")
