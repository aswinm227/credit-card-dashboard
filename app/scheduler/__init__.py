import logging

from apscheduler.schedulers.background import BackgroundScheduler

log = logging.getLogger(__name__)
scheduler = BackgroundScheduler(daemon=True, job_defaults={"coalesce": True, "max_instances": 1})


def start(app) -> None:
    from sqlalchemy.exc import OperationalError

    if not scheduler.running:
        scheduler.start()
    with app.app_context():
        try:
            reschedule(app)
        except OperationalError:
            log.warning("Database not initialised yet; scheduler jobs will be set up after setup")


def reschedule(app) -> None:
    """Apply current settings; called at startup and whenever settings change."""
    from ..services import backup_service, settings, sync_service

    if not scheduler.running:
        return
    for jid in ("gmail_sync", "auto_backup"):
        if scheduler.get_job(jid):
            scheduler.remove_job(jid)
    if settings.get_bool("sync_enabled"):
        minutes = max(5, settings.get_int("sync_interval_minutes"))
        scheduler.add_job(sync_service.scheduled_sync, "interval", minutes=minutes, args=[app], id="gmail_sync")
    if settings.get_bool("auto_backup"):
        hours = max(1, settings.get_int("backup_interval_hours"))
        scheduler.add_job(backup_service.scheduled_backup, "interval", hours=hours, args=[app], id="auto_backup")


def next_run(job_id: str):
    job = scheduler.get_job(job_id) if scheduler.running else None
    return job.next_run_time if job else None
