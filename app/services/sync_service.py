import logging
import re
import threading
from datetime import timedelta

from ..extensions import db
from ..integrations import gmail
from ..models import ProcessedAttachment, SyncLog, utcnow
from . import settings, statement_service

log = logging.getLogger(__name__)
_lock = threading.Lock()


# A lower date bound typed into the Gmail query by the user. When present, the automatic
# "after:" filter is not added, so the user controls exactly how far back a sync looks.
_MANUAL_LOWER_BOUND = re.compile(r"(?<!\w)(?:after|newer_than|newer):", re.I)


def build_query() -> str:
    base = settings.get("gmail_query")
    if _MANUAL_LOWER_BOUND.search(base):
        return base
    last_ok = settings.get("last_sync_ok")
    from datetime import datetime

    if last_ok:
        since = datetime.fromisoformat(last_ok) - timedelta(days=2)  # overlap; duplicates are skipped
    else:
        since = utcnow() - timedelta(days=settings.get_int("initial_scan_days"))
    return f"{base} after:{since:%Y/%m/%d}"


def is_running() -> bool:
    return _lock.locked()


def run_sync(trigger: str = "manual", client=None) -> SyncLog | None:
    """Runs one sync. Returns None if another sync is already running."""
    if not _lock.acquire(blocking=False):
        return None
    run = SyncLog(trigger=trigger)
    db.session.add(run)
    db.session.commit()
    try:
        client = client or gmail.GmailClient()
        ids = client.search(build_query(), settings.get_int("max_emails"))
        run.emails_checked = len(ids)
        for mid in ids:
            try:
                _process_message(client, mid, run)
            except gmail.GmailAuthError:
                raise
            except Exception:  # noqa: BLE001 - one bad email must not stop the run
                log.exception("Failed processing message")
                run.failed += 1
                db.session.rollback()
        run.status = "partial" if run.failed else "success"
        if not run.failed:
            settings.set_("last_sync_ok", utcnow().isoformat())
        run.message = f"{run.imported} imported, {run.review} need review, {run.failed} failed"
    except gmail.GmailAuthError as exc:
        db.session.rollback()
        run.status, run.message = "failed", str(exc)[:500]
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("Sync failed")
        run.status, run.message = "failed", "Sync failed. See the application log for details."
    finally:
        run.finished_at = utcnow()
        db.session.add(run)
        db.session.commit()
        _lock.release()
    return run


def _process_message(client, mid: str, run: SyncLog) -> None:
    msg = client.get_message(mid)
    pdf_only = settings.get_bool("pdf_only")
    for att in msg["attachments"]:
        is_pdf = att["filename"].lower().endswith(".pdf") or att["mime"] == "application/pdf"
        if pdf_only and not is_pdf:
            continue
        if ProcessedAttachment.query.filter_by(key=att["key"]).first():
            continue
        bank = statement_service.identify_bank(msg["sender"], msg["subject"], att["filename"])
        data = client.get_attachment(mid, att["attachment_id"])
        out = statement_service.process_pdf(
            data, att["filename"], sender=msg["sender"], subject=msg["subject"], message_id=mid, bank=bank)
        db.session.add(ProcessedAttachment(
            key=att["key"], result=out.result, statement_id=out.statement.id if out.statement else None))
        db.session.commit()
        if out.result == "imported":
            run.imported += 1
        elif out.result == "review":
            run.review += 1


def scheduled_sync(app) -> None:
    with app.app_context():
        if settings.get_bool("sync_enabled") and settings.get_bool("setup_complete"):
            run_sync("auto")


def test_search() -> dict:
    client = gmail.GmailClient()
    ids = client.search(build_query(), min(settings.get_int("max_emails"), 25))
    sample = []
    for mid in ids[:5]:
        m = client.get_message(mid)
        sample.append({"sender": m["sender"][:80], "subject": m["subject"][:100],
                       "pdfs": sum(a["filename"].lower().endswith(".pdf") for a in m["attachments"])})
    return {"count": len(ids), "sample": sample, "query": build_query()}


__all__ = ["run_sync", "scheduled_sync", "is_running", "test_search"]
