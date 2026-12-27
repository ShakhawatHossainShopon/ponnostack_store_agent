"""FastAPI entrypoint for PonnoStack Store Agent (:5070) — Core-VPS Integrated."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import httpx
import psutil
from pydantic import BaseModel
import uvicorn

from adapters.registry import get_active_adapters, get_all_adapters
from core.config import (
    AGENT_HOST,
    AGENT_PORT,
    CORE_VPS_URL,
    DAILY_SCAN_ENABLED,
    DAILY_SCAN_HOUR_BDT,
    DAILY_SCAN_MINUTE_BDT,
    DATA_DIR,
    PONNOSTACK_STORE_CATALOG_PUSH_URL,
    VERSION,
)
from core.database import (
    get_conn,
    get_fixed_profit_bdt,
    init_db,
    list_saved_categories,
    list_unified_categories,
    list_unified_products,
    set_fixed_profit_bdt,
)
from services.social_poster import get_social_status, poll_and_publish_due_posts
from services.sync_service import ScanCancelledError, run_full_sync

STARTED_AT = time.time()
STATUS_FILE = DATA_DIR / "scan_status.json"
ALLOWED_SCOPES = ("all", "dropshipping_bd", "shopbase_bd", "dropify_bd")

_scan_lock = threading.Lock()
_scan_state: dict[str, Any] = {
    "running": False,
    "scope": None,
    "trigger": None,
    "started_at": None,
    "finished_at": None,
    "ok": None,
    "error": "",
    "stats": {},
    "push_results": {},
}
_scheduler: BackgroundScheduler | None = None
_last_scheduled_run_iso: str | None = None


def _write_scan_status(state: dict[str, Any]) -> None:
    try:
        STATUS_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _load_persisted_scan_status() -> dict[str, Any]:
    if not STATUS_FILE.exists():
        return dict(_scan_state)
    try:
        parsed = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return dict(_scan_state)


_scan_cancel_event = threading.Event()


def _execute_scan_worker(scope: str, trigger: str = "manual") -> None:
    global _last_scheduled_run_iso
    started_at = datetime.now(timezone.utc).isoformat()
    started_ts = time.time()
    _scan_cancel_event.clear()

    def _on_progress(prog: dict[str, Any]) -> None:
        with _scan_lock:
            _scan_state.update(
                {
                    "progress_pct": int(prog.get("progress_pct", 0)),
                    "stage": str(prog.get("stage", "")),
                    "stage_label": str(prog.get("stage_label", "")),
                    "steps": prog.get("steps", []),
                    "elapsed_sec": max(0, int(time.time() - started_ts)),
                }
            )
            _write_scan_status(_scan_state)

    with _scan_lock:
        _scan_state.update(
            {
                "running": True,
                "cancelled": False,
                "scope": scope,
                "trigger": trigger,
                "started_at": started_at,
                "finished_at": None,
                "elapsed_sec": 0,
                "progress_pct": 3,
                "stage": "INIT",
                "stage_label": "স্ক্যান শুরু হচ্ছে...",
                "steps": [],
                "ok": None,
                "error": "",
                "stats": {},
                "push_results": {},
            }
        )
        _write_scan_status(_scan_state)
    if trigger == "scheduled":
        _last_scheduled_run_iso = started_at

    try:
        init_db()
        result = run_full_sync(
            include_products=True,
            supplier_filter=scope,
            progress_cb=_on_progress,
            cancel_event=_scan_cancel_event,
        )
        with _scan_lock:
            _scan_state.update(
                {
                    "running": False,
                    "cancelled": False,
                    "scope": scope,
                    "trigger": trigger,
                    "started_at": started_at,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "elapsed_sec": max(1, int(time.time() - started_ts)),
                    "progress_pct": 100,
                    "stage": "COMPLETED",
                    "stage_label": "স্ক্যান সফলভাবে সম্পন্ন হয়েছে!",
                    "steps": result.get("steps", _scan_state.get("steps", [])),
                    "ok": True,
                    "error": "",
                    "stats": result.get("stats", {}),
                    "push_results": result.get("push_results", {}),
                }
            )
            _write_scan_status(_scan_state)
    except ScanCancelledError as exc:
        with _scan_lock:
            _scan_state.update(
                {
                    "running": False,
                    "cancelled": True,
                    "scope": scope,
                    "trigger": trigger,
                    "started_at": started_at,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "elapsed_sec": max(1, int(time.time() - started_ts)),
                    "stage": "CANCELLED",
                    "stage_label": "স্ক্যান বন্ধ করা হয়েছে।",
                    "ok": False,
                    "error": str(exc),
                }
            )
            _write_scan_status(_scan_state)
    except Exception as exc:
        with _scan_lock:
            _scan_state.update(
                {
                    "running": False,
                    "cancelled": False,
                    "scope": scope,
                    "trigger": trigger,
                    "started_at": started_at,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "elapsed_sec": max(1, int(time.time() - started_ts)),
                    "stage": "ERROR",
                    "stage_label": "স্ক্যানে ত্রুটি দেখা দিয়েছে।",
                    "ok": False,
                    "error": str(exc),
                }
            )
            _write_scan_status(_scan_state)


def stop_background_scan() -> dict[str, Any]:
    with _scan_lock:
        if not _scan_state.get("running"):
            return {"ok": True, "stopped": False, "message": "বর্তমানে কোনো স্ক্যান চলছে না।", "status": dict(_scan_state)}
        _scan_cancel_event.set()
        _scan_state["stage_label"] = "স্ক্যান বন্ধ করা হচ্ছে..."
        _write_scan_status(_scan_state)
        return {"ok": True, "stopped": True, "message": "স্ক্যান বন্ধের নির্দেশ পাঠানো হয়েছে।", "status": dict(_scan_state)}


def start_background_scan(scope: str = "all", trigger: str = "manual") -> dict[str, Any]:
    norm_scope = (scope or "all").strip().lower()
    if norm_scope not in ALLOWED_SCOPES:
        raise ValueError(f"Invalid supplier scope '{scope}'. Allowed: {', '.join(ALLOWED_SCOPES)}")

    with _scan_lock:
        if _scan_state.get("running"):
            return {"ok": True, "already_running": True, "status": dict(_scan_state)}
        _scan_state["running"] = True
        _scan_state["scope"] = norm_scope
        _scan_state["trigger"] = trigger
        _scan_state["started_at"] = datetime.now(timezone.utc).isoformat()
        _scan_state["finished_at"] = None
        _scan_state["ok"] = None
        _scan_state["error"] = ""
        _write_scan_status(_scan_state)

    t = threading.Thread(
        target=_execute_scan_worker,
        args=(norm_scope, trigger),
        name=f"store-scan-{norm_scope}",
        daemon=True,
    )
    t.start()
    return {"ok": True, "started": True, "scope": norm_scope, "trigger": trigger, "status": dict(_scan_state)}


def _scheduled_daily_scan() -> None:
    try:
        start_background_scan(scope="all", trigger="scheduled")
    except Exception:
        pass


def _get_scheduler_status() -> dict[str, Any]:
    running = bool(_scheduler and _scheduler.running)
    next_run_iso = None
    if running and _scheduler is not None:
        job = _scheduler.get_job("daily_catalog_rescan")
        if job and job.next_run_time:
            next_run_iso = job.next_run_time.isoformat()
    return {
        "enabled": DAILY_SCAN_ENABLED,
        "running": running,
        "timezone": "Asia/Dhaka",
        "hour_bdt": DAILY_SCAN_HOUR_BDT,
        "minute_bdt": DAILY_SCAN_MINUTE_BDT,
        "schedule_label": f"Daily at {DAILY_SCAN_HOUR_BDT:02d}:{DAILY_SCAN_MINUTE_BDT:02d} BDT",
        "next_run_iso": next_run_iso,
        "last_scheduled_run_iso": _last_scheduled_run_iso,
    }


def _get_sqlite_telemetry() -> dict[str, Any]:
    latest_run = None
    supplier_counts: dict[str, dict[str, int]] = {}
    totals = {"unified_products": 0, "live_products": 0, "hidden_zero": 0, "out_of_stock": 0, "unified_categories": 0}
    try:
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
            if row:
                latest_run = dict(row)
                try:
                    latest_run["summary"] = json.loads(latest_run.get("summary_json") or "{}")
                except Exception:
                    latest_run["summary"] = {}

            for r in conn.execute(
                """
                SELECT supplier_id,
                       COUNT(*) AS products_count,
                       SUM(in_stock = 1) AS in_stock_count
                FROM raw_products
                GROUP BY supplier_id
                """
            ).fetchall():
                supplier_counts[r["supplier_id"]] = {
                    "products_count": int(r["products_count"] or 0),
                    "in_stock_count": int(r["in_stock_count"] or 0),
                }

            for r in conn.execute(
                "SELECT supplier_id, COUNT(*) AS cats_count FROM supplier_categories GROUP BY supplier_id"
            ).fetchall():
                supplier_counts.setdefault(r["supplier_id"], {"products_count": 0, "in_stock_count": 0})
                supplier_counts[r["supplier_id"]]["categories_count"] = int(r["cats_count"] or 0)

            p_row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(in_stock = 1 AND wholesale_price > 0 AND retail_price > 0) AS live,
                       SUM(retail_price = 0) AS hidden_zero,
                       SUM(in_stock = 0) AS oos
                FROM unified_products
                """
            ).fetchone()
            if p_row:
                totals["unified_products"] = int(p_row["total"] or 0)
                totals["live_products"] = int(p_row["live"] or 0)
                totals["hidden_zero"] = int(p_row["hidden_zero"] or 0)
                totals["out_of_stock"] = int(p_row["oos"] or 0)
            c_row = conn.execute("SELECT COUNT(*) AS c FROM unified_categories").fetchone()
            if c_row:
                totals["unified_categories"] = int(c_row["c"] or 0)
    except Exception:
        pass
    return {"latest_run": latest_run, "supplier_counts": supplier_counts, "totals": totals}


def _fetch_core_vps_telemetry() -> dict[str, Any]:
    if CORE_VPS_URL:
        try:
            with httpx.Client(timeout=2.5) as client:
                r = client.get(f"{CORE_VPS_URL}/api/core/snapshot")
                if r.status_code == 200:
                    body = r.json()
                    if isinstance(body, dict) and isinstance(body.get("data"), dict):
                        d = body["data"]
                        svcs = (d.get("services") or {}).get("services") or []
                        this_svc = next((s for s in svcs if s.get("service_id") == "ponnostack_store_agent"), None)
                        return {
                            "connected": True,
                            "core_version": d.get("version"),
                            "lan_ip": d.get("lan_ip"),
                            "vps_status": d.get("vps_status", "ONLINE"),
                            "state_code": d.get("state_code", "ACTIVE"),
                            "vps_mode": d.get("vps_mode"),
                            "lid_state": d.get("lid_state"),
                            "power": d.get("power") or {},
                            "system_health": d.get("system_health") or {},
                            "services_summary": {
                                "total_count": (d.get("services") or {}).get("total_count", len(svcs)),
                                "running_count": (d.get("services") or {}).get("running_count", 0),
                            },
                            "store_agent_service": this_svc,
                        }
        except Exception:
            pass

    # Fallback local psutil snapshot if Core-VPS is unreachable
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    bat = psutil.sensors_battery()
    return {
        "connected": False,
        "core_version": None,
        "lan_ip": None,
        "vps_status": "LOCAL_FALLBACK",
        "state_code": "ACTIVE",
        "vps_mode": None,
        "lid_state": None,
        "power": {
            "battery_percent": int(round(bat.percent)) if bat else 100,
            "ac_online": bool(bat.power_plugged) if bat else True,
        },
        "system_health": {
            "cpu_percent": round(psutil.cpu_percent(interval=None), 1),
            "ram_used_gb": round(vm.used / (1024**3), 2),
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "ram_percent": round(vm.percent, 1),
            "disk_c_free_gb": round(disk.free / (1024**3), 2),
            "disk_c_total_gb": round(disk.total / (1024**3), 2),
            "disk_c_percent": round(disk.percent, 1),
            "windows_uptime_sec": max(0, int(time.time() - psutil.boot_time())),
        },
        "services_summary": None,
        "store_agent_service": None,
    }


_heartbeat_stop = threading.Event()


def _resolve_heartbeat_url() -> str:
    explicit = os.getenv("HEARTBEAT_PUSH_URL", "").strip()
    if explicit:
        return explicit
    cat_url = (PONNOSTACK_STORE_CATALOG_PUSH_URL or "").strip()
    if cat_url.endswith("/api/sync_catalog.php") and cat_url.startswith("https://"):
        return cat_url.replace("/api/sync_catalog.php", "/api/agent_heartbeat.php")
    return ""


def _heartbeat_loop() -> None:
    """Push compact, WAF-safe Core-VPS + Store Agent telemetry to live hosting every 25s."""
    hb_url = _resolve_heartbeat_url()
    if not hb_url:
        return
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0", "Accept": "application/json"}
    if _heartbeat_stop.wait(3.0):
        return
    while not _heartbeat_stop.is_set():
        try:
            core_data = None
            try:
                r = httpx.get(f"{CORE_VPS_URL}/api/core/snapshot", timeout=4.0)
                if r.status_code == 200:
                    raw_core = (r.json() or {}).get("data") or {}
                    if isinstance(raw_core, dict) and raw_core:
                        raw_svcs = (raw_core.get("services") or {}).get("services") or []
                        clean_svcs = [
                            {
                                "service_id": s.get("service_id"),
                                "display_name": s.get("display_name"),
                                "local_port": s.get("local_port"),
                                "runtime_status": s.get("runtime_status"),
                                "health_ok": s.get("health_ok"),
                                "version": s.get("version"),
                                "ram_mb": s.get("ram_mb"),
                                "uptime_seconds": s.get("uptime_seconds"),
                                "pid": s.get("pid"),
                            }
                            for s in raw_svcs
                            if isinstance(s, dict)
                        ]
                        core_data = {
                            "version": raw_core.get("version"),
                            "lan_ip": raw_core.get("lan_ip"),
                            "vps_status": raw_core.get("vps_status"),
                            "state_code": raw_core.get("state_code"),
                            "vps_mode": raw_core.get("vps_mode"),
                            "lid_state": raw_core.get("lid_state"),
                            "power": raw_core.get("power"),
                            "system_health": raw_core.get("system_health"),
                            "services": {
                                "total_count": (raw_core.get("services") or {}).get("total_count", len(clean_svcs)),
                                "running_count": (raw_core.get("services") or {}).get("running_count", 0),
                                "services": clean_svcs,
                            },
                        }
            except Exception:
                core_data = None

            raw_agent = full_status()
            clean_agent = {
                "agent": raw_agent.get("agent"),
                "suppliers": raw_agent.get("suppliers"),
                "scheduler": raw_agent.get("scheduler"),
                "scan": raw_agent.get("scan"),
                "catalog_totals": raw_agent.get("catalog_totals"),
            }
            resp = httpx.post(hb_url, json={"core_data": core_data, "agent_data": clean_agent}, headers=hdrs, timeout=10.0)
            if resp.status_code == 200:
                cmds = (resp.json() or {}).get("pending_commands") or []
                for cmd in cmds:
                    c_name = str(cmd.get("command") or "").upper()
                    if c_name == "START_SCAN":
                        raw_p = cmd.get("payload_json") or "{}"
                        p_obj = json.loads(raw_p) if isinstance(raw_p, str) else (raw_p if isinstance(raw_p, dict) else {})
                        scope = str(p_obj.get("supplier") or "all").strip().lower()
                        if scope not in ALLOWED_SCOPES:
                            scope = "all"
                        start_background_scan(scope=scope, trigger="remote_web")
                    elif c_name == "STOP_SCAN":
                        stop_background_scan()
        except Exception:
            pass

        # Poll & auto-publish due ZelloMarket multi-photo Facebook posts (non-blocking thread)
        try:
            threading.Thread(target=poll_and_publish_due_posts, name="zellomarket-social-poll", daemon=True).start()
        except Exception:
            pass

        # Push every 5s while a scan is actively running for smooth live progress; 25s when idle
        _heartbeat_stop.wait(5.0 if _scan_state.get("running") else 25.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _scheduler
    init_db()
    # Recover stale running flag after restart
    persisted = _load_persisted_scan_status()
    if persisted.get("running"):
        persisted["running"] = False
        persisted["ok"] = False
        persisted["error"] = "Interrupted by agent restart"
        _write_scan_status(persisted)
    _scan_state.update(persisted)
    _scan_state["running"] = False

    if DAILY_SCAN_ENABLED:
        _scheduler = BackgroundScheduler(timezone="Asia/Dhaka")
        _scheduler.add_job(
            _scheduled_daily_scan,
            trigger="cron",
            hour=DAILY_SCAN_HOUR_BDT,
            minute=DAILY_SCAN_MINUTE_BDT,
            id="daily_catalog_rescan",
            replace_existing=True,
        )
        _scheduler.start()

    _heartbeat_stop.clear()
    hb_thread = threading.Thread(target=_heartbeat_loop, name="zellomarket-heartbeat", daemon=True)
    hb_thread.start()
    try:
        yield
    finally:
        _heartbeat_stop.set()
        if _scheduler and _scheduler.running:
            _scheduler.shutdown(wait=False)
            _scheduler = None


app = FastAPI(
    title="PonnoStack Store Agent",
    version=VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ScanStartRequest(BaseModel):
    supplier: str = "all"


@app.get("/health")
def health():
    proc = psutil.Process(os.getpid())
    ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    uptime_sec = max(0, int(time.time() - STARTED_AT))
    return {
        "success": True,
        "service": "ponnostack_store_agent",
        "version": VERSION,
        "port": AGENT_PORT,
        "status": "ONLINE",
        "pid": os.getpid(),
        "uptime_seconds": uptime_sec,
        "ram_mb": ram_mb,
        "suppliers_count": len(get_active_adapters()),
        "scan_running": bool(_scan_state.get("running")),
        "scheduler": _get_scheduler_status(),
        "data": {
            "service": "ponnostack_store_agent",
            "version": VERSION,
            "port": AGENT_PORT,
            "status": "ONLINE",
            "uptime_seconds": uptime_sec,
            "ram_mb": ram_mb,
            "suppliers_count": len(get_active_adapters()),
        },
    }


@app.get("/status")
def full_status():
    """Full VPS + Store Agent + Suppliers + Scheduler + Last Scan telemetry."""
    proc = psutil.Process(os.getpid())
    ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    uptime_sec = max(0, int(time.time() - STARTED_AT))
    sql_tel = _get_sqlite_telemetry()
    sup_counts = sql_tel["supplier_counts"]
    latest_summary = (sql_tel["latest_run"] or {}).get("summary") or {}
    sup_status_map: dict[str, dict[str, Any]] = {}
    for item in latest_summary.get("suppliers") or []:
        if isinstance(item, dict) and item.get("supplier_id"):
            sup_status_map[item["supplier_id"]] = item

    active_ids = {a.supplier_id for a in get_active_adapters()}
    suppliers_out = []
    for a in get_all_adapters():
        is_enabled = a.supplier_id in active_ids
        sc = sup_counts.get(a.supplier_id, {}) if is_enabled else {}
        ls = sup_status_map.get(a.supplier_id, {}) if is_enabled else {}
        suppliers_out.append(
            {
                "supplier_id": a.supplier_id,
                "supplier_name": a.supplier_name,
                "fetch_mode": a.fetch_mode,
                "enabled": is_enabled,
                "configured": bool(a.source_url),
                "source_url": a.source_url,
                "last_status": (
                    (ls.get("status") or ("OK" if sc.get("products_count", 0) > 0 else "IDLE"))
                    if is_enabled
                    else "PAUSED"
                ),
                "categories_count": sc.get("categories_count", 0),
                "products_count": sc.get("products_count", 0),
                "in_stock_count": sc.get("in_stock_count", 0),
                "error": ls.get("error") if is_enabled else None,
            }
        )

    with _scan_lock:
        scan_copy = dict(_scan_state)

    return {
        "ok": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agent": {
            "service_id": "ponnostack_store_agent",
            "display_name": "PonnoStack Store Agent",
            "version": VERSION,
            "status": "ONLINE",
            "port": AGENT_PORT,
            "pid": os.getpid(),
            "uptime_seconds": uptime_sec,
            "ram_mb": ram_mb,
            "cpu_percent": round(proc.cpu_percent(interval=None), 1),
        },
        "vps": _fetch_core_vps_telemetry(),
        "suppliers": suppliers_out,
        "scheduler": _get_scheduler_status(),
        "scan": scan_copy,
        "last_scan_run": sql_tel["latest_run"],
        "catalog_totals": sql_tel["totals"],
    }


@app.get("/suppliers")
def list_suppliers():
    active_ids = {a.supplier_id for a in get_active_adapters()}
    return {
        "suppliers": [
            {
                "supplier_id": a.supplier_id,
                "supplier_name": a.supplier_name,
                "fetch_mode": a.fetch_mode,
                "enabled": a.supplier_id in active_ids,
                "configured": bool(a.source_url),
                "source_url": a.source_url,
            }
            for a in get_all_adapters()
        ]
    }


class ProfitConfigRequest(BaseModel):
    fixed_profit_bdt: float = 150.0


@app.get("/config/profit")
def get_profit_config():
    return {"ok": True, "fixed_profit_bdt": get_fixed_profit_bdt(150.0)}


@app.post("/config/profit")
def update_profit_config(req: ProfitConfigRequest):
    if req.fixed_profit_bdt < 0 or req.fixed_profit_bdt > 100000:
        raise HTTPException(status_code=400, detail="fixed_profit_bdt must be between 0 and 100000")
    val = set_fixed_profit_bdt(req.fixed_profit_bdt)
    return {"ok": True, "fixed_profit_bdt": val, "message": f"Fixed profit updated to ৳{val:.0f}"}


@app.post("/scan/start")
def scan_start(req: ScanStartRequest | None = None, supplier: str | None = Query(default=None)):
    scope = (supplier or (req.supplier if req else "all") or "all").strip().lower()
    try:
        return start_background_scan(scope=scope, trigger="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/scan/stop")
def scan_stop():
    return stop_background_scan()


@app.get("/scan/status")
def scan_status():
    with _scan_lock:
        st = dict(_scan_state)
    sql_tel = _get_sqlite_telemetry()
    return {
        "ok": True,
        "status": st,
        "latest_run": sql_tel["latest_run"],
    }


@app.post("/sync")
def trigger_sync(
    categories_only: bool = Query(default=False),
    supplier: str | None = Query(default=None),
):
    return run_full_sync(include_products=not categories_only, supplier_filter=supplier)


@app.get("/categories")
def get_unified_categories():
    cats = list_unified_categories()
    return {"count": len(cats), "categories": cats}


@app.get("/categories/raw")
def get_raw_categories(supplier_id: str | None = Query(default=None)):
    cats = list_saved_categories(supplier_id=supplier_id)
    return {"count": len(cats), "categories": cats}


@app.get("/products")
def get_products(
    category: str | None = Query(default=None),
    supplier: str | None = Query(default=None),
    search: str | None = Query(default=None),
    in_stock_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
):
    items = list_unified_products(
        category_slug=category,
        supplier_id=supplier,
        search=search,
        in_stock_only=in_stock_only,
        limit=limit,
    )
    return {"count": len(items), "products": items}


@app.get("/social/status")
def social_poster_status():
    return {"ok": True, "social": get_social_status()}


@app.post("/social/poll")
def social_poster_poll_now():
    return poll_and_publish_due_posts()


if __name__ == "__main__":
    uvicorn.run("main:app", host=AGENT_HOST, port=AGENT_PORT, reload=False)
