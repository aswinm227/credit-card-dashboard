import logging
import os
import secrets

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..extensions import db
from ..models import Admin
from ..security import auth as sec
from ..security import crypto
from ..services import settings

bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)
_setup_token = secrets.token_urlsafe(12)

WIZARD = [(1, "Welcome"), (2, "Gmail"), (3, "Banks"), (4, "Cards"), (5, "Sync"), (6, "Security"), (7, "Finish")]
STEP_SECTION = {2: "gmail", 3: "banks", 4: "cards", 5: "sync", 6: "security"}


def setup_token_value() -> str:
    return _setup_token


@bp.route("/login", methods=["GET", "POST"])
def login():
    admin = Admin.query.first()
    if admin is None:
        return redirect(url_for("auth.setup_welcome"))
    if request.method == "POST":
        key = request.remote_addr or "?"
        if sec.rate_limited(key):
            flash("Too many failed attempts. Wait a few minutes and try again.", "danger")
            return render_template("login.html"), 429
        u, p = request.form.get("username", ""), request.form.get("password", "")
        if u == admin.username and sec.verify_password(admin.password_hash, p):
            sec.clear_failures(key)
            session.clear()
            session["uid"] = admin.id
            session.permanent = True
            return redirect(sec.safe_next(request.args.get("next"), url_for("main.dashboard")))
        sec.record_failure(key)
        flash("Incorrect username or password.", "danger")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/setup/token", methods=["GET", "POST"])
def setup_token():
    if request.method == "POST":
        if secrets.compare_digest(request.form.get("token", ""), _setup_token):
            session["setup_ok"] = True
            return redirect(url_for("auth.setup_welcome"))
        flash("Wrong token.", "danger")
    return render_template("setup/token.html")


@bp.route("/setup")
def setup_welcome():
    from .. import __version__
    return render_template("setup/welcome.html", steps=WIZARD, step=1, version=__version__)


@bp.route("/setup/<int:step>")
def setup_step(step: int):
    from . import settings_routes as sr

    if step == 1:
        return redirect(url_for("auth.setup_welcome"))
    if step == 7:
        return render_template("setup/finish.html", steps=WIZARD, step=7, checks=health_checks())
    section = STEP_SECTION.get(step)
    if not section:
        return redirect(url_for("auth.setup_welcome"))
    return sr.render_section(section, wizard=step)


@bp.post("/setup/finish")
def setup_finish():
    checks = health_checks()
    if not checks["admin"][0]:
        flash("Create the administrator account in step 6 first.", "danger")
        return redirect(url_for("auth.setup_step", step=6))
    settings.set_("setup_complete", "1")
    from flask import current_app

    from .. import scheduler

    scheduler.reschedule(current_app._get_current_object())
    return redirect(url_for("main.dashboard"))


def health_checks() -> dict:
    from ..integrations import gmail
    from ..models import BankProfile
    from ..services.util import storage_dir

    def writable() -> bool:
        d = storage_dir()
        return os.access(d, os.W_OK)

    try:
        db.session.execute(db.text("select 1"))
        dbok = True
    except Exception:  # noqa: BLE001
        dbok = False
    token_ok = False
    if gmail.is_connected():
        try:
            gmail.load_credentials()
            token_ok = True
        except Exception:  # noqa: BLE001
            token_ok = False

    return {
        "gmail": (gmail.is_connected(), "Gmail connected"),
        "token": (token_ok, "OAuth token valid"),
        "banks": (BankProfile.query.filter_by(enabled=True).count() > 0, "Bank profiles configured"),
        "db": (dbok, "Database initialised"),
        "crypto": (crypto.key_status()["configured"], "Encryption configured"),
        "scheduler": (settings.get_bool("sync_enabled") and settings.get_int("sync_interval_minutes") >= 5,
                      "Scheduler configured"),
        "storage": (writable(), "Storage directory writable"),
        "admin": (Admin.query.first() is not None, "Administrator account created"),
    }
