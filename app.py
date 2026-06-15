"""
SunWatch — free self-hosted monitoring for SunPower / SunStrong solar systems.

Run it on anything that's always on (Raspberry Pi, old laptop, NAS, mini PC):

    PVS_HOST=192.168.1.50 PVS_SERIAL_LAST5=A1234 python3 app.py

Then open http://<that-machine>:5050 in your browser or phone.

It polls your PVS gateway every POLL_SECONDS, stores history in SQLite
(sunwatch.db, created automatically), and serves a live dashboard.
No cloud. No subscription. Your data stays in your house.
"""

import os
import time
import sqlite3
import threading
import logging
from datetime import datetime, timedelta

from flask import Flask, jsonify, send_from_directory, request

from pvs_client import PVSClient, PVSError

# ----------------------------------------------------------------- settings
PVS_HOST = os.environ.get("PVS_HOST", "")            # e.g. 192.168.1.50
SERIAL5 = os.environ.get("PVS_SERIAL_LAST5", "")     # last 5 chars of PVS serial
POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "30"))
PANEL_POLL_SECONDS = int(os.environ.get("PANEL_POLL_SECONDS", "120"))
PORT = int(os.environ.get("PORT", "5050"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "sunwatch.db"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("sunwatch")

app = Flask(__name__, static_folder="static")

state = {
    "live": {},        # latest livedata snapshot
    "panels": [],      # latest per-panel data
    "info": {},        # firmware etc.
    "last_ok": None,   # timestamp of last successful poll
    "error": None,
    "mode": None,
}
_state_lock = threading.Lock()


# ----------------------------------------------------------------- database
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS samples (
            ts          INTEGER PRIMARY KEY,   -- unix seconds
            pv_kw       REAL,                  -- solar production
            load_kw     REAL,                  -- home consumption
            net_kw      REAL,                  -- grid (+import / -export)
            pv_kwh      REAL,                  -- lifetime production
            net_kwh     REAL,
            load_kwh    REAL,
            soc         REAL                   -- battery %, null if no SunVault
        );
        CREATE TABLE IF NOT EXISTS panel_samples (
            ts          INTEGER,
            sn          TEXT,
            kw          REAL,
            kwh_life    REAL,
            temp_c      REAL,
            PRIMARY KEY (ts, sn)
        );
        CREATE TABLE IF NOT EXISTS daily (
            day         TEXT PRIMARY KEY,      -- YYYY-MM-DD
            pv_kwh      REAL,                  -- production that day
            load_kwh    REAL,
            export_kwh  REAL,
            import_kwh  REAL
        );
        """)


def store_sample(live: dict):
    ts = int(live.get("time") or time.time())
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?)",
            (
                ts,
                live.get("pv_p"),
                live.get("site_load_p"),
                live.get("net_p"),
                live.get("pv_en"),
                live.get("net_en"),
                live.get("site_load_en"),
                live.get("soc"),
            ),
        )
    update_daily(ts, live)


def update_daily(ts: int, live: dict):
    """Track today's kWh by diffing lifetime counters against the day's first reading."""
    day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    with db() as conn:
        first = conn.execute(
            "SELECT pv_kwh, load_kwh FROM samples WHERE ts >= ? ORDER BY ts LIMIT 1",
            (int(datetime.strptime(day, "%Y-%m-%d").timestamp()),),
        ).fetchone()
        if not first or first[0] is None:
            return
        pv_today = (live.get("pv_en") or 0) - first[0]
        load_today = ((live.get("site_load_en") or 0) - first[1]) if first[1] is not None else None
        conn.execute(
            "INSERT INTO daily(day, pv_kwh, load_kwh) VALUES(?,?,?) "
            "ON CONFLICT(day) DO UPDATE SET pv_kwh=excluded.pv_kwh, load_kwh=excluded.load_kwh",
            (day, round(max(pv_today, 0), 3),
             round(max(load_today, 0), 3) if load_today is not None else None),
        )


def store_panels(panels: list):
    ts = int(time.time())
    with db() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO panel_samples VALUES (?,?,?,?,?)",
            [(ts, p["sn"], p["kw"], p["kwh_life"], p.get("temp_c")) for p in panels],
        )


# ------------------------------------------------------------------- poller
def poller():
    if not PVS_HOST:
        log.error("PVS_HOST is not set. Set it to your PVS gateway's IP address.")
        with _state_lock:
            state["error"] = "PVS_HOST not configured"
        return

    client = PVSClient(PVS_HOST, SERIAL5)
    last_panel_poll = 0

    def fetch_panels(client):
        try:
            return client.inverters()
        except (PVSError, Exception) as e:
            log.warning("Panel read failed: %s", e)
            return None

    while True:
        try:
            if client.mode is None:
                client.detect()
                info = client.supervisor_dict()
                if client.mode == "varserver":
                    info = {**info, **client.system_info()}
                with _state_lock:
                    state["mode"] = client.mode
                    state["info"] = info
                # Always fetch panels right after first connect
                panels = fetch_panels(client)
                if panels:
                    store_panels(panels)
                    last_panel_poll = time.time()
                    with _state_lock:
                        state["panels"] = panels

            want_panels = (time.time() - last_panel_poll) >= PANEL_POLL_SECONDS
            if client.mode == "varserver":
                live = client.livedata()
                panels = fetch_panels(client) if want_panels else None
            else:
                live, panels = client.legacy_snapshot()
                if not want_panels:
                    panels = None

            store_sample(live)
            if panels is not None:
                store_panels(panels)
                last_panel_poll = time.time()

            with _state_lock:
                state["live"] = live
                if panels is not None:
                    state["panels"] = panels
                state["last_ok"] = time.time()
                state["error"] = None

        except (PVSError, Exception) as e:
            log.warning("Poll failed: %s", e)
            with _state_lock:
                state["error"] = str(e)
            # force re-detect next round in case firmware/API changed
            client.mode = None

        time.sleep(POLL_SECONDS)


# ---------------------------------------------------------------------- API
@app.get("/")
def index():
    resp = send_from_directory("static", "index.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.json")
def manifest():
    return send_from_directory("static", "manifest.json")


@app.get("/api/now")
def api_now():
    with _state_lock:
        live = dict(state["live"])
        pv = live.get("pv_p") or 0
        load = live.get("site_load_p")
        net = live.get("net_p")
        ess = live.get("ess_p")
        out = {
            "ok": state["error"] is None and state["last_ok"] is not None,
            "error": state["error"],
            "mode": state["mode"],
            "info": state["info"],
            "last_ok": state["last_ok"],
            "pv_kw": live.get("pv_p"),
            "load_kw": load,
            "net_kw": net,
            "ess_kw": ess,
            "soc": live.get("soc"),
            "pv_kwh_life": live.get("pv_en"),
            "load_kwh_life": live.get("site_load_en"),
            "backup_mins": live.get("backupTimeRemaining"),
        }
        if load and load > 0 and pv is not None:
            out["self_pct"] = round(min(100, max(0, (pv / load) * 100)), 1)
        else:
            out["self_pct"] = None
    today = datetime.now().strftime("%Y-%m-%d")
    with db() as conn:
        row = conn.execute("SELECT pv_kwh, load_kwh FROM daily WHERE day=?", (today,)).fetchone()
    out["pv_kwh_today"] = row[0] if row else 0
    out["load_kwh_today"] = row[1] if row else None
    return jsonify(out)


@app.get("/api/history")
def api_history():
    """Power samples for charting. ?hours=24 (default) up to 168."""
    hours = min(int(request.args.get("hours", 24)), 168)
    since = int(time.time()) - hours * 3600
    with db() as conn:
        rows = conn.execute(
            "SELECT ts, pv_kw, load_kw, net_kw, soc FROM samples "
            "WHERE ts >= ? ORDER BY ts", (since,),
        ).fetchall()
    # thin the data so charts stay fast (~600 points max)
    step = max(1, len(rows) // 600)
    rows = rows[::step]
    return jsonify([
        {"ts": r[0], "pv": r[1], "load": r[2], "net": r[3], "soc": r[4]} for r in rows
    ])


@app.get("/api/daily")
def api_daily():
    days = min(int(request.args.get("days", 30)), 365)
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    with db() as conn:
        rows = conn.execute(
            "SELECT day, pv_kwh, load_kwh FROM daily WHERE day >= ? ORDER BY day", (since,),
        ).fetchall()
    return jsonify([{"day": r[0], "pv": r[1], "load": r[2]} for r in rows])


@app.get("/api/panels")
def api_panels():
    with _state_lock:
        panels = list(state["panels"])
    if not panels:
        return jsonify([])
    total_kw = sum(p.get("kw") or 0 for p in panels)
    temps = [p["temp_c"] for p in panels if p.get("temp_c") is not None]
    return jsonify({
        "panels": panels,
        "summary": {
            "count": len(panels),
            "total_kw": round(total_kw, 4),
            "total_w": round(total_kw * 1000),
            "avg_temp_c": round(sum(temps) / len(temps), 1) if temps else None,
            "max_kw": max((p.get("kw") or 0 for p in panels), default=0),
        },
    })


if __name__ == "__main__":
    init_db()
    threading.Thread(target=poller, daemon=True).start()
    log.info("SunWatch running at http://0.0.0.0:%d  (PVS: %s)", PORT, PVS_HOST or "NOT SET")
    app.run(host="0.0.0.0", port=PORT)
