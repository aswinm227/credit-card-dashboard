from app.integrations import gmail
from app.models import ProcessedAttachment, Statement, SyncLog
from app.services import settings, sync_service

from .conftest import HDFC_LINES, make_pdf


class FakeGmail:
    def __init__(self, pdf, fail_auth=False):
        self.pdf, self.fail_auth, self.downloads = pdf, fail_auth, 0

    def search(self, q, limit):
        if self.fail_auth:
            raise gmail.GmailAuthError("Saved Gmail login expired. Reconnect Gmail.")
        return ["m1", "m2"]

    def get_message(self, mid):
        return {"id": mid, "sender": "HDFC <alerts@hdfcbank.net>", "subject": "Credit card statement",
                "attachments": [{"key": f"{mid}:1:s.pdf", "attachment_id": "a", "filename": "s.pdf", "mime": "application/pdf"},
                                {"key": f"{mid}:2:logo.png", "attachment_id": "b", "filename": "logo.png", "mime": "image/png"}]}

    def get_attachment(self, mid, aid):
        self.downloads += 1
        return self.pdf


def test_sync_imports_once_and_skips_non_pdf(hdfc):
    fake = FakeGmail(make_pdf(HDFC_LINES, "RAHU0102"))
    run = sync_service.run_sync("manual", client=fake)
    assert run.status == "success" and run.emails_checked == 2
    assert run.imported == 1 and Statement.query.count() == 1  # same PDF in 2 mails = 1 statement
    assert ProcessedAttachment.query.count() == 2 and fake.downloads == 2
    run2 = sync_service.run_sync("manual", client=fake)
    assert fake.downloads == 2 and run2.imported == 0  # attachments never re-downloaded


def test_expired_token_marks_run_failed_cleanly(hdfc):
    run = sync_service.run_sync("auto", client=FakeGmail(b"", fail_auth=True))
    assert run.status == "failed" and "Reconnect" in run.message
    assert SyncLog.query.count() == 1


def test_overlapping_sync_prevented(app):
    assert sync_service._lock.acquire(blocking=False)
    try:
        assert sync_service.run_sync("manual", client=FakeGmail(b"")) is None
    finally:
        sync_service._lock.release()


def test_query_includes_date_window(app):
    q = sync_service.build_query()
    assert "after:" in q and settings.get("gmail_query") in q


def test_gmail_not_connected_raises(app):
    import pytest
    with pytest.raises(gmail.GmailAuthError):
        gmail.load_credentials()


def test_manual_date_filter_in_query_is_respected(app):
    settings.set_("gmail_query", "has:attachment filename:pdf after:2026/01/01 before:2026/07/01")
    assert sync_service.build_query() == "has:attachment filename:pdf after:2026/01/01 before:2026/07/01"
    settings.set_("gmail_query", "has:attachment newer_than:200d")
    assert sync_service.build_query() == "has:attachment newer_than:200d"


def test_before_only_still_gets_the_automatic_lower_bound(app):
    settings.set_("gmail_query", "has:attachment before:2026/07/01")
    q = sync_service.build_query()
    assert q.startswith("has:attachment before:2026/07/01 after:")


def test_words_containing_after_are_not_mistaken_for_the_operator(app):
    settings.set_("gmail_query", "subject:thereafter: statement")
    assert " after:" in sync_service.build_query()
