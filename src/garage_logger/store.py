"""SQLite persistence for arrival sessions."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class ArrivalStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS arrivals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    hv_soc_percent REAL,
                    alerted INTEGER NOT NULL DEFAULT 0,
                    presence_json TEXT,
                    obd_json TEXT,
                    ohmmu_json TEXT,
                    alert_json TEXT
                )
                """
            )

    def insert_arrival(
        self,
        *,
        ts: float,
        hv_soc_percent: float | None,
        alerted: bool,
        presence: dict[str, Any],
        obd: dict[str, Any],
        ohmmu: dict[str, Any],
        alert: dict[str, Any],
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO arrivals (
                    ts, hv_soc_percent, alerted,
                    presence_json, obd_json, ohmmu_json, alert_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    hv_soc_percent,
                    1 if alerted else 0,
                    json.dumps(presence, default=str),
                    json.dumps(obd, default=str),
                    json.dumps(ohmmu, default=str),
                    json.dumps(alert, default=str),
                ),
            )
            return int(cur.lastrowid)
