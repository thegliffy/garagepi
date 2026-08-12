"""Minimal LAN web UI for Bluetooth setup + live Mode 22 OBD readings."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from garage_logger import bt_setup
from garage_logger.config import Config
from garage_logger.obd_snapshot import take_snapshot

log = logging.getLogger(__name__)

LAST_OBD_NAME = "last_obd_read.json"


def _last_obd_path(config_path: Path) -> Path:
    return config_path.resolve().parent / "data" / LAST_OBD_NAME


def _load_last_obd(config_path: Path) -> dict[str, Any] | None:
    path = _last_obd_path(config_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("could not load %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def _save_last_obd(config_path: Path, snap: dict[str, Any]) -> dict[str, Any]:
    path = _last_obd_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        **snap,
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return payload

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>garagepi</title>
  <style>
    :root {
      --bg: #12141a; --panel: #1c2030; --text: #e8eaef; --muted: #9aa3b5;
      --accent: #3d9cfd; --ok: #3ecf8e; --bad: #ff6b6b; --line: #2a3144;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
      background: radial-gradient(1200px 600px at 10% -10%, #1a2740, var(--bg));
      color: var(--text); min-height: 100vh;
    }
    main { max-width: 780px; margin: 0 auto; padding: 1.5rem; }
    h1 { font-size: 1.4rem; margin: 0 0 .25rem; }
    h2 { font-size: 1.05rem; margin: 1.6rem 0 .6rem; font-weight: 600; }
    p.sub { color: var(--muted); margin: 0 0 1rem; }
    .row { display: flex; gap: .6rem; flex-wrap: wrap; margin-bottom: .85rem; }
    button {
      appearance: none; border: 0; border-radius: 8px;
      background: var(--accent); color: #041018; font-weight: 600;
      padding: .65rem 1rem; cursor: pointer; font-size: .95rem;
    }
    button.secondary { background: #2b3348; color: var(--text); }
    button:disabled { opacity: .5; cursor: wait; }
    .status { min-height: 1.25rem; color: var(--muted); font-size: .9rem; margin-bottom: .75rem; }
    .status.err { color: var(--bad); } .status.ok { color: var(--ok); }
    ul { list-style: none; padding: 0; margin: 0; display: grid; gap: .55rem; }
    li, .card {
      background: var(--panel); border: 1px solid var(--line);
      border-radius: 10px; padding: .85rem 1rem;
    }
    .meta { display: flex; justify-content: space-between; gap: 1rem; flex-wrap: wrap; }
    .name { font-weight: 600; }
    .mac { font-family: ui-monospace, monospace; color: var(--muted); font-size: .9rem; }
    .flags { color: var(--muted); font-size: .8rem; }
    .flags .on { color: var(--ok); }
    .actions { display: flex; gap: .45rem; flex-wrap: wrap; margin-top: .45rem; }
    .actions button { font-size: .85rem; padding: .45rem .75rem; }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
      gap: .6rem; margin-top: .75rem;
    }
    .metric {
      background: #151a28; border: 1px solid var(--line); border-radius: 8px; padding: .7rem .8rem;
    }
    .metric .k { color: var(--muted); font-size: .75rem; text-transform: uppercase; letter-spacing: .04em; }
    .metric .v { font-size: 1.25rem; font-weight: 650; margin-top: .2rem; font-variant-numeric: tabular-nums; }
    .metric .u { color: var(--muted); font-size: .8rem; margin-left: .2rem; }
    pre.raw {
      margin: .75rem 0 0; padding: .75rem; background: #10141f; border-radius: 8px;
      overflow: auto; font-size: .75rem; color: var(--muted); max-height: 240px;
    }
    footer { margin-top: 1.5rem; color: var(--muted); font-size: .8rem; }
  </style>
</head>
<body>
  <main>
    <h1>garagepi</h1>
    <p class="sub">Bluetooth pairing + live Ioniq Mode 22 readings (not written to the database).</p>

    <h2>Live OBD (Mode 22)</h2>
    <p class="sub">Car on, adapter paired, rfcomm bound. Reads BMS 220101 / 220105 and aux 22E011.</p>
    <div class="row">
      <button id="obdBtn" type="button">Read OBD now</button>
    </div>
    <div id="obdStatus" class="status">Loading last read…</div>
    <div class="card">
      <div id="obdHero" class="grid"></div>
      <pre id="obdRaw" class="raw" hidden></pre>
    </div>

    <h2>Bluetooth</h2>
    <div class="row">
      <button id="scanBtn" type="button">Scan (~12s)</button>
      <button id="refreshBtn" class="secondary" type="button">Refresh known</button>
    </div>
    <div id="status" class="status">Ready.</div>
    <ul id="list"></ul>
    <footer>LAN only · http://&lt;pi-ip&gt;:8080/</footer>
  </main>
  <script>
    const statusEl = document.getElementById('status');
    const listEl = document.getElementById('list');
    const scanBtn = document.getElementById('scanBtn');
    const refreshBtn = document.getElementById('refreshBtn');
    const obdBtn = document.getElementById('obdBtn');
    const obdStatus = document.getElementById('obdStatus');
    const obdHero = document.getElementById('obdHero');
    const obdRaw = document.getElementById('obdRaw');

    const METRICS = [
      ['HV_SOC_DISPLAY', 'Display SOC', '%'],
      ['HV_SOC', 'BMS SOC', '%'],
      ['HV_SOH', 'SOH', '%'],
      ['REMAINING_ENERGY_KWH', 'Remaining', 'kWh'],
      ['PACK_VOLTAGE_V', 'Pack V', 'V'],
      ['PACK_CURRENT_A', 'Pack A', 'A'],
      ['PACK_POWER_KW', 'Power', 'kW'],
      ['AVAIL_CHARGE_KW', 'Avail charge', 'kW'],
      ['AVAIL_DISCHARGE_KW', 'Avail discharge', 'kW'],
      ['BATT_TEMP_MIN_C', 'Batt min', '°C'],
      ['BATT_TEMP_MAX_C', 'Batt max', '°C'],
      ['CELL_V_MIN', 'Cell min', 'V'],
      ['CELL_V_MAX', 'Cell max', 'V'],
      ['AUX_VOLTAGE_V', '12V bus', 'V'],
      ['AUX_SOC', '12V SOC', '%'],
      ['ELM_VOLTAGE', 'ELM V', 'V'],
      ['BATT_WORK_TIME_H', 'Batt work time', 'h'],
      ['BATT_WORK_TIME_S', 'Batt work time', 's'],
      ['CCC_AH', 'CCC (charge)', 'Ah'],
      ['CDC_AH', 'CDC (discharge)', 'Ah'],
      ['CEC_KWH', 'CEC (charged)', 'kWh'],
      ['CED_KWH', 'CED (discharged)', 'kWh'],
    ];

    function setStatus(el, msg, cls='') {
      el.className = 'status ' + cls;
      el.textContent = msg;
    }
    function escapeHtml(s) {
      return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }
    function flags(d) {
      return [['paired', d.paired],['trusted', d.trusted],['connected', d.connected]]
        .map(([k,v]) => `<span class="${v?'on':''}">${k}: ${v?'yes':'no'}</span>`).join(' ');
    }
    function num(v) {
      if (v == null) return '—';
      if (typeof v === 'object' && v.magnitude != null) return Number(v.magnitude).toFixed(1);
      if (typeof v === 'boolean') return v ? 'yes' : 'no';
      if (typeof v === 'number') {
        if (!Number.isFinite(v)) return '—';
        if (Number.isInteger(v) || Math.abs(v) >= 1000) {
          return v.toLocaleString('en-US', { maximumFractionDigits: 1 });
        }
        return Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2);
      }
      return String(v);
    }
    function formatWhen(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return iso;
      return d.toLocaleString();
    }
    function renderObd(data, { cached } = {}) {
      const values = data.values || {};
      obdHero.innerHTML = METRICS.map(([key, label, unit]) => {
        const v = values[key] != null ? values[key] : (key === 'HV_SOC' ? data.hv_soc_percent : null);
        return `<div class="metric"><div class="k">${label}</div><div class="v">${num(v)}<span class="u">${unit}</span></div></div>`;
      }).join('');
      ['MAIN_RELAY','HV_CHARGING','AC_PLUG','CCS_PLUG'].forEach(k => {
        if (values[k] == null) return;
        obdHero.innerHTML += `<div class="metric"><div class="k">${k.replaceAll('_',' ')}</div><div class="v">${num(values[k])}</div></div>`;
      });
      obdRaw.hidden = false;
      obdRaw.textContent = JSON.stringify(data, null, 2);
      const soc = data.hv_soc_percent;
      const when = formatWhen(data.saved_at);
      if (cached) {
        setStatus(obdStatus, when
          ? `Last read ${when} — HV SOC ${soc != null ? soc + '%' : 'n/a'} (cached; not DB)`
          : `Last read cached — HV SOC ${soc != null ? soc + '%' : 'n/a'}`, data.ok ? 'ok' : 'err');
      }
    }

    function render(devices) {
      if (!devices.length) {
        listEl.innerHTML = '<li><div class="name">No devices yet</div><div class="mac">Run a scan with the OBD advertising.</div></li>';
        return;
      }
      listEl.innerHTML = devices.map(d => `
        <li>
          <div class="meta">
            <div><div class="name">${escapeHtml(d.name || '(unknown)')}</div><div class="mac">${d.mac}</div></div>
            <div class="flags">${flags(d)}</div>
          </div>
          <div class="actions">
            <button type="button" data-act="pair" data-mac="${d.mac}">Pair / connect</button>
            <button type="button" class="secondary" data-act="save" data-mac="${d.mac}">Save as OBD</button>
            <button type="button" class="secondary" data-act="rfcomm" data-mac="${d.mac}">Bind rfcomm0</button>
          </div>
        </li>`).join('');
    }

    async function loadKnown() {
      setStatus(statusEl, 'Loading known devices…');
      const r = await fetch('/api/devices');
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || 'failed');
      render(data.devices || []);
      setStatus(statusEl, `Showing ${data.devices.length} device(s).`, 'ok');
    }
    async function scan() {
      scanBtn.disabled = true; refreshBtn.disabled = true;
      setStatus(statusEl, 'Scanning classic Bluetooth…');
      try {
        const r = await fetch('/api/scan', { method: 'POST' });
        const data = await r.json();
        if (!r.ok) throw new Error(data.detail || 'scan failed');
        render(data.devices || []);
        setStatus(statusEl, `Scan done — ${data.devices.length} device(s).`, 'ok');
      } catch (e) {
        setStatus(statusEl, String(e.message || e), 'err');
      } finally {
        scanBtn.disabled = false; refreshBtn.disabled = false;
      }
    }
    async function act(action, mac) {
      setStatus(statusEl, `${action} ${mac}…`);
      try {
        const r = await fetch('/api/' + action, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mac }),
        });
        const data = await r.json();
        if (!r.ok) throw new Error(data.detail || action + ' failed');
        setStatus(statusEl, data.message || (action + ' ok'), 'ok');
        await loadKnown();
      } catch (e) {
        setStatus(statusEl, String(e.message || e), 'err');
      }
    }
    async function loadLastObd() {
      try {
        const r = await fetch('/api/obd/last');
        const data = await r.json();
        if (!r.ok) throw new Error(data.detail || 'failed to load last read');
        if (!data.available) {
          setStatus(obdStatus, 'No previous read yet — press Read OBD now.');
          return;
        }
        renderObd(data, { cached: true });
      } catch (e) {
        setStatus(obdStatus, String(e.message || e), 'err');
      }
    }
    async function readObd() {
      obdBtn.disabled = true;
      setStatus(obdStatus, 'Reading Mode 22 PIDs… (car on, ~30–60s)');
      try {
        const r = await fetch('/api/obd/read', { method: 'POST' });
        const data = await r.json();
        if (!r.ok) throw new Error(data.detail || 'OBD read failed');
        renderObd(data);
        const soc = data.hv_soc_percent;
        const when = formatWhen(data.saved_at);
        setStatus(obdStatus, data.ok
          ? `OK in ${data.duration_s}s${when ? ' at ' + when : ''} — HV SOC ${soc != null ? soc + '%' : 'n/a'} (cached locally; not DB)`
          : `OBD not ok: ${(data.errors||[]).join('; ')}`, data.ok ? 'ok' : 'err');
      } catch (e) {
        setStatus(obdStatus, String(e.message || e), 'err');
      } finally {
        obdBtn.disabled = false;
      }
    }

    listEl.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-act]');
      if (!btn) return;
      act(btn.dataset.act, btn.dataset.mac);
    });
    scanBtn.addEventListener('click', scan);
    refreshBtn.addEventListener('click', () => loadKnown().catch(e => setStatus(statusEl, String(e), 'err')));
    obdBtn.addEventListener('click', readObd);
    loadKnown().catch(e => setStatus(statusEl, String(e), 'err'));
    loadLastObd();
  </script>
</body>
</html>
"""


class MacBody(BaseModel):
    mac: str = Field(..., min_length=17, max_length=17)


def create_app(config_path: Path) -> FastAPI:
    app = FastAPI(title="garagepi setup", docs_url=None, redoc_url=None)
    app.state.config_path = config_path

    @app.get("/", response_class=HTMLResponse)
    async def index(_: Request) -> str:
        return PAGE

    @app.get("/api/devices")
    async def devices() -> JSONResponse:
        try:
            rows = bt_setup.list_known_devices()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        return JSONResponse({"devices": [d.__dict__ for d in rows]})

    @app.post("/api/scan")
    async def scan() -> JSONResponse:
        try:
            rows = bt_setup.scan_devices(duration=12.0)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        return JSONResponse({"devices": [d.__dict__ for d in rows]})

    @app.post("/api/pair")
    async def pair(body: MacBody) -> JSONResponse:
        try:
            result = bt_setup.pair_trust_connect(body.mac)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        msg = (
            f"{body.mac}: paired={result['paired']} "
            f"trusted={result['trusted']} connected={result['connected']}"
        )
        return JSONResponse({"message": msg, **result})

    @app.post("/api/save")
    async def save(body: MacBody) -> JSONResponse:
        try:
            bt_setup.save_obd_mac(app.state.config_path, body.mac)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        return JSONResponse(
            {"message": f"Saved {body.mac} to {app.state.config_path}", "mac": body.mac.upper()}
        )

    @app.post("/api/rfcomm")
    async def rfcomm(body: MacBody) -> JSONResponse:
        try:
            result = bt_setup.bind_rfcomm(body.mac)
            bt_setup.save_obd_mac(app.state.config_path, body.mac, rfcomm_port=result["device"])
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        return JSONResponse(
            {
                "message": f"Bound {result['device']} → {result['mac']} and saved to config",
                **result,
            }
        )

    @app.get("/api/obd/last")
    async def obd_last() -> JSONResponse:
        """Return the most recent UI OBD snapshot (local cache only)."""
        cached = _load_last_obd(app.state.config_path)
        if cached is None:
            return JSONResponse({"available": False})
        return JSONResponse({"available": True, **cached})

    @app.post("/api/obd/read")
    async def obd_read() -> JSONResponse:
        """Live Mode 22 snapshot for the web UI — does not write local DB or sync API."""
        try:
            cfg = Config.load(app.state.config_path)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, f"config error: {exc}") from exc

        def _read() -> dict:
            return take_snapshot(cfg.obd, dry_run=False)

        try:
            snap = await asyncio.to_thread(_read)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc

        try:
            snap = _save_last_obd(app.state.config_path, snap)
        except OSError as exc:
            log.warning("could not cache last OBD read: %s", exc)
        return JSONResponse(snap)

    return app


def run_webui(config_path: Path, host: str = "0.0.0.0", port: int = 8080) -> None:
    import uvicorn

    app = create_app(config_path)
    log.info("garagepi UI at http://%s:%s/  (config=%s)", host, port, config_path)
    uvicorn.run(app, host=host, port=port, log_level="info")
