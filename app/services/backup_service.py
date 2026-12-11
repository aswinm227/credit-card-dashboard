import hashlib
import io
import json
import shutil
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import Setting
from ..security import crypto
from . import settings
from .util import backup_dir, storage_dir

SECRET_SETTING_KEYS = {"gmail_client_secret", "gmail_token"}


def _db_path() -> Path:
    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        raise RuntimeError("Backup/restore supports SQLite only")
    return Path(uri.replace("sqlite:///", "", 1))


def _snapshot_db() -> bytes:
    src = sqlite3.connect(_db_path())
    dst = sqlite3.connect(":memory:")
    src.backup(dst)
    # strip secrets from the snapshot unless it is a full backup (handled by caller)
    buf = Path(current_app.config["INSTANCE_DIR"]) / "_snapshot.tmp"
    out = sqlite3.connect(buf)
    dst.backup(out)
    out.close(), dst.close(), src.close()
    data = buf.read_bytes()
    buf.unlink()
    return data


def _strip_secrets(db_bytes: bytes) -> bytes:
    tmp = Path(current_app.config["INSTANCE_DIR"]) / "_strip.tmp"
    tmp.write_bytes(db_bytes)
    con = sqlite3.connect(tmp)
    con.execute("DELETE FROM setting WHERE key IN ('gmail_client_secret','gmail_token')")
    con.execute("UPDATE bank_profile SET password_enc='', password_vars_enc=''")
    con.commit()
    con.close()
    data = tmp.read_bytes()
    tmp.unlink()
    return data


def create_backup(full_passphrase: str | None = None) -> Path:
    """Standard backup contains no secrets. A full backup (secrets + key) is passphrase-encrypted."""
    full = bool(full_passphrase)
    files: dict[str, bytes] = {}
    db_bytes = _snapshot_db()
    files["app.db"] = db_bytes if full else _strip_secrets(db_bytes)
    root = storage_dir()
    for p in root.rglob("*.pdf"):
        files[f"statements/{p.relative_to(root).as_posix()}"] = p.read_bytes()
    if full:
        files["secret.key"] = crypto.load_key()
    manifest = {"version": 1, "created": datetime.now(timezone.utc).isoformat(), "full": full,
                "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for k, v in files.items():
            z.writestr(k, v)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if full:
        path = backup_dir() / f"ccd-backup-{stamp}-FULL.zip.enc"
        path.write_bytes(crypto.passphrase_encrypt(buf.getvalue(), full_passphrase))
    else:
        path = backup_dir() / f"ccd-backup-{stamp}.zip"
        path.write_bytes(buf.getvalue())
    prune()
    return path


def verify_backup(blob: bytes, passphrase: str | None = None) -> tuple[zipfile.ZipFile, dict]:
    if blob.startswith(b"CCDENC1"):
        if not passphrase:
            raise ValueError("This is an encrypted full backup. Enter its passphrase.")
        blob = crypto.passphrase_decrypt(blob, passphrase)
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
        manifest = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("Not a valid backup file") from exc
    for name, digest in manifest["sha256"].items():
        if ".." in name or name.startswith("/"):
            raise ValueError("Backup contains unsafe paths")
        if hashlib.sha256(z.read(name)).hexdigest() != digest:
            raise ValueError(f"Integrity check failed for {name}")
    return z, manifest


def restore_backup(blob: bytes, passphrase: str | None = None) -> dict:
    z, manifest = verify_backup(blob, passphrase)
    if not manifest["full"]:
        # keep the current secrets, since the backup does not carry any
        keep = {s.key: s.value for s in Setting.query.filter(Setting.key.in_(SECRET_SETTING_KEYS))}
        from ..models import BankProfile
        banks = {b.id: (b.password_enc, b.password_vars_enc) for b in BankProfile.query.all()}
    db.session.remove()
    db.engine.dispose()
    dbp = _db_path()
    shutil.copy2(dbp, dbp.with_suffix(".pre-restore"))
    dbp.write_bytes(z.read("app.db"))
    root = storage_dir()
    for name in manifest["sha256"]:
        if name.startswith("statements/"):
            target = root / name[len("statements/"):]
            if root.resolve() not in target.resolve().parents:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))
    if manifest["full"]:
        key = Path(current_app.config["INSTANCE_DIR"]) / "secret.key"
        crypto._write_private(key, z.read("secret.key"))
    else:
        for k, v in keep.items():
            settings.set_(k, v)
        from ..models import BankProfile
        for bid, (pw, vars_) in banks.items():
            b = db.session.get(BankProfile, bid)
            if b:
                b.password_enc, b.password_vars_enc = pw, vars_
        db.session.commit()
    return manifest


def prune() -> None:
    days = settings.get_int("backup_retention_days")
    if days <= 0:
        return
    cutoff = datetime.now() - timedelta(days=days)
    for p in backup_dir().glob("ccd-backup-*"):
        if datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
            p.unlink()


def list_backups() -> list[dict]:
    return [{"name": p.name, "size": p.stat().st_size,
             "when": datetime.fromtimestamp(p.stat().st_mtime)}
            for p in sorted(backup_dir().glob("ccd-backup-*"), reverse=True)]


def scheduled_backup(app) -> None:
    with app.app_context():
        create_backup()
