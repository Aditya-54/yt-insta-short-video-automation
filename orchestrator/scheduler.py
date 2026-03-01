"""
Scheduler — APScheduler jobs for 4-hour shuffle and 24-hour strategy update.

Runs inside the FastAPI process lifecycle.
Uses BackgroundScheduler (thread-based, no extra process).
"""
import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.date import DateTrigger
from datetime import datetime, timedelta
from config import get_settings

logger = logging.getLogger("scheduler")

_scheduler: BackgroundScheduler = None


def start_scheduler(orchestrator):
    """Initialize and start the scheduler with both recurring jobs."""
    global _scheduler
    settings = get_settings()

    _scheduler = BackgroundScheduler(
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300}
    )

    _scheduler.add_job(
        orchestrator.fill_and_process_queue,
        trigger=IntervalTrigger(minutes=max(1, settings.queue_interval_minutes)),
        id="queue_worker",
        name="Queue Fill & Process",
        replace_existing=True,
    )

    _scheduler.add_job(
        orchestrator.fill_and_process_queue,
        trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=30)),
        id="queue_startup",
        name="Queue Startup",
        replace_existing=True,
    )

    _scheduler.add_job(
        orchestrator.execute_strategy_update,
        trigger=IntervalTrigger(hours=settings.strategy_interval_hours),
        id="strategy_24h",
        name="24-Hour Strategy Update",
        replace_existing=True,
    )

    _scheduler.start()
    logger.info(
        f"Scheduler started: queue every {settings.queue_interval_minutes}m, "
        f"strategy every {settings.strategy_interval_hours}h"
    )


def stop_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def get_scheduler_jobs() -> list:
    if not _scheduler:
        return []
    return [
        {
            "id": job.id,
            "name": job.name,
            "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
        }
        for job in _scheduler.get_jobs()
    ]
