import logging
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, redirect, request, session, url_for
from flask_migrate import upgrade
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import BASE_DIR, Config
from .extensions import csrf, db, migrate

__version__ = "1.0.1"
OPEN_ENDPOINTS = {"static", "auth.login", "healthz"}
LOOPBACK = {"127.0.0.1", "::1"}


def create_app(overrides: dict | None = None) -> Flask:
    cfg = Config()
    app = Flask(__name__, instance_path=str(cfg.INSTANCE_DIR))
    app.config.from_object(cfg)
    app.config["INSTANCE_DIR"] = str(cfg.INSTANCE_DIR)
    app.config["SQLALCHEMY_DATABASE_URI"] = cfg.SQLALCHEMY_DATABASE_URI
    if overrides:
        app.config.update(overrides)
        if "INSTANCE_DIR" in overrides:
            app.instance_path = overrides["INSTANCE_DIR"]
    inst = Path(app.config["INSTANCE_DIR"])
    inst.mkdir(parents=True, exist_ok=True)
    app.config["SECRET_KEY"] = _flask_secret(inst)
    prefix = os.environ.get("CCD_URL_PREFIX", "").strip().rstrip("/")
    if prefix and not prefix.startswith("/"):
        prefix = "/" + prefix
    app.config["URL_PREFIX"] = prefix
    app.config["SESSION_COOKIE_PATH"] = prefix or "/"
    app.config["SESSION_COOKIE_NAME"] = "ccd_session"
    if prefix:
        app.wsgi_app = PrefixMiddleware(app.wsgi_app, prefix)
    if os.environ.get("CCD_BEHIND_PROXY") == "1":
        # Trust exactly one proxy hop (Apache) for client IP, scheme and host.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(BASE_DIR / "migrations"))
    csrf.init_app(app)

    from .models import Admin  # noqa: F401
    from .routes import auth, main, settings_routes
    from .services import util

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(settings_routes.bp)
    app.add_url_rule("/healthz", "healthz", lambda: ("ok", 200))
    app.jinja_env.filters["inr"] = util.inr
    app.jinja_env.globals["app_version"] = __version__

    with app.app_context():
        if app.config.get("TESTING"):
            db.create_all()
        elif os.environ.get("CCD_SKIP_MIGRATE") != "1":
            upgrade()

    if not app.config.get("TESTING"):
        with app.app_context():
            try:
                if db.session.query(Admin.id).first() is None:
                    app.logger.warning("First-time setup. Setup access token (needed if you open the app from "
                                       "another machine or via Docker): %s", auth.setup_token_value())
            except Exception:  # noqa: BLE001
                app.logger.debug("Could not check admin account at startup")

    @app.before_request
    def gate():
        from .services import settings

        if request.endpoint in OPEN_ENDPOINTS or request.endpoint is None:
            return None
        app.permanent_session_lifetime = timedelta(minutes=max(5, settings.get_int("session_timeout_minutes")))
        session.permanent = True
        done = settings.get_bool("setup_complete")
        has_admin = db.session.query(Admin.id).first() is not None
        in_setup = request.blueprint == "auth" and request.endpoint.startswith("auth.setup")
        if not done and not has_admin:
            if request.endpoint.startswith("settings.gmail_callback") or in_setup or request.blueprint == "settings":
                return _setup_access_check(app)
            return redirect(url_for("auth.setup_welcome"))
        if not session.get("uid"):
            return redirect(url_for("auth.login", next=request.path))
        if not done and not (in_setup or request.blueprint == "settings"):
            return redirect(url_for("auth.setup_welcome"))
        return None

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; frame-ancestors 'self'; object-src 'self'; form-action 'self'")
        resp.headers["Cache-Control"] = "no-store" if request.endpoint != "static" else "public, max-age=3600"
        return resp

    @app.context_processor
    def inject():
        from .services import settings
        return {"reminder_days": settings.get_int("reminder_days")}

    if not app.config.get("TESTING") and app.config.get("START_SCHEDULER") and not _is_reloader_parent():
        from . import scheduler

        scheduler.start(app)
    return app


class PrefixMiddleware:
    """Serve the app under a URL prefix such as /card (works whether or not the proxy strips it)."""

    def __init__(self, wsgi, prefix: str):
        self.wsgi, self.prefix = wsgi, prefix

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == self.prefix or path.startswith(self.prefix + "/"):
            path = path[len(self.prefix):] or "/"
        environ["SCRIPT_NAME"] = self.prefix
        environ["PATH_INFO"] = path
        return self.wsgi(environ, start_response)


def _is_reloader_parent() -> bool:
    return os.environ.get("WERKZEUG_RUN_MAIN") == "false"


def _flask_secret(inst: Path) -> str:
    path = inst / "flask_secret"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    return path.read_text().strip()


def _setup_access_check(app: Flask):
    """Before an admin exists, only loopback clients (or holders of the console token) may configure."""
    if request.remote_addr in LOOPBACK or session.get("setup_ok"):
        return None
    if request.endpoint == "auth.setup_token":
        return None
    return redirect(url_for("auth.setup_token"))
