"""Main loop: presence → OBD snapshot → alert → Ohmmu → store."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from garage_logger import alerts, obd_snapshot, ohmmu_ble
from garage_logger.config import Config
from garage_logger.presence import PresenceMonitor, PresenceState, scan_ble
from garage_logger.store import ArrivalStore
from garage_logger.sync import SyncClient

log = logging.getLogger(__name__)


async def run_forever(cfg: Config) -> None:
    store = ArrivalStore(cfg.store.sqlite_path)
    sync = SyncClient(cfg.sync)
    monitor = PresenceMonitor(cfg.presence)
    snapshot_taken_this_visit = False

    log.info(
        "Garage logger started (dry_run=%s, min_rssi=%s, hv_alert<%s, sync=%s)",
        cfg.app.dry_run,
        cfg.presence.min_rssi,
        cfg.alerts.hv_soc_percent,
        cfg.sync.enabled,
    )

    while True:
        previous = monitor.state
        sample = monitor.poll()
        arrived = monitor.just_arrived(previous)

        if monitor.state is PresenceState.ABSENT:
            snapshot_taken_this_visit = False

        should_snapshot = arrived or (
            monitor.state is PresenceState.PRESENT
            and not cfg.app.one_snapshot_per_visit
            and not snapshot_taken_this_visit
        )

        if should_snapshot and not snapshot_taken_this_visit:
            log.info("Running arrival snapshot (RSSI=%s)", sample.rssi)
            await handle_arrival(cfg, store, sync, sample)
            snapshot_taken_this_visit = True
        elif cfg.sync.enabled:
            await asyncio.to_thread(sync.flush_outbox)

        await asyncio.sleep(cfg.presence.scan_interval_seconds)


async def handle_arrival(
    cfg: Config, store: ArrivalStore, sync: SyncClient, sample: Any
) -> int:
    presence_payload = {
        "seen": sample.seen,
        "rssi": sample.rssi,
        "obd_mac": cfg.presence.obd_mac,
    }

    # OBD first (classic SPP), then disconnect before BLE Ohmmu.
    obd = await asyncio.to_thread(obd_snapshot.take_snapshot, cfg.obd, dry_run=cfg.app.dry_run)
    hv_soc = obd.get("hv_soc_percent")

    alert = alerts.maybe_alert_low_hv_soc(
        cfg.alerts,
        hv_soc_percent=hv_soc if isinstance(hv_soc, (int, float)) else None,
        arrival_id=None,
    )

    ohmmu = await ohmmu_ble.take_snapshot(cfg.ohmmu, dry_run=cfg.app.dry_run)

    ts = time.time()
    arrival_id = store.insert_arrival(
        ts=ts,
        hv_soc_percent=hv_soc if isinstance(hv_soc, (int, float)) else None,
        alerted=bool(alert.get("triggered")),
        presence=presence_payload,
        obd=obd,
        ohmmu=ohmmu,
        alert=alert,
    )
    log.info(
        "Arrival %s stored (hv_soc=%s, alerted=%s, obd_ok=%s, ohmmu_ok=%s)",
        arrival_id,
        hv_soc,
        alert.get("triggered"),
        obd.get("ok"),
        ohmmu.get("ok"),
    )
    await asyncio.to_thread(
        sync.sync_arrival,
        arrival_id=arrival_id,
        ts=ts,
        hv_soc_percent=hv_soc if isinstance(hv_soc, (int, float)) else None,
        alerted=bool(alert.get("triggered")),
        presence=presence_payload,
        obd=obd,
        ohmmu=ohmmu,
        alert=alert,
    )
    return arrival_id


async def run_once(cfg: Config) -> int:
    """Force one snapshot without waiting for presence (bench / first bring-up)."""
    store = ArrivalStore(cfg.store.sqlite_path)
    sync = SyncClient(cfg.sync)

    class _Sample:
        seen = True
        rssi = 0

    return await handle_arrival(cfg, store, sync, _Sample())

async def run_scan_ble(timeout: float = 8.0) -> None:
    rows = await scan_ble(timeout=timeout)
    if not rows:
        print("No BLE devices found.")
        return
    print(f"{'RSSI':>5}  {'ADDRESS':<18}  NAME")
    for name, addr, rssi in rows:
        print(f"{rssi:>5}  {addr:<18}  {name}")
