import json

from ..extensions import db
from ..models import Setting
from ..security import crypto

DEFAULTS = {
    "setup_complete": "0",
    "sync_enabled": "1",
    "sync_interval_minutes": "60",
    "gmail_query": 'has:attachment filename:pdf (statement OR "credit card" OR "card statement")',
    "initial_scan_days": "90",
    "max_emails": "50",
    "pdf_only": "1",
    "ocr_enabled": "1",
    "session_timeout_minutes": "30",
    "storage_dir": "",
    "backup_dir": "",
    "auto_backup": "0",
    "backup_interval_hours": "24",
    "backup_retention_days": "30",
    "reminder_days": "7",
    "gmail_email": "",
    "gmail_client_id": "",
    "last_sync_ok": "",
    "categories": "",
}


def get(key: str, default=None) -> str:
    row = db.session.get(Setting, key)
    if row is not None:
        return row.value
    return DEFAULTS.get(key, "") if default is None else default


def set_(key: str, value) -> None:
    row = db.session.get(Setting, key)
    if row is None:
        db.session.add(Setting(key=key, value=str(value)))
    else:
        row.value = str(value)
    db.session.commit()


def get_int(key: str) -> int:
    try:
        return int(get(key))
    except (TypeError, ValueError):
        return int(DEFAULTS.get(key) or 0)


def get_bool(key: str) -> bool:
    return get(key) == "1"


def get_secret(key: str) -> str:
    raw = get(key)
    return crypto.decrypt(raw) if raw else ""


def set_secret(key: str, value: str) -> None:
    set_(key, crypto.encrypt(value) if value else "")


def get_json(key: str, default=None):
    raw = get(key)
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def set_json(key: str, value) -> None:
    set_(key, json.dumps(value))
