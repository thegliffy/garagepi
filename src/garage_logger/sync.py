"""HTTP sync to garage-telemetry-api with local SQLite outbox."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from garage_logger.config import SyncConfig
from garage_logger.pid_map import obd_values_to_readings

log = logging.getLogger(__name__)


class SyncClient:
    def __init__(self, cfg: SyncConfig) -> None:
        self.cfg = cfg
        self.outbox = Path(cfg.outbox_sqlite_path)
        if cfg.enabled:
            self.outbox.parent.mkdir(parents=True, exist_ok=True)
            self._init_outbox()

    def _init_outbox(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    method TEXT NOT NULL,
                    path TEXT NOT NULL,
                    body_json TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.outbox)
        conn.row_factory = sqlite3.Row
        return conn

    def sync_arrival(
        self,
        *,
        arrival_id: int,
        ts: float,
        hv_soc_percent: float | None,
        alerted: bool,
        presence: dict[str, Any],
        obd: dict[str, Any],
        ohmmu: dict[str, Any],
        alert: dict[str, Any],
    ) -> None:
        if not self.cfg.enabled:
            return

        ts_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        session_body = {
            "source": "garagepi",
            "kind": "arrival",
            "vehicle_name": self.cfg.vehicle_name,
            "started_at": ts_iso,
            "meta": {"local_arrival_id": arrival_id, "device_id": self.cfg.device_id},
        }
        readings = obd_values_to_readings(obd.get("values") or {}, ts_iso=ts_iso)
        event_body = {
            "type": "arrival",
            "ts": ts_iso,
            "hv_soc_percent": hv_soc_percent,
            "alerted": alerted,
            "payload": {
                "local_arrival_id": arrival_id,
                "presence": presence,
                "obd": obd,
                "ohmmu": ohmmu,
                "alert": alert,
            },
        }

        # Try online path; on failure queue a compact job for flush.
        try:
            session = self._request_json("POST", "/v1/sessions", session_body)
            session_id = session["id"]
            if readings:
                self._request_json(
                    "POST",
                    f"/v1/sessions/{session_id}/readings",
                    {"readings": readings},
                )
            event_body["session_id"] = session_id
            self._request_json("POST", "/v1/events", event_body)
            self._request_json("POST", f"/v1/sessions/{session_id}/close", {})
            log.info("Synced arrival %s as session %s", arrival_id, session_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("Sync failed, queueing outbox: %s", exc)
            job = {
                "session": session_body,
                "readings": readings,
                "event": event_body,
            }
            self._enqueue("POST", "/v1/outbox/arrival", job)

        self.flush_outbox()

    def flush_outbox(self) -> int:
        if not self.cfg.enabled:
            return 0
        flushed = 0
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, method, path, body_json FROM outbox ORDER BY id ASC LIMIT 50"
            ).fetchall()
        for row in rows:
            body = json.loads(row["body_json"])
            try:
                if row["path"] == "/v1/outbox/arrival":
                    self._replay_arrival(body)
                else:
                    self._request_json(row["method"], row["path"], body)
                with self._connect() as conn:
                    conn.execute("DELETE FROM outbox WHERE id = ?", (row["id"],))
                flushed += 1
            except Exception as exc:  # noqa: BLE001
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE outbox SET attempts = attempts + 1, last_error = ? WHERE id = ?",
                        (str(exc), row["id"]),
                    )
                log.warning("Outbox id=%s still failing: %s", row["id"], exc)
                break
        return flushed

    def _replay_arrival(self, job: dict[str, Any]) -> None:
        session = self._request_json("POST", "/v1/sessions", job["session"])
        session_id = session["id"]
        readings = job.get("readings") or []
        if readings:
            self._request_json(
                "POST",
                f"/v1/sessions/{session_id}/readings",
                {"readings": readings},
            )
        event = dict(job["event"])
        event["session_id"] = session_id
        self._request_json("POST", "/v1/events", event)
        self._request_json("POST", f"/v1/sessions/{session_id}/close", {})

    def _enqueue(self, method: str, path: str, body: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO outbox (created_at, method, path, body_json) VALUES (?, ?, ?, ?)",
                (time.time(), method, path, json.dumps(body, default=str)),
            )

    def _request_json(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        url = self.cfg.base_url.rstrip("/") + path
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data if method.upper() != "GET" else None,
            method=method.upper(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.cfg.api_key}",
                "User-Agent": f"garagepi-sync/{self.cfg.device_id or 'unknown'}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {path}: {detail}") from exc
