"""The audit log is append-only.

Triggers refuse UPDATE and DELETE of a sealed entry. The app writes entries
unsealed, folds later changes into them within the transaction, and seals them
as it commits. A machine run's row stays open until its run ends. A restore
suspends the triggers inside its own transaction and puts them back; outside
it they hold. The migration adds them, seals what exists, and its downgrade
takes them away.
"""

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

import app.config
from app.models.audit_log import AuditLog
from app.models.pilot import Pilot
from app.routers import backup as backup_router
from app.routers.backup import CONFIRM_RESTORE_TEXT, build_backup_archive
from app.config import settings as app_settings
from app.services.audit import log_action
from app.services.audit_capture import machine_run, seal_all
from tests.test_schema import _alembic_config
from tests.age_helpers import restore_upload

TRIGGERS = {"audit_logs_no_update", "audit_logs_no_delete"}


@pytest.fixture
def session(_engines):
    """A session built the way the app builds one, with capture installed."""
    SessionLocal, _ = _engines
    captured = SessionLocal()
    yield captured
    captured.close()


def _entry(db, **fields):
    entry = AuditLog(user_name="Tester", action="create", entity_type="pilot", **fields)
    db.add(entry)
    db.commit()
    return entry


def _triggers(conn) -> set[str]:
    return {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger'"))}


def test_a_sealed_entry_cannot_be_changed(db):
    entry = _entry(db)
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("UPDATE audit_logs SET details = 'rewritten' WHERE id = :id"), {"id": entry.id})
    db.rollback()
    assert db.get(AuditLog, entry.id).details is None


def test_a_sealed_entry_cannot_be_removed(db):
    entry = _entry(db)
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": entry.id})
    db.rollback()
    assert db.get(AuditLog, entry.id) is not None


def test_a_sealed_entry_cannot_be_reopened(db):
    entry = _entry(db)
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("UPDATE audit_logs SET sealed = 0 WHERE id = :id"), {"id": entry.id})


def test_entries_the_app_writes_are_sealed_when_they_commit(session, db):
    pilot = Pilot(first_name="Ann", last_name="Lee")
    session.add(pilot)
    log_action(session, None, "Tester", "approve", "pilot", 999, details="explicit")
    session.commit()
    pilot.notes = "changed"
    session.commit()

    db.expire_all()
    entries = db.query(AuditLog).all()
    assert len(entries) == 3
    assert all(e.sealed for e in entries)
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("DELETE FROM audit_logs"))


def test_changes_in_one_transaction_still_fold_into_one_entry(session, db):
    pilot = Pilot(first_name="Ann", last_name="Lee")
    session.add(pilot)
    session.flush()
    pilot.notes = "first"
    session.flush()
    pilot.notes = "second"
    session.commit()

    db.expire_all()
    entries = db.query(AuditLog).filter_by(entity_type="pilot").all()
    assert len(entries) == 1
    assert entries[0].sealed


def test_a_run_row_stays_open_until_the_run_ends(session, db):
    with machine_run(session, "import", "flight"):
        for i in range(2):
            session.add(Pilot(first_name="Run", last_name=str(i)))
            session.commit()
            db.expire_all()
            assert db.query(AuditLog).one().sealed is False
    session.commit()

    db.expire_all()
    row = db.query(AuditLog).one()
    assert row.sealed
    assert row.changes


def test_another_session_does_not_seal_an_open_run(session, _engines, db):
    other = _engines[0]()
    try:
        with machine_run(session, "import", "flight"):
            session.add(Pilot(first_name="Run", last_name="One"))
            session.commit()
            log_action(other, None, "Tester", "approve", "pilot", 1)
            other.commit()
            db.expire_all()
            assert db.query(AuditLog).filter_by(action="import").one().sealed is False
            assert db.query(AuditLog).filter_by(action="approve").one().sealed is True
            session.add(Pilot(first_name="Run", last_name="Two"))
            session.commit()
        session.commit()
    finally:
        other.close()
    db.expire_all()
    run = db.query(AuditLog).filter_by(action="import").one()
    assert run.sealed
    assert sum(run.changes["Pilot"]["counts"].values()) == 2


def test_a_run_that_commits_and_then_raises_seals_its_row(session, db):
    with pytest.raises(RuntimeError):
        with machine_run(session, "import", "flight"):
            session.add(Pilot(first_name="Run", last_name="One"))
            session.commit()
            raise RuntimeError("provider went away")

    db.expire_all()
    row = db.query(AuditLog).one()
    assert row.sealed
    assert sum(row.changes["Pilot"]["counts"].values()) == 1


def test_a_run_that_commits_reads_and_raises_seals_its_row_when_the_session_closes(session, db):
    """The read after the last commit leaves a transaction open, so the row
    cannot be sealed at once; the caller closes without committing, and the
    row is sealed then, not left open until the next startup."""
    with pytest.raises(RuntimeError):
        with machine_run(session, "import", "flight"):
            session.add(Pilot(first_name="Run", last_name="One"))
            session.commit()
            session.query(Pilot).count()
            raise RuntimeError("provider went away")
    db.expire_all()
    assert db.query(AuditLog).one().sealed is False
    session.close()

    db.expire_all()
    row = db.query(AuditLog).one()
    assert row.sealed
    assert sum(row.changes["Pilot"]["counts"].values()) == 1


def test_a_run_row_only_a_rolled_back_transaction_wrote_is_not_sealed_later(session, db):
    """Nothing committed: the rollback takes the row, and nothing is sealed in
    its place."""
    with pytest.raises(RuntimeError):
        with machine_run(session, "import", "flight"):
            session.add(Pilot(first_name="Run", last_name="One"))
            session.flush()
            session.query(Pilot).count()
            raise RuntimeError("provider went away")
    session.rollback()
    session.close()
    db.expire_all()
    assert db.query(AuditLog).count() == 0


def test_a_rolled_back_entry_is_not_sealed_by_a_later_commit(session, _engines, db):
    """SQLite may hand a rolled-back row's id to another session's row."""
    log_action(session, None, "Tester", "approve", "pilot", 1)
    session.flush()
    session.rollback()
    other = _engines[0]()
    try:
        with machine_run(other, "import", "flight"):
            other.add(Pilot(first_name="Run", last_name="One"))
            other.commit()
            session.commit()
            db.expire_all()
            assert db.query(AuditLog).filter_by(action="import").one().sealed is False
        other.commit()
    finally:
        other.close()


def test_startup_seals_entries_a_crash_left_open(_engines, db):
    db.add(AuditLog(user_name="Tester", action="create", entity_type="pilot", sealed=False))
    db.commit()
    with _engines[0].kw["bind"].begin() as conn:
        assert seal_all(conn) == 1
    db.expire_all()
    assert db.query(AuditLog).one().sealed


def _env(tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)


def _restore(client, headers, archive):
    return client.post("/api/backup/import", headers=headers,
                       **restore_upload(archive, confirm_restore=CONFIRM_RESTORE_TEXT))


def test_restore_keeps_its_own_record_and_the_triggers_hold_after_it(
        client, db, admin_user, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    before = _entry(db, entity_id=1, user_id=admin_user.id)
    archive = build_backup_archive(db, include_telemetry=False)[0].read()

    resp = _restore(client, admin_headers, archive)

    assert resp.status_code == 200, resp.text
    db.expire_all()
    # The restore detached this install's entry from the user ids it replaced.
    assert db.get(AuditLog, before.id).user_id is None
    assert db.query(AuditLog).filter_by(action="import", entity_type="backup").count() == 1
    assert _triggers(db.connection()) == TRIGGERS
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("DELETE FROM audit_logs"))


def test_a_failed_restore_leaves_the_triggers_in_place(
        client, db, admin_user, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    _entry(db, entity_id=1)
    archive = build_backup_archive(db, include_telemetry=False)[0].read()

    def fail(*_args, **_kwargs):
        raise RuntimeError("load failed")

    monkeypatch.setattr(backup_router, "_parse_rows", fail)
    with pytest.raises(RuntimeError):
        _restore(client, admin_headers, archive)

    db.expire_all()
    assert _triggers(db.connection()) == TRIGGERS
    with pytest.raises(DatabaseError, match="append-only"):
        db.execute(text("DELETE FROM audit_logs"))


def test_triggers_are_never_dropped_outside_a_transaction(session):
    with pytest.raises(RuntimeError, match="inside the restore's transaction"):
        backup_router._drop_audit_triggers(session)
    assert _triggers(session.connection()) == TRIGGERS


def test_migration_adds_the_triggers_seals_existing_entries_and_the_downgrade_removes_them(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'audit.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0021_encrypt_secret_settings")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO audit_logs (user_name, action, entity_type, created_at, imported) "
                              "VALUES ('Old', 'create', 'pilot', '2026-01-01 00:00:00', 0)"))
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert _triggers(conn) >= TRIGGERS
            assert conn.execute(text("SELECT sealed FROM audit_logs")).scalar_one() == 1
            with pytest.raises(DatabaseError, match="append-only"):
                conn.execute(text("DELETE FROM audit_logs"))

        command.downgrade(cfg, "0021_encrypt_secret_settings")
        with engine.begin() as conn:
            assert not _triggers(conn) & TRIGGERS
            assert "sealed" not in {c["name"] for c in inspect(conn).get_columns("audit_logs")}
            conn.execute(text("DELETE FROM audit_logs"))
    finally:
        engine.dispose()
