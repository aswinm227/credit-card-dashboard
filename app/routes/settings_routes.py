import json
import re
import sqlite3
import tempfile
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

from ..extensions import db
from ..integrations import gmail
from ..models import Admin, AuditLog, BankProfile, Card, Statement, SyncLog
from ..parsers import PARSERS, detect_parser, get_parser
from ..security import auth as sec
from ..security import crypto
from ..services import backup_service, categorizer, passwords, pdf_service, settings, sync_service
from ..services.util import audit, backup_dir, parse_json, storage_dir

bp = Blueprint("settings", __name__, url_prefix="/settings")
SECTIONS = [("general", "General"), ("gmail", "Gmail"), ("banks", "Bank profiles"), ("cards", "Credit cards"),
            ("passwords", "PDF password rules"), ("sync", "Synchronization"), ("database", "Database"),
            ("security", "Security"), ("backup", "Backup & restore"), ("notifications", "Notifications"),
            ("logs", "Logs"), ("about", "About")]
PRESETS = [("HDFC Bank", "hdfc", "hdfcbank.net,hdfcbank.com", "statement"), ("ICICI Bank", "icici", "icicibank.com", "statement"),
           ("SBI Card", "sbi", "sbicard.com", "statement"), ("Axis Bank", "axis", "axisbank.com", "statement"),
           ("Kotak Mahindra Bank", "kotak", "kotak.com", "statement"), ("IDFC FIRST Bank", "idfc", "idfcfirstbank.com", "statement"),
           ("IndusInd Bank", "indusind", "indusind.com", "statement"), ("American Express", "amex", "americanexpress.com", "statement"),
           ("HSBC", "hsbc", "hsbc.co.in", "statement"), ("RBL Bank", "rbl", "rblbank.com", "statement"),
           ("Other / Custom Bank", "generic", "", "statement")]


def _next(default: str) -> str:
    return sec.safe_next(request.form.get("next") or request.args.get("next"), default)


def render_section(section: str, wizard: int = 0):
    from .auth import WIZARD

    ctx = dict(section=section, wizard=wizard, steps=WIZARD, step=wizard, sections=SECTIONS,
               layout="setup/wizard_layout.html" if wizard else "settings/layout.html")
    fn = globals().get(f"_ctx_{section}")
    if fn:
        ctx.update(fn())
    return render_template(f"settings/{section}.html", **ctx)


@bp.route("/")
def index():
    return redirect(url_for("settings.section", name="general"))


@bp.route("/<name>")
def section(name: str):
    if name not in dict(SECTIONS):
        abort(404)
    return render_section(name)


# ------------------------------------------------------------------ general / notifications
def _ctx_general():
    rules = categorizer.rules()
    return {"rules_text": "\n".join(f"{k}: {', '.join(v)}" for k, v in rules.items()),
            "ocr": settings.get_bool("ocr_enabled")}


@bp.post("/general")
def save_general():
    rules = {}
    for line in request.form.get("rules", "").splitlines():
        if ":" in line:
            cat, words = line.split(":", 1)
            ws = [w.strip().lower() for w in words.split(",") if w.strip()]
            if cat.strip() and cat.strip() != "Other":
                rules[cat.strip()[:40]] = ws
    if rules:
        settings.set_json("categories", rules)
    settings.set_("ocr_enabled", "1" if request.form.get("ocr_enabled") else "0")
    flash("General settings saved.", "success")
    return redirect(_next(url_for("settings.section", name="general")))


@bp.post("/notifications")
def save_notifications():
    settings.set_("reminder_days", max(1, min(request.form.get("reminder_days", 7, type=int), 30)))
    flash("Notification settings saved.", "success")
    return redirect(url_for("settings.section", name="notifications"))


# ------------------------------------------------------------------ gmail
def _ctx_gmail():
    return {"connected": gmail.is_connected(), "email": settings.get("gmail_email"),
            "client_id": settings.get("gmail_client_id"),
            "has_secret": bool(settings.get("gmail_client_secret")),
            "redirect_uri": url_for("settings.gmail_callback", _external=True)}


@bp.post("/gmail")
def save_gmail():
    settings.set_("gmail_email", request.form.get("email", "").strip()[:200])
    settings.set_("gmail_client_id", request.form.get("client_id", "").strip()[:300])
    secret = request.form.get("client_secret", "").strip()
    if secret:
        settings.set_secret("gmail_client_secret", secret)
    flash("Gmail settings saved.", "success")
    return redirect(_next(url_for("settings.section", name="gmail")))


@bp.post("/gmail/connect")
def gmail_connect():
    session["oauth_next"] = _next(url_for("settings.section", name="gmail"))
    try:
        flow = gmail.build_flow(url_for("settings.gmail_callback", _external=True))
    except gmail.GmailAuthError as exc:
        flash(str(exc), "danger")
        return redirect(session["oauth_next"])
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="false",
                                        login_hint=settings.get("gmail_email") or None)
    session["oauth_state"], session["oauth_verifier"] = state, flow.code_verifier
    return redirect(url)


@bp.get("/gmail/callback")
def gmail_callback():
    nxt = session.pop("oauth_next", url_for("settings.section", name="gmail"))
    if request.args.get("error") or request.args.get("state") != session.pop("oauth_state", None):
        flash("Google sign-in was cancelled or could not be verified. Try connecting again.", "danger")
        return redirect(nxt)
    try:
        flow = gmail.build_flow(url_for("settings.gmail_callback", _external=True))
        flow.code_verifier = session.pop("oauth_verifier", None)
        flow.fetch_token(code=request.args.get("code"))
        gmail.save_credentials(flow.credentials)
        email = gmail.GmailClient(flow.credentials).profile_email()
        settings.set_("gmail_email", email)
        flash(f"Connected to {email}.", "success")
    except Exception:  # noqa: BLE001
        current_app.logger.exception("OAuth callback failed")
        flash("Could not complete the Google connection. Check the client ID, secret and redirect URI.", "danger")
    return redirect(nxt)


@bp.post("/gmail/test")
def gmail_test():
    try:
        email = gmail.GmailClient().profile_email()
        flash(f"Connection works. Signed in as {email}.", "success")
    except gmail.GmailAuthError as exc:
        flash(str(exc), "danger")
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Gmail test failed")
        flash("Could not reach Gmail. Check your internet connection and try reconnecting.", "danger")
    return redirect(_next(url_for("settings.section", name="gmail")))


@bp.post("/gmail/disconnect")
def gmail_disconnect():
    gmail.disconnect()
    flash("Gmail disconnected. The saved token was deleted.", "success")
    return redirect(_next(url_for("settings.section", name="gmail")))


# ------------------------------------------------------------------ banks
def _ctx_banks():
    return {"banks": BankProfile.query.order_by(BankProfile.name).all()}


def _bank_from_form(b: BankProfile) -> None:
    f = request.form
    b.name = f.get("name", "").strip()[:80] or b.name or "Bank"
    b.parser_code = f.get("parser_code") if f.get("parser_code") in PARSERS else "generic"
    b.sender_rules = f.get("sender_rules", "").strip()[:500]
    b.subject_keywords = f.get("subject_keywords", "").strip()[:500]
    b.filename_patterns = f.get("filename_patterns", "").strip()[:500]
    b.password_mode = f.get("password_mode") if f.get("password_mode") in ("none", "fixed", "template") else "none"
    b.password_template = f.get("password_template", "").strip()[:200]
    b.enabled = bool(f.get("enabled"))
    if f.get("password"):
        b.password_enc = crypto.encrypt(f["password"])
    vars_ = {k: f.get(f"var_{k}", "").strip() for k in ("name", "dob", "pan", "mobile")}
    if any(vars_.values()):
        b.password_vars_enc = crypto.encrypt(json.dumps(vars_))
    cfg = f.get("parser_config", "").strip()
    if cfg and parse_json(cfg) is None:
        raise ValueError("Parser configuration must be valid JSON")
    if cfg:
        for labels in parse_json(cfg, {}).values():
            for rx in labels:
                re.compile(rx)  # reject invalid regexes early
    b.parser_config = cfg


@bp.route("/banks/new", methods=["GET", "POST"])
@bp.route("/banks/<int:bid>/edit", methods=["GET", "POST"])
def bank_form(bid: int | None = None):
    b = db.get_or_404(BankProfile, bid) if bid else None
    if request.method == "POST":
        b = b or BankProfile()
        try:
            _bank_from_form(b)
        except (ValueError, re.error) as exc:
            flash(f"Could not save: {exc}", "danger")
            return redirect(request.url)
        db.session.add(b)
        db.session.commit()
        flash("Bank profile saved.", "success")
        return redirect(_next(url_for("settings.section", name="banks")))
    existing = {k: v for k, v in passwords.get_vars(b).items()} if b else {}
    return render_template("settings/bank_form.html", b=b, presets=PRESETS, parsers=PARSERS, vars=existing,
                           help=passwords.HELP, next=request.args.get("next", ""))


@bp.post("/banks/<int:bid>/delete")
def bank_delete(bid: int):
    b = db.get_or_404(BankProfile, bid)
    if Statement.query.filter_by(bank_id=bid).first():
        flash("This bank has imported statements. Disable it instead of deleting.", "warning")
    else:
        db.session.delete(b)
        db.session.commit()
        flash("Bank profile deleted.", "success")
    return redirect(_next(url_for("settings.section", name="banks")))


@bp.route("/banks/<int:bid>/test", methods=["GET", "POST"])
def bank_test(bid: int):
    b = db.get_or_404(BankProfile, bid)
    result = None
    if request.method == "POST":
        up = request.files.get("pdf")
        data = up.read(current_app.config["MAX_PDF_BYTES"] + 1) if up else b""
        try:
            pdf_service.validate_pdf(data, current_app.config["MAX_PDF_BYTES"])
            cands = passwords.candidates(b, [c.last4 for c in b.cards])
            plain = pdf_service.decrypt(data, cands) if pdf_service.is_encrypted(data) else data
            if plain is None:
                result = {"error": "The configured password rule did not unlock this PDF."}
            else:
                text, _ = pdf_service.extract_text(plain, settings.get_bool("ocr_enabled"))
                cls = get_parser(b.parser_code) if b.parser_code != "generic" else detect_parser(text)
                r = cls(parse_json(b.parser_config, {})).parse(text)
                result = {"unlocked": pdf_service.is_encrypted(data), "parser": cls.bank_name, "fields": r.fields,
                          "confidence": r.confidence, "problems": r.problems, "txn_count": len(r.transactions)}
        except pdf_service.PdfError as exc:
            result = {"error": str(exc)}
    return render_template("settings/bank_test.html", b=b, result=result)


# ------------------------------------------------------------------ cards
def _ctx_cards():
    return {"cards": Card.query.all(), "banks": BankProfile.query.all()}


@bp.route("/cards/new", methods=["GET", "POST"])
@bp.route("/cards/<int:cid>/edit", methods=["GET", "POST"])
def card_form(cid: int | None = None):
    c = db.get_or_404(Card, cid) if cid else None
    banks = BankProfile.query.order_by(BankProfile.name).all()
    if request.method == "POST":
        f = request.form
        last4 = f.get("last4", "").strip()
        if not re.fullmatch(r"\d{4}", last4):
            flash("Enter exactly the last four digits. Never enter the full card number.", "danger")
            return redirect(request.url)
        c = c or Card()
        c.bank_id = f.get("bank_id", type=int)
        if not db.session.get(BankProfile, c.bank_id or 0):
            flash("Choose a bank first. Add one in the bank profiles section.", "danger")
            return redirect(request.url)
        c.display_name = f.get("display_name", "").strip()[:80] or "Card"
        c.holder_name = f.get("holder_name", "").strip()[:80]
        c.last4, c.card_type = last4, f.get("card_type", "").strip()[:30]
        c.email_rule = f.get("email_rule", "").strip()[:200]
        c.active = bool(f.get("active"))
        db.session.add(c)
        db.session.commit()
        flash("Card saved.", "success")
        return redirect(_next(url_for("settings.section", name="cards")))
    return render_template("settings/card_form.html", c=c, banks=banks, next=request.args.get("next", ""))


@bp.post("/cards/<int:cid>/delete")
def card_delete(cid: int):
    c = db.get_or_404(Card, cid)
    if c.statements:
        flash("This card has statements. Mark it inactive instead of deleting.", "warning")
    else:
        db.session.delete(c)
        db.session.commit()
        flash("Card deleted.", "success")
    return redirect(_next(url_for("settings.section", name="cards")))


# ------------------------------------------------------------------ passwords (overview)
def _ctx_passwords():
    return {"banks": BankProfile.query.all(), "help": passwords.HELP}


# ------------------------------------------------------------------ sync
def _ctx_sync():
    from .. import scheduler
    last = SyncLog.query.order_by(SyncLog.id.desc()).first()
    return {"s": {k: settings.get(k) for k in settings.DEFAULTS}, "query_preview": sync_service.build_query(),
            "last": last, "next_sync": scheduler.next_run("gmail_sync"), "running": sync_service.is_running()}


@bp.post("/sync")
def save_sync():
    f = request.form
    settings.set_("sync_enabled", "1" if f.get("sync_enabled") else "0")
    settings.set_("sync_interval_minutes", max(5, min(f.get("interval", 60, type=int), 1440)))
    settings.set_("gmail_query", f.get("gmail_query", "").strip()[:500] or settings.DEFAULTS["gmail_query"])
    settings.set_("initial_scan_days", max(1, min(f.get("initial_scan_days", 90, type=int), 3650)))
    settings.set_("max_emails", max(1, min(f.get("max_emails", 50, type=int), 500)))
    settings.set_("pdf_only", "1" if f.get("pdf_only") else "0")
    from .. import scheduler
    scheduler.reschedule(current_app._get_current_object())
    flash("Synchronization settings saved and applied.", "success")
    return redirect(_next(url_for("settings.section", name="sync")))


@bp.post("/sync/test-search")
def sync_test_search():
    try:
        r = sync_service.test_search()
        lines = "; ".join(f"{m['subject'][:50]} ({m['pdfs']} PDF)" for m in r["sample"]) or "no sample"
        flash(f"Search found {r['count']} email(s). First results: {lines}", "info")
    except gmail.GmailAuthError as exc:
        flash(str(exc), "danger")
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Test search failed")
        flash("The Gmail search failed. Check the query and your connection.", "danger")
    return redirect(_next(url_for("settings.section", name="sync")))


# ------------------------------------------------------------------ database
def _ctx_database():
    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    path = Path(uri.replace("sqlite:///", "", 1)) if uri.startswith("sqlite") else None
    return {"db_path": str(path) if path else "external database",
            "db_size": path.stat().st_size if path and path.exists() else 0,
            "counts": {"Statements": Statement.query.count(), "Cards": Card.query.count(),
                       "Banks": BankProfile.query.count()}}


@bp.post("/database/check")
def database_check():
    row = db.session.execute(db.text("PRAGMA integrity_check")).scalar()
    flash(f"Integrity check: {row}", "success" if row == "ok" else "danger")
    return redirect(url_for("settings.section", name="database"))


# ------------------------------------------------------------------ security
def _ctx_security():
    a = Admin.query.first()
    return {"admin": a, "key": crypto.key_status(), "fingerprint": crypto.key_fingerprint(),
            "timeout": settings.get_int("session_timeout_minutes"), "storage": str(storage_dir()),
            "backups": str(backup_dir()), "custom_storage": settings.get("storage_dir"),
            "custom_backup": settings.get("backup_dir")}


@bp.post("/security")
def save_security():
    f = request.form
    a = Admin.query.first()
    pw, confirm = f.get("password", ""), f.get("confirm", "")
    username = f.get("username", "").strip()
    if a is None or pw:
        probs = sec.password_problems(pw)
        if pw != confirm:
            flash("The two passwords do not match.", "danger")
            return redirect(_next(url_for("settings.section", name="security")))
        if probs:
            flash("Password needs " + ", ".join(probs) + ".", "danger")
            return redirect(_next(url_for("settings.section", name="security")))
        if not re.fullmatch(r"[A-Za-z0-9_.@-]{3,40}", username):
            flash("Username must be 3-40 letters, digits or . _ @ -", "danger")
            return redirect(_next(url_for("settings.section", name="security")))
        if a is None:
            a = Admin(username=username, password_hash=sec.hash_password(pw))
            db.session.add(a)
            db.session.commit()
            session.clear()
            session["uid"] = a.id
        else:
            if not sec.verify_password(a.password_hash, f.get("current", "")):
                flash("Current password is incorrect.", "danger")
                return redirect(_next(url_for("settings.section", name="security")))
            a.username, a.password_hash = username, sec.hash_password(pw)
            db.session.commit()
    elif username and a and re.fullmatch(r"[A-Za-z0-9_.@-]{3,40}", username):
        a.username = username
        db.session.commit()
    settings.set_("session_timeout_minutes", max(5, min(f.get("timeout", 30, type=int), 1440)))
    for key, form_key in (("storage_dir", "storage_dir"), ("backup_dir", "backup_dir")):
        val = f.get(form_key, "").strip()
        if val:
            p = Path(val)
            try:
                p.mkdir(parents=True, exist_ok=True)
                probe = p / ".write_test"
                probe.write_text("x")
                probe.unlink()
            except OSError:
                flash(f"Cannot write to {val}. Directory was not changed.", "danger")
                continue
        settings.set_(key, val)
    crypto.load_key()  # initialises the key file on first use
    flash("Security settings saved.", "success")
    return redirect(_next(url_for("settings.section", name="security")))


# ------------------------------------------------------------------ backup
def _ctx_backup():
    return {"backups": backup_service.list_backups(), "s": {k: settings.get(k) for k in settings.DEFAULTS}}


@bp.post("/backup/create")
def backup_create():
    pp = request.form.get("passphrase", "")
    if request.form.get("full") and len(pp) < 12:
        flash("An encrypted full backup needs a passphrase of at least 12 characters.", "danger")
        return redirect(url_for("settings.section", name="backup"))
    p = backup_service.create_backup(pp if request.form.get("full") else None)
    flash(f"Backup created: {p.name}", "success")
    return redirect(url_for("settings.section", name="backup"))


@bp.get("/backup/download/<name>")
def backup_download(name: str):
    if not re.fullmatch(r"ccd-backup-[\w.-]+", name):
        abort(404)
    return send_from_directory(backup_dir(), name, as_attachment=True)


@bp.post("/backup/restore")
def backup_restore():
    up = request.files.get("backup")
    if not up:
        flash("Choose a backup file.", "danger")
        return redirect(url_for("settings.section", name="backup"))
    try:
        m = backup_service.restore_backup(up.read(), request.form.get("passphrase") or None)
        session.clear()
        flash(f"Backup from {m['created'][:10]} restored. Sign in again.", "success")
        return redirect(url_for("auth.login"))
    except (ValueError, RuntimeError, sqlite3.Error) as exc:
        flash(f"Restore failed: {exc}", "danger")
        return redirect(url_for("settings.section", name="backup"))


@bp.post("/backup/schedule")
def backup_schedule():
    f = request.form
    settings.set_("auto_backup", "1" if f.get("auto_backup") else "0")
    settings.set_("backup_interval_hours", max(1, min(f.get("hours", 24, type=int), 720)))
    settings.set_("backup_retention_days", max(0, min(f.get("retention", 30, type=int), 3650)))
    from .. import scheduler
    scheduler.reschedule(current_app._get_current_object())
    flash("Backup schedule saved.", "success")
    return redirect(url_for("settings.section", name="backup"))


# ------------------------------------------------------------------ logs / about
def _ctx_logs():
    return {"syncs": SyncLog.query.order_by(SyncLog.id.desc()).limit(30).all(),
            "audits": AuditLog.query.order_by(AuditLog.id.desc()).limit(50).all()}


def _ctx_about():
    import platform
    return {"py": platform.python_version()}


__all__ = ["bp", "jsonify", "tempfile", "audit"]
