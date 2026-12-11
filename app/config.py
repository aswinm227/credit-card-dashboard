"""Static, non-secret startup configuration. Everything else lives in the database."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def instance_dir() -> Path:
    return Path(os.environ.get("CCD_INSTANCE_DIR", BASE_DIR / "instance")).resolve()


class Config:
    HOST = os.environ.get("CCD_HOST", "127.0.0.1")
    PORT = int(os.environ.get("CCD_PORT", "8080"))
    MAX_CONTENT_LENGTH = 40 * 1024 * 1024  # request/restore upload cap
    MAX_PDF_BYTES = 15 * 1024 * 1024
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("CCD_SECURE_COOKIES", "0") == "1"
    WTF_CSRF_TIME_LIMIT = None
    TESTING = False
    START_SCHEDULER = True

    def __init__(self):
        self.INSTANCE_DIR = instance_dir()
        self.SQLALCHEMY_DATABASE_URI = os.environ.get(
            "DATABASE_URL", f"sqlite:///{self.INSTANCE_DIR / 'app.db'}"
        )
