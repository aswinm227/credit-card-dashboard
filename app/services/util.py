import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import AuditLog
from . import settings


def audit(action: str, statement_id=None, detail: str = "") -> None:
    db.session.add(AuditLog(action=action, statement_id=statement_id, detail=detail[:500]))
    db.session.commit()


def safe_filename(name: str) -> str:
    name = Path(name or "statement.pdf").name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "statement.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name[:120]


def storage_dir() -> Path:
    custom = settings.get("storage_dir")
    p = Path(custom) if custom else Path(current_app.config["INSTANCE_DIR"]) / "statements"
    p.mkdir(parents=True, exist_ok=True)
    return p


def backup_dir() -> Path:
    custom = settings.get("backup_dir")
    p = Path(custom) if custom else Path(current_app.config["INSTANCE_DIR"]) / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def to_decimal(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(",", "").replace("₹", "").strip()).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def to_date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def parse_json(raw: str, default=None):
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def inr(v) -> str:
    if v is None:
        return "—"
    v = Decimal(v)
    neg = v < 0
    s = f"{abs(v):.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{'-' if neg else ''}₹{whole}.{frac}"
