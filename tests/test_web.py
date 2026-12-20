from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import Admin, Payment, Statement
from app.security import auth as sec
from app.services import settings, statement_service

from .conftest import HDFC_LINES, make_pdf


def _statement(hdfc, due_offset=10, total="1000.00"):
    st = Statement(bank_id=hdfc.id, card_id=hdfc.cards[0].id, status="imported", file_sha256="x" + str(due_offset),
                   statement_date=date.today(), due_date=date.today() + timedelta(days=due_offset),
                   total_due=Decimal(total), min_due=Decimal("50.00"))
    db.session.add(st)
    db.session.commit()
    return st


def test_first_run_redirects_to_setup(client):
    r = client.get("/")
    assert r.status_code == 302 and "/setup" in r.headers["Location"]
    for step in (1, 2, 3, 4, 5, 6, 7):
        assert client.get(f"/setup/{step}", follow_redirects=True).status_code == 200


def test_setup_wizard_end_to_end(client):
    client.post("/settings/gmail", data={"email": "me@example.com", "client_id": "cid", "client_secret": "csecret"})
    assert settings.get("gmail_client_id") == "cid"
    assert "csecret" not in settings.get("gmail_client_secret")  # stored encrypted
    client.post("/settings/banks/new", data={"name": "HDFC Bank", "parser_code": "hdfc", "password_mode": "fixed",
                                             "password": "pw", "enabled": "on", "sender_rules": "hdfcbank.net"})
    r = client.post("/settings/security", data={"username": "owner", "password": "weak", "confirm": "weak"})
    assert Admin.query.count() == 0  # weak password rejected
    client.post("/settings/security", data={"username": "owner", "password": "Str0ng!Passw0rd#",
                                            "confirm": "Str0ng!Passw0rd#", "timeout": "30"})
    assert Admin.query.count() == 1
    assert "Str0ng" not in Admin.query.first().password_hash
    r = client.post("/setup/finish")
    assert r.status_code == 302 and settings.get_bool("setup_complete")
    assert client.get("/").status_code == 200
    # setup can be rerun later from settings without losing data
    assert client.get("/settings/banks").status_code == 200


def test_login_logout_and_rate_limit(client, admin):
    assert client.get("/").status_code == 302
    for _ in range(5):
        assert client.post("/login", data={"username": "owner", "password": "bad"}).status_code == 200
    assert client.post("/login", data={"username": "owner", "password": "Str0ng!Passw0rd#"}).status_code == 429
    sec.reset_rate_limits()
    r = client.post("/login", data={"username": "owner", "password": "Str0ng!Passw0rd#"})
    assert r.status_code == 302 and client.get("/").status_code == 200
    client.post("/logout")
    assert client.get("/").status_code == 302


def test_open_redirect_blocked(app, client, admin):
    r = client.post("/login?next=https://evil.example", data={"username": "owner", "password": "Str0ng!Passw0rd#"})
    assert r.headers["Location"] == "/"
    with app.test_request_context():
        assert sec.safe_next("//evil.com", "/") == "/" and sec.safe_next("/ok", "/") == "/ok"
        assert sec.safe_next("/\\evil.com", "/") == "/"


def test_csrf_enforced(app, admin):
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    with c.session_transaction() as s:
        s["uid"] = admin.id
    assert c.post("/sync/run").status_code == 400


def test_security_headers(logged):
    r = logged.get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["X-Frame-Options"]


def test_dashboard_stats_and_status(logged, hdfc):
    _statement(hdfc, due_offset=3)
    _statement(hdfc, due_offset=-2, total="500.00")
    html = logged.get("/?period=all").get_data(as_text=True)
    assert "₹1,500.00" in html and "Overdue" in html and "Due soon" in html


def test_payment_tracking_partial_full_unpay(logged, hdfc):
    st = _statement(hdfc)
    logged.post(f"/statements/{st.id}/pay", data={"amount": "400", "paid_on": date.today().isoformat(), "reference": "UPI1"})
    assert st.display_status == "partial" and st.balance == Decimal("600.00")
    logged.post(f"/statements/{st.id}/pay", data={"amount": "600"})
    assert st.display_status == "paid" and st.balance == 0
    logged.post(f"/statements/{st.id}/unpay")
    assert st.display_status in ("pending", "due_soon") and Payment.query.count() == 2  # history kept
    logged.post(f"/statements/{st.id}/pay", data={"amount": "-5"})
    assert Payment.query.count() == 2


def test_new_statement_never_auto_marks_paid(hdfc):
    out = statement_service.process_pdf(make_pdf(HDFC_LINES, "RAHU0102"), "a.pdf", sender="x@hdfcbank.net", subject="statement")
    assert out.statement.paid_amount == 0 and out.statement.display_status != "paid"


def test_review_queue_edit_and_approve(logged, hdfc):
    st = Statement(status="review", review_reason="Unknown card", file_sha256="r1")
    db.session.add(st)
    db.session.commit()
    assert "Unknown card" in logged.get("/review").get_data(as_text=True)
    logged.post(f"/statements/{st.id}/edit", data={"action": "approve", "bank_id": hdfc.id})
    assert st.status == "review"  # missing card/amount blocks approval
    logged.post(f"/statements/{st.id}/edit", data={"action": "approve", "bank_id": hdfc.id, "card_id": hdfc.cards[0].id,
                                                    "total_due": "250.00", "min_due": "20", "due_date": "2030-01-01"})
    assert st.status == "imported" and st.manually_edited and st.total_due == Decimal("250.00")


def test_delete_and_audit(logged, hdfc):
    from app.models import AuditLog
    st = _statement(hdfc)
    logged.post(f"/statements/{st.id}/delete")
    assert Statement.query.count() == 0 and AuditLog.query.filter_by(action="delete").count() == 1


def test_reports_and_exports(logged, hdfc):
    out = statement_service.process_pdf(make_pdf(HDFC_LINES, "RAHU0102"), "a.pdf", sender="x@hdfcbank.net", subject="statement")
    assert out.result == "imported"
    d = logged.get("/reports/data").get_json()
    assert d["monthly_bills"] == [12345.67] and "Fuel" in d["category"]["labels"]
    assert logged.get("/reports/data?category=Fuel").get_json()["category"]["labels"] == ["Fuel"]
    assert logged.get("/reports/export.csv").data.startswith(b"date,bank")
    assert logged.get("/reports/export.pdf").data.startswith(b"%PDF")
    assert logged.get("/reports").status_code == 200


def test_card_form_rejects_full_card_number(logged, hdfc):
    logged.post("/settings/cards/new", data={"bank_id": hdfc.id, "display_name": "X", "last4": "4111111111111111"})
    from app.models import Card
    assert Card.query.count() == 1


def test_all_pages_render(logged, hdfc):
    st = _statement(hdfc)
    for url in ["/", "/statements", f"/statements/{st.id}", "/review", "/reports", f"/settings/banks/{hdfc.id}/edit",
                f"/settings/banks/{hdfc.id}/test", "/settings/banks/new", "/settings/cards/new"] + \
               [f"/settings/{s}" for s in ("general", "gmail", "banks", "cards", "passwords", "sync", "database",
                                          "security", "backup", "notifications", "logs", "about")]:
        assert logged.get(url).status_code == 200, url
    assert logged.get("/settings/nope").status_code == 404


def test_subpath_and_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("CCD_URL_PREFIX", "/card")
    monkeypatch.setenv("CCD_BEHIND_PROXY", "1")
    from app import create_app
    a = create_app({"TESTING": True, "INSTANCE_DIR": str(tmp_path / "i"), "WTF_CSRF_ENABLED": False,
                    "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 's.db'}", "START_SCHEDULER": False})
    c = a.test_client()
    with a.app_context():
        a_ = Admin(username="owner", password_hash=sec.hash_password("Str0ng!Passw0rd#"))
        db.session.add(a_)
        settings.set_("setup_complete", "1")
        db.session.commit()
    # works whether or not Apache strips the prefix
    for path in ("/card/login", "/login"):
        r = c.get(path, headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "website.in"})
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and 'href="/card/static/css/app.css"' in html, path
    r = c.get("/card/statements")
    assert r.headers["Location"].startswith("/card/login?next=/statements")
    r = c.post("/card/login?next=/statements", data={"username": "owner", "password": "Str0ng!Passw0rd#"})
    assert r.headers["Location"] == "/card/statements"
    assert "Path=/card" in r.headers["Set-Cookie"]
    html = c.get("/card/").get_data(as_text=True)
    assert 'data-url="/card/sync/status"' in html and 'action="/card/sync/run"' in html


def test_proxy_forwarded_ip_cannot_fake_localhost_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("CCD_BEHIND_PROXY", "1")
    from app import create_app
    a = create_app({"TESTING": True, "INSTANCE_DIR": str(tmp_path / "i"), "WTF_CSRF_ENABLED": False,
                    "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 's.db'}", "START_SCHEDULER": False})
    c = a.test_client()
    r = c.get("/setup", headers={"X-Forwarded-For": "203.0.113.9"}, environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert r.status_code == 302 and "/setup/token" in r.headers["Location"]  # real client is remote -> token needed


def test_dashboard_card_link_is_contained_in_its_tile():
    """The tile uses Bootstrap's stretched-link. Without a positioned parent, the link's clickable
    area covers the whole page, so clicking anywhere on the dashboard opens a statement."""
    import re
    from pathlib import Path
    css = (Path(__file__).parent.parent / "app" / "static" / "css" / "app.css").read_text()
    rule = re.search(r"\.cardtile\{([^}]*)\}", css).group(1)
    assert "position:relative" in rule.replace(" ", "")


def test_imported_statement_can_be_re_extracted(logged, hdfc):
    st = _statement(hdfc)
    html = logged.get(f"/statements/{st.id}").get_data(as_text=True)
    assert "Re-extract" in html
    r = logged.post(f"/statements/{st.id}/retry")
    assert r.status_code == 302
