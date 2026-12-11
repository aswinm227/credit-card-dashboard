import io
import zipfile

import pytest

from app.extensions import db
from app.models import Statement
from app.services import backup_service, settings, statement_service

from .conftest import HDFC_LINES, make_pdf


def _seed(hdfc):
    settings.set_secret("gmail_client_secret", "TOPSECRET")
    return statement_service.process_pdf(make_pdf(HDFC_LINES, "RAHU0102"), "a.pdf", sender="x@hdfcbank.net",
                                         subject="statement").statement


def test_standard_backup_has_no_secrets_and_restores(app, hdfc):
    st = _seed(hdfc)
    path = backup_service.create_backup()
    blob = path.read_bytes()
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert "secret.key" not in z.namelist() and b"TOPSECRET" not in z.read("app.db")
    import os
    import sqlite3
    import tempfile
    fd, tmp = tempfile.mkstemp()
    os.write(fd, z.read("app.db")), os.close(fd)
    row = sqlite3.connect(tmp).execute("select password_enc, password_vars_enc from bank_profile").fetchone()
    assert row == ("", "")  # bank password material stripped from standard backups
    os.unlink(tmp)
    db.session.delete(db.session.get(Statement, st.id))
    db.session.commit()
    assert Statement.query.count() == 0
    backup_service.restore_backup(blob)
    assert Statement.query.count() == 1
    assert settings.get_secret("gmail_client_secret") == "TOPSECRET"  # current secrets preserved


def test_full_backup_requires_passphrase(app, hdfc):
    _seed(hdfc)
    path = backup_service.create_backup("correct horse battery")
    blob = path.read_bytes()
    assert blob.startswith(b"CCDENC1") and b"secret.key" not in blob
    with pytest.raises(ValueError):
        backup_service.verify_backup(blob, "wrong passphrase!!")
    with pytest.raises(ValueError):
        backup_service.verify_backup(blob)
    z, m = backup_service.verify_backup(blob, "correct horse battery")
    assert m["full"] and "secret.key" in z.namelist()


def test_tampered_backup_rejected(app, hdfc):
    _seed(hdfc)
    blob = backup_service.create_backup().read_bytes()
    src = zipfile.ZipFile(io.BytesIO(blob))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, src.read(n) + (b"x" if n == "app.db" else b""))
    with pytest.raises(ValueError):
        backup_service.verify_backup(out.getvalue())
    with pytest.raises(ValueError):
        backup_service.verify_backup(b"not a zip")


def test_backup_download_route_validates_name(logged, hdfc):
    _seed(hdfc)
    name = backup_service.create_backup().name
    assert logged.get(f"/settings/backup/download/{name}").status_code == 200
    assert logged.get("/settings/backup/download/..%2Fsecret.key").status_code == 404
    assert logged.get("/settings/backup/download/secret.key").status_code == 404
