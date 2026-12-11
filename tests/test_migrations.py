import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_migrations_upgrade_clean_db(tmp_path):
    env = dict(os.environ, CCD_INSTANCE_DIR=str(tmp_path), CCD_SKIP_MIGRATE="0", FLASK_APP="app:create_app")
    root = Path(__file__).resolve().parent.parent
    code = "from app import create_app; app = create_app()"
    r = subprocess.run([sys.executable, "-c", code], cwd=root, env=dict(env, CCD_ENABLE_SCHEDULER="0"),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    tables = {t[0] for t in sqlite3.connect(tmp_path / "app.db").execute("select name from sqlite_master where type='table'")}
    assert {"statement", "transaction", "payment", "bank_profile", "card", "setting", "admin", "alembic_version"} <= tables
