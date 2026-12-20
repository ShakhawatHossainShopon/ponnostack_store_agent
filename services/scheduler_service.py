"""Scheduled 10:00 AM & 10:00 PM BDT sync service (Core-VPS compatible)."""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from core.config import SCHEDULE_MORNING, SCHEDULE_NIGHT, TIMEZONE
from services.pipeline_service import run_sync_pipeline

_scheduler: BackgroundScheduler | None = None


def _parse_hhmm(value: str, default_h: int, default_m: int) -> tuple[int, int]:
    try:
        h, m = value.strip().split(":")
        return int(h), int(m)
    except Exception:
        return default_h, default_m


def start_scheduler() -> BackgroundScheduler:
    """Start APScheduler with morning and night BD sync jobs."""
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler

    scheduler = BackgroundScheduler(timezone=TIMEZONE)
    mh, mm = _parse_hhmm(SCHEDULE_MORNING, 10, 0)
    nh, nm = _parse_hhmm(SCHEDULE_NIGHT, 22, 0)

    scheduler.add_job(
        run_sync_pipeline,
        trigger=CronTrigger(hour=mh, minute=mm, timezone=TIMEZONE),
        kwargs={"trigger_type": "SCHEDULED_10AM"},
        id="sync_morning",
        replace_existing=True,
    )
    scheduler.add_job(
        run_sync_pipeline,
        trigger=CronTrigger(hour=nh, minute=nm, timezone=TIMEZONE),
        kwargs={"trigger_type": "SCHEDULED_10PM"},
        id="sync_night",
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    """Gracefully shut down APScheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
