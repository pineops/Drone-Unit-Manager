"""Flight plan times are stored as UTC moments (migration 0026).

A time sent with an offset is that moment. One sent without (an older API
client) is the unit's local wall-clock time in the display zone. Replies
carry the zone, and date filters use local days.
"""

from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

import app.config
from app.models.flight_approval import FlightPlan
from app.models.pilot import Pilot
from app.models.setting import Setting

PLANS_URL = "/api/flight-plans"
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def _chicago(db):
    db.add(Setting(key="display_timezone", value="America/Chicago"))
    db.commit()


def _pilot(db):
    pilot = Pilot(first_name="Plan", last_name="Pilot", status="active")
    db.add(pilot)
    db.commit()
    return pilot


def _stored(db, plan_id):
    db.expire_all()
    return db.get(FlightPlan, plan_id).date_planned


def test_a_time_with_an_offset_is_stored_as_that_moment(client, db, admin_headers):
    _chicago(db)
    body = {"title": "Survey", "date_planned": "2026-06-01T15:00:00.000Z", "pilot_id": _pilot(db).id}

    resp = client.post(PLANS_URL, headers=admin_headers, json=body)

    assert resp.status_code == 200, resp.text
    assert resp.json()["date_planned"] == "2026-06-01T15:00:00Z"
    assert _stored(db, resp.json()["id"]).isoformat() == "2026-06-01T15:00:00+00:00"


def test_a_time_without_a_zone_is_the_units_local_time(client, db, admin_headers):
    _chicago(db)
    body = {"title": "Survey", "date_planned": "2026-01-15T10:00", "pilot_id": _pilot(db).id}

    resp = client.post(PLANS_URL, headers=admin_headers, json=body)

    assert resp.status_code == 200, resp.text
    # 10:00 Central Standard Time is 16:00 UTC.
    assert _stored(db, resp.json()["id"]).isoformat() == "2026-01-15T16:00:00+00:00"


def test_the_date_filter_uses_local_days(client, db, admin_user, admin_headers):
    _chicago(db)
    pilot = _pilot(db)
    # 03:30 UTC on 2 June is 22:30 on 1 June in Chicago.
    db.add(FlightPlan(title="Late", date_planned=datetime(2026, 6, 2, 3, 30), pilot_id=pilot.id,
                      submitted_by_id=admin_user.id))
    db.commit()

    first = client.get(PLANS_URL, headers=admin_headers, params={"date_from": "2026-06-01", "date_to": "2026-06-01"})
    second = client.get(PLANS_URL, headers=admin_headers, params={"date_from": "2026-06-02", "date_to": "2026-06-02"})

    assert [p["title"] for p in first.json()] == ["Late"]
    assert second.json() == []


def _config(url):
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_the_migration_reads_stored_times_as_local_and_back(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'plans.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0025_unique_user_email")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO settings (key, value) VALUES ('display_timezone', 'America/Chicago')")
            for title, when in (("Winter", "2026-01-15 10:00:00.000000"), ("Summer", "2026-07-15 10:00:00.000000")):
                conn.exec_driver_sql(
                    "INSERT INTO flight_plans (title, date_planned, pilot_id, submitted_by_id, status, "
                    "checklist_completed, created_at, updated_at) "
                    "VALUES (?, ?, 1, 1, 'pending', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')", (title, when))
        command.upgrade(cfg, "0026_flight_plan_times_utc")
        with engine.begin() as conn:
            got = dict(conn.exec_driver_sql("SELECT title, date_planned FROM flight_plans").all())
        # Standard time is UTC-6, daylight time UTC-5.
        assert got == {"Winter": "2026-01-15 16:00:00.000000", "Summer": "2026-07-15 15:00:00.000000"}
        command.downgrade(cfg, "0025_unique_user_email")
        with engine.begin() as conn:
            got = dict(conn.exec_driver_sql("SELECT title, date_planned FROM flight_plans").all())
        assert got == {"Winter": "2026-01-15 10:00:00.000000", "Summer": "2026-07-15 10:00:00.000000"}
    finally:
        engine.dispose()
