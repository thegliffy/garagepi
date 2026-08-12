from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class PresenceConfig:
    obd_mac: str
    min_rssi: int = -70
    confirm_seconds: float = 25
    absent_seconds: float = 180
    scan_interval_seconds: float = 5


@dataclass
class ObdConfig:
    port: str = "/dev/rfcomm0"
    timeout_seconds: float = 30
    force_custom: bool = True


@dataclass
class OhmmuConfig:
    enabled: bool = True
    mac: str = ""
    timeout_seconds: float = 20


@dataclass
class AlertsConfig:
    hv_soc_percent: float = 30
    ntfy_topic: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


@dataclass
class StoreConfig:
    sqlite_path: str = "data/arrivals.db"


@dataclass
class SyncConfig:
    enabled: bool = False
    base_url: str = "http://127.0.0.1:8000"
    api_key: str = ""
    outbox_sqlite_path: str = "data/sync_outbox.db"
    timeout_seconds: float = 10
    vehicle_name: str = "ioniq5"
    device_id: str = "garagepi"


@dataclass
class AppConfig:
    one_snapshot_per_visit: bool = True
    dry_run: bool = False


@dataclass
class Config:
    presence: PresenceConfig
    obd: ObdConfig = field(default_factory=ObdConfig)
    ohmmu: OhmmuConfig = field(default_factory=OhmmuConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    store: StoreConfig = field(default_factory=StoreConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    app: AppConfig = field(default_factory=AppConfig)

    @classmethod
    def load(cls, path: str | Path) -> Config:
        raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(
            presence=PresenceConfig(**raw.get("presence", {})),
            obd=ObdConfig(**raw.get("obd", {})),
            ohmmu=OhmmuConfig(**raw.get("ohmmu", {})),
            alerts=AlertsConfig(**raw.get("alerts", {})),
            store=StoreConfig(**raw.get("store", {})),
            sync=SyncConfig(**raw.get("sync", {})),
            app=AppConfig(**raw.get("app", {})),
        )
