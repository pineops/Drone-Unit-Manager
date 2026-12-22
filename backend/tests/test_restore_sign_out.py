"""A restore ends every sign-in: sessions, trusted devices, one-time links
(reset, sign-in, email change) and emailed codes. Users, the restoring admin
included, sign in again.

The in-app restore clears them in its own transaction. scripts/restore.sh puts
a whole database file back, so it runs app.services.restore_sign_ins on that
file before the app starts.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine

from app.config import settings as app_settings
from app.database import Base
from app.models.sign_in import EmailChange, EmailCode, PasswordReset, SignInLink, TrustedDevice
from app.models.user_session import UserSession
from app.routers.backup import NOT_EXPORTED, build_backup_archive
from app.services import restore_sign_ins
from tests.session_auth import cookie_headers, session_cookie

IMPORT_URL = "/api/backup/import"
ME = "/api/auth/me"
REPO = Path(__file__).resolve().parents[2]

SIGN_IN_MODELS = (UserSession, TrustedDevice, PasswordReset, SignInLink, EmailChange, EmailCode)


def _seed_sign_ins(db, user_id):
    now = datetime.now(timezone.utc)
    later = now + timedelta(hours=1)
    db.add(TrustedDevice(user_id=user_id, token_hash="1" * 64, created_at=now, expires_at=later))
    db.add(PasswordReset(user_id=user_id, token_hash="2" * 64, created_at=now, expires_at=later))
    db.add(SignInLink(user_id=user_id, token_hash="3" * 64, created_at=now, expires_at=later))
    db.add(EmailChange(user_id=user_id, purpose="account", new_email="new@example.test", token_hash="4" * 64,
                       created_at=now, expires_at=later))
    db.add(EmailCode(user_id=user_id, challenge_hash="5" * 64, code_hash="6" * 64, email="a@example.test",
                     created_at=now, expires_at=later))
    db.commit()


def test_the_script_clears_the_same_tables_the_in_app_restore_leaves_out():
    tables = {m.__tablename__ for m in SIGN_IN_MODELS}
    assert set(restore_sign_ins.SIGN_IN_TABLES) == tables
    assert tables <= NOT_EXPORTED


def test_in_app_restore_ends_every_sign_in_the_restoring_admins_included(
        client, db, admin_user, tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    archive = build_backup_archive(db, include_telemetry=False)[0].read()
    _seed_sign_ins(db, admin_user.id)
    restoring = session_cookie(admin_user)

    resp = client.post(IMPORT_URL, headers=cookie_headers(restoring), data={"confirm_restore": "REPLACE ALL DATA"},
                       files={"file": ("b.zip", archive, "application/zip")})

    assert resp.status_code == 200, resp.text
    db.expire_all()
    for model in SIGN_IN_MODELS:
        assert db.query(model).count() == 0, model.__tablename__
    assert client.get(ME, headers=cookie_headers(restoring)).status_code == 401


def _database_file(path, with_rows: bool):
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    if with_rows:
        conn = sqlite3.connect(path)
        with conn:
            _insert(conn, "users", {"id": 1, "username": "kept"})
            for table in restore_sign_ins.SIGN_IN_TABLES:
                _insert(conn, table, {"user_id": 1})
        conn.close()


def _insert(conn, table: str, given: dict) -> None:
    """One row, with a made-up value in every required column not given."""
    values = {}
    for _cid, name, _type, notnull, default, pk in conn.execute(f'PRAGMA table_info("{table}")'):
        if notnull and default is None and not pk:
            values[name] = f"{table}-{name}"
    values.update(given)
    names = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(f'INSERT INTO "{table}" ({names}) VALUES ({marks})', list(values.values()))


def test_the_script_step_empties_the_sign_in_tables_and_keeps_the_rest(tmp_path):
    path = tmp_path / "drone_unit_manager.db"
    _database_file(path, with_rows=True)

    assert restore_sign_ins.main([str(path)]) == 0

    conn = sqlite3.connect(path)
    try:
        for table in restore_sign_ins.SIGN_IN_TABLES:
            assert conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone() == (0,), table
        assert conn.execute("SELECT username FROM users").fetchall() == [("kept",)]
    finally:
        conn.close()


def test_the_script_step_skips_tables_an_older_backup_does_not_have(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    conn.close()

    assert restore_sign_ins.end_sign_ins(str(path)) == 0


def test_restore_sh_runs_the_step_on_the_restored_file_before_it_is_moved_into_place():
    script = (REPO / "scripts" / "restore.sh").read_text()
    step = script.index('python -m app.services.restore_sign_ins "$d/.restore-new/drone_unit_manager.db"')
    assert script.index('cp -a /restore/. "$d/.restore-new/"') < step
    assert step < script.index('chown -R "$owner" "$d/.restore-new"')
    assert step < script.index('mv "$d/.restore-new/drone_unit_manager.db"')
