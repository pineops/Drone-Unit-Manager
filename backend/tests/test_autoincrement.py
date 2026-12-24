"""Ids are never reused (H-3).

SQLite without AUTOINCREMENT hands out max(id) + 1, so deleting the newest row
frees its id for the next insert, and an audit entry naming the old record then
points at an unrelated one. Every table with a single integer key now uses
AUTOINCREMENT: fresh installs through the models, existing installs through a
migration that rebuilds each table with its rows, ids, indexes and foreign keys.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

import app.config
from app.database import Base
import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.models.pilot import Pilot

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
BEFORE = "0013_clean_flight_battery_serials"
FLAGS = "has_telemetry, telemetry_synced, review_status, pilot_confirmed"


def _config(url):
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _keyed_tables(engine):
    """Tables whose primary key is one integer column, with their CREATE sql."""
    inspector = inspect(engine)
    found = {}
    with engine.connect() as conn:
        for table in inspector.get_table_names():
            if table in ("alembic_version", "sqlite_sequence"):
                continue
            pk = inspector.get_pk_constraint(table)["constrained_columns"]
            cols = {c["name"]: c for c in inspector.get_columns(table)}
            if len(pk) == 1 and "INT" in str(cols[pk[0]]["type"]).upper():
                found[table] = conn.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).scalar()
    return found


def _shape(engine):
    """Everything a rebuild must keep: columns, indexes, foreign keys, uniques."""
    inspector = inspect(engine)
    shape = {}
    for table in inspector.get_table_names():
        if table in ("alembic_version", "sqlite_sequence"):
            continue
        shape[table] = (
            [(c["name"], str(c["type"]), c["nullable"], c["default"]) for c in inspector.get_columns(table)],
            sorted((i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in inspector.get_indexes(table)),
            sorted((tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"]),
                    tuple(sorted(f["options"].items()))) for f in inspector.get_foreign_keys(table)),
            sorted(tuple(u["column_names"]) for u in inspector.get_unique_constraints(table)),
            inspector.get_pk_constraint(table)["constrained_columns"],
        )
    return shape


def test_deleting_the_newest_row_does_not_free_its_id(db):
    db.add_all([Pilot(first_name="First", last_name="Pilot", status="active"),
                Pilot(first_name="Second", last_name="Pilot", status="active")])
    db.commit()
    newest = db.query(Pilot).filter_by(first_name="Second").one()
    used = newest.id
    db.delete(newest)
    db.commit()

    again = Pilot(first_name="Third", last_name="Pilot", status="active")
    db.add(again)
    db.commit()

    assert again.id > used


def test_fresh_install_tables_use_autoincrement(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    Base.metadata.create_all(engine)
    try:
        tables = _keyed_tables(engine)
    finally:
        engine.dispose()
    assert "pilots" in tables and "flight_plans" in tables
    missing = sorted(t for t, sql in tables.items() if "AUTOINCREMENT" not in sql.upper())
    assert not missing, missing


def test_migration_rebuilds_tables_keeping_rows_ids_indexes_and_keys(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'existing.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, BEFORE)

    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO pilots (id, first_name, last_name, status) VALUES "
                                 "(1, 'Ana', 'One', 'active'), (7, 'Ben', 'Seven', 'active')")
            conn.exec_driver_sql(f"INSERT INTO flights (id, pilot_id, external_id, {FLAGS}) VALUES "
                                 "(3, 7, 'EXT-3', 0, 0, 'approved', 0), (9, 1, 'EXT-9', 0, 0, 'approved', 0)")
        before_shape = _shape(engine)
        assert any("AUTOINCREMENT" not in sql.upper() for sql in _keyed_tables(engine).values())
    finally:
        engine.dispose()

    command.upgrade(cfg, "0014_autoincrement_ids")

    engine = create_engine(url)
    try:
        assert _shape(engine) == before_shape
        tables = _keyed_tables(engine)
        missing = sorted(t for t, sql in tables.items() if "AUTOINCREMENT" not in sql.upper())
        assert not missing, missing
        with engine.begin() as conn:
            assert conn.exec_driver_sql("SELECT id, last_name FROM pilots ORDER BY id").all() == [
                (1, "One"), (7, "Seven")]
            assert conn.exec_driver_sql("SELECT id, pilot_id, external_id FROM flights ORDER BY id").all() == [
                (3, 7, "EXT-3"), (9, 1, "EXT-9")]
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            # The newest id is not handed out again after its row is deleted.
            conn.exec_driver_sql("DELETE FROM flights WHERE id = 9")
            conn.exec_driver_sql(f"INSERT INTO flights (pilot_id, {FLAGS}) VALUES (1, 0, 0, 'approved', 0)")
            assert conn.exec_driver_sql("SELECT max(id) FROM flights").scalar() == 10
    finally:
        engine.dispose()


def test_migrations_have_a_single_head():
    cfg = _config("sqlite://")
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1


def _table_sql(conn, table):
    return conn.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).scalar()


def _flight(conn):
    conn.exec_driver_sql(f"INSERT INTO flights ({FLAGS}) VALUES (0, 0, 'approved', 0)")
    return conn.exec_driver_sql("SELECT max(id) FROM flights").scalar()


def _audit(conn):
    conn.exec_driver_sql("INSERT INTO audit_logs (user_name, action, entity_type, created_at) "
                         "VALUES ('Tester', 'create', 'pilot', '2026-01-01 00:00:00')")
    return conn.exec_driver_sql("SELECT max(id) FROM audit_logs").scalar()


def test_flight_ids_stay_unused_across_the_soft_delete_rebuild(tmp_path, monkeypatch):
    """0023 rebuilds flights. A flight purged before the upgrade (or the
    downgrade) keeps its id from being handed out again, as AUTOINCREMENT
    promised before the rebuild."""
    url = f"sqlite:///{tmp_path / 'flights.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0022_audit_append_only")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            _flight(conn)
            newest = _flight(conn)
            conn.exec_driver_sql("DELETE FROM flights WHERE id = ?", (newest,))
        command.upgrade(cfg, "0023_flight_soft_delete")
        with engine.begin() as conn:
            assert "AUTOINCREMENT" in _table_sql(conn, "flights").upper()
            after_upgrade = _flight(conn)
            assert after_upgrade == newest + 1
            conn.exec_driver_sql("DELETE FROM flights WHERE id = ?", (after_upgrade,))
        command.downgrade(cfg, "0022_audit_append_only")
        with engine.begin() as conn:
            assert "AUTOINCREMENT" in _table_sql(conn, "flights").upper()
            assert _flight(conn) == after_upgrade + 1
    finally:
        engine.dispose()


def test_an_emptied_flights_table_keeps_its_ids_across_the_rebuild(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'empty.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0022_audit_append_only")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            used = _flight(conn)
            conn.exec_driver_sql("DELETE FROM flights")
        command.upgrade(cfg, "0023_flight_soft_delete")
        with engine.begin() as conn:
            assert _flight(conn) == used + 1
    finally:
        engine.dispose()


def test_audit_ids_stay_unused_across_the_append_only_migration(tmp_path, monkeypatch):
    """0022's downgrade drops a column, which rebuilds audit_logs on SQLite:
    it keeps AUTOINCREMENT and the ids already handed out."""
    url = f"sqlite:///{tmp_path / 'audit.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0021_encrypt_secret_settings")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            _audit(conn)
            newest = _audit(conn)
            conn.exec_driver_sql("DELETE FROM audit_logs WHERE id = ?", (newest,))
        command.upgrade(cfg, "0022_audit_append_only")
        with engine.begin() as conn:
            # Written unsealed, so the trigger lets it be removed.
            conn.exec_driver_sql("INSERT INTO audit_logs (user_name, action, entity_type, created_at, sealed) "
                                 "VALUES ('Tester', 'create', 'pilot', '2026-01-01 00:00:00', 0)")
            after_upgrade = conn.exec_driver_sql("SELECT max(id) FROM audit_logs").scalar()
            assert after_upgrade == newest + 1
            conn.exec_driver_sql("DELETE FROM audit_logs WHERE id = ?", (after_upgrade,))
        command.downgrade(cfg, "0021_encrypt_secret_settings")
        with engine.begin() as conn:
            assert "AUTOINCREMENT" in _table_sql(conn, "audit_logs").upper()
            assert _audit(conn) == after_upgrade + 1
    finally:
        engine.dispose()


def test_lowered_vehicle_and_user_counters_are_raised_past_every_id_seen(tmp_path, monkeypatch):
    """0024 repairs counters an earlier rebuild lowered: the next vehicle and
    user ids come after any id the table or the audit log has named."""
    from sqlalchemy.orm import Session
    from app.models.user import User
    from app.models.vehicle import Vehicle

    url = f"sqlite:///{tmp_path / 'counters.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0023_flight_soft_delete")
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            session.add(Vehicle(serial_number="V-1", manufacturer="Example", model="M1"))
            session.add(User(username="kept", password_hash="x", display_name="Kept", role="viewer"))
            session.commit()
        with engine.begin() as conn:
            # Records 7 (vehicle) and 9 (user) were deleted for good; only the
            # audit log still names them, and a rebuild lowered both counters.
            conn.exec_driver_sql("INSERT INTO audit_logs (user_name, action, entity_type, entity_id, created_at) "
                                 "VALUES ('Tester', 'delete', 'vehicle', 7, '2026-01-01 00:00:00')")
            conn.exec_driver_sql("INSERT INTO audit_logs (user_id, user_name, action, entity_type, entity_id, "
                                 "created_at) VALUES (9, 'Gone', 'update', 'pilot', 1, '2026-01-01 00:00:00')")
            conn.exec_driver_sql("UPDATE sqlite_sequence SET seq = 1 WHERE name IN ('vehicles', 'users')")
        command.upgrade(cfg, "0024_repair_id_counters")
        with Session(engine) as session:
            vehicle = Vehicle(serial_number="V-2", manufacturer="Example", model="M1")
            user = User(username="new", password_hash="x", display_name="New", role="viewer")
            session.add_all([vehicle, user])
            session.commit()
            assert vehicle.id == 8
            assert user.id == 10
    finally:
        engine.dispose()


def test_the_counter_repair_never_lowers_a_counter(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'high.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0023_flight_soft_delete")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            if conn.exec_driver_sql("UPDATE sqlite_sequence SET seq = 50 WHERE name = 'vehicles'").rowcount == 0:
                conn.exec_driver_sql("INSERT INTO sqlite_sequence (name, seq) VALUES ('vehicles', 50)")
        command.upgrade(cfg, "0024_repair_id_counters")
        with engine.begin() as conn:
            assert conn.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name = 'vehicles'").scalar() == 50
    finally:
        engine.dispose()
