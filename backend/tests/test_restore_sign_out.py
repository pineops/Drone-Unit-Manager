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
from sqlalchemy.orm import Session

from app.config import settings as app_settings
from app.database import Base
from app.models.sign_in import EmailChange, EmailCode, PasswordReset, SignInLink, TrustedDevice
from app.models.user import User
from app.models.user_session import UserSession
from app.routers.backup import NOT_EXPORTED, build_backup_archive
from app.services import restore_sign_ins
from tests.session_auth import cookie_headers, session_cookie
from tests.age_helpers import restore_upload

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

    resp = client.post(IMPORT_URL, headers=cookie_headers(restoring),
                       **restore_upload(archive, confirm_restore="REPLACE ALL DATA"))

    assert resp.status_code == 200, resp.text
    db.expire_all()
    for model in SIGN_IN_MODELS:
        assert db.query(model).count() == 0, model.__tablename__
    assert client.get(ME, headers=cookie_headers(restoring)).status_code == 401


def _database_file(path):
    """A database file with the app's schema, one user and one row in every
    sign-in table, written through the models (no SQL built from strings)."""
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="kept", password_hash="x", display_name="Kept", role="admin", is_active=True)
        session.add(user)
        session.commit()
        now = datetime.now(timezone.utc)
        session.add(UserSession(token_hash="0" * 64, user_id=user.id, created_at=now, last_seen_at=now,
                                expires_at=now + timedelta(hours=1)))
        session.commit()
        _seed_sign_ins(session, user.id)
    return engine


def _counts(engine) -> dict:
    with Session(engine) as session:
        return {m.__tablename__: session.query(m).count() for m in SIGN_IN_MODELS}


def test_the_script_step_empties_the_sign_in_tables_and_keeps_the_rest(tmp_path):
    (tmp_path / ".restore-new").mkdir()
    path = tmp_path / ".restore-new" / "drone_unit_manager.db"
    engine = _database_file(path)
    assert set(_counts(engine).values()) == {1}
    engine.dispose()

    assert restore_sign_ins.main([], data_dir=str(tmp_path)) == 0

    assert set(_counts(engine).values()) == {0}
    with Session(engine) as session:
        assert [u.username for u in session.query(User).all()] == ["kept"]
    engine.dispose()


def test_the_script_step_skips_tables_an_older_backup_does_not_have(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    conn.close()

    assert restore_sign_ins.end_sign_ins(str(path)) == 0

def test_restore_sh_runs_the_step_on_the_restored_file_before_it_is_moved_into_place():
    script = (REPO / "scripts" / "restore.sh").read_text()
    step = script.index("python -m app.services.restore_sign_ins\n")
    assert script.index('cp -a /restore/. "$d/.restore-new/"') < step
    assert step < script.index('chown -R "$owner" "$d/.restore-new"')
    assert step < script.index('mv "$d/.restore-new/drone_unit_manager.db"')


def test_the_script_step_takes_no_paths():
    assert restore_sign_ins.main(["/elsewhere/other.db"]) == 2


def test_the_script_step_starts_the_dormant_clock_at_the_restore(tmp_path):
    """As the in-app restore does: an old backup would otherwise lock every
    account at its first sign-in. A lock already set stays."""
    path = tmp_path / "restored.db"
    engine = _database_file(path)
    long_ago = datetime.now(timezone.utc) - timedelta(days=400)
    with Session(engine) as session:
        user = session.query(User).one()
        user.last_sign_in_at = long_ago
        user.locked_at = long_ago
        user.lock_reason = "inactivity"
        session.commit()
    engine.dispose()

    before = datetime.now(timezone.utc)
    restore_sign_ins.end_sign_ins(str(path))

    with Session(engine) as session:
        user = session.query(User).one()
        assert user.last_sign_in_at >= before - timedelta(seconds=1)
        assert user.locked_at is not None
    engine.dispose()
