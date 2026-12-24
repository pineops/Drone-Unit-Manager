"""Fixes from the 4.1.0 review: date limits, export job pruning, email keys,
and restoring a backup made before 4.1.0."""

import io
import json
import time
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from app.models.flight_approval import FlightPlan
from app.models.pilot import Pilot
from app.models.user import User, email_key
from app.routers import backup as backup_router
from app.services import email_change, jobs


def _pilot(db):
    pilot = Pilot(first_name="Plan", last_name="Pilot", status="active")
    db.add(pilot)
    db.commit()
    return pilot


@pytest.mark.parametrize("value", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:00:00-02:00"])
def test_a_plan_time_outside_the_datetime_range_is_refused(client, db, admin_headers, value):
    body = {"title": "Edge", "date_planned": value, "pilot_id": _pilot(db).id}

    resp = client.post("/api/flight-plans", headers=admin_headers, json=body)

    assert resp.status_code == 422


@pytest.mark.parametrize("url", ["/api/flight-plans", "/api/export/flight-plans/csv"])
def test_the_last_possible_date_is_a_valid_upper_bound(client, db, admin_headers, url):
    db.add(FlightPlan(title="Kept", date_planned=datetime(2026, 6, 1, 15), pilot_id=_pilot(db).id,
                      submitted_by_id=db.query(User).first().id))
    db.commit()

    resp = client.get(url, headers=admin_headers, params={"date_from": "0001-01-01", "date_to": "9999-12-31"})

    assert resp.status_code == 200, resp.text
    assert "Kept" in resp.text


def test_a_kept_job_survives_pruning_until_released():
    kept = jobs.start("backup_export", lambda: {"n": 1}, kept=True)
    deadline = time.monotonic() + 5
    while jobs.get(kept)["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    for _ in range(jobs.MAX_KEPT + 5):
        jobs.start("demo", lambda: {})
    time.sleep(0.2)
    jobs.start("demo", lambda: {})
    assert jobs.get(kept) is not None

    jobs.release(kept)
    time.sleep(0.2)
    for _ in range(jobs.MAX_KEPT + 5):
        jobs.start("demo", lambda: {})
    time.sleep(0.2)
    jobs.start("demo", lambda: {})
    assert jobs.get(kept) is None


def test_the_email_key_folds_only_the_letters_the_index_folds():
    assert email_key("  Alice@Example.TEST ") == "alice@example.test"
    assert email_key("Élodie@Example.test") == "Élodie@example.test"


def test_an_address_with_a_capital_accented_letter_is_found_as_stored(db, admin_user, pilot_user):
    # SQLite's lower() leaves É as it is; the check must agree, or a second
    # account on the address got past it and failed on the unique index.
    pilot_user.email = "Élodie@example.test"
    db.commit()

    assert email_change.address_taken(db, "Élodie@example.test", admin_user.id)
    assert email_change.address_taken(db, "élodie@EXAMPLE.test", admin_user.id) is False


def test_plan_times_from_a_4_0_backup_are_read_as_its_local_time():
    tables = {"settings": [{"key": "display_timezone", "value": "America/Chicago"}]}
    zone = backup_router._legacy_plan_zone("4.0.0", tables)
    assert zone == ZoneInfo("America/Chicago")
    assert backup_router._legacy_plan_zone("4.1.0", tables) is None
    assert backup_router._legacy_plan_zone(None, tables) == ZoneInfo("America/Chicago")

    rows = [{"id": 1, "date_planned": datetime(2026, 12, 23, 9, 0)}]
    out = backup_router._prepare_restore_rows(None, "flight_plans", rows, plan_zone=zone)

    # 09:00 Central Standard Time is 15:00 UTC.
    assert out[0]["date_planned"] == datetime(2026, 12, 23, 15, 0)


def test_plan_times_from_a_4_1_backup_are_left_as_they_are():
    rows = [{"id": 1, "date_planned": datetime(2026, 12, 23, 15, 0)}]

    out = backup_router._prepare_restore_rows(None, "flight_plans", rows, plan_zone=None)

    assert out[0]["date_planned"] == datetime(2026, 12, 23, 15, 0)


def _backup_zip(users):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(backup_router.MANIFEST_FILE, json.dumps({"app_version": "4.0.0", "export_date": "2026-12-01"}))
        zf.writestr(backup_router.DATABASE_FILE, json.dumps({"users": users}))
    buf.seek(0)
    return zipfile.ZipFile(buf)


def test_a_backup_whose_accounts_share_an_address_is_refused_by_id(db):
    zf = _backup_zip([
        {"id": 3, "username": "a", "email": "Shared@example.test"},
        {"id": 7, "username": "b", "email": "shared@example.test"},
        {"id": 9, "username": "c", "email": ""},
        {"id": 11, "username": "d", "email": None},
    ])

    with pytest.raises(HTTPException) as exc:
        backup_router._restore_zip(db, zf, "admin", "", backup_router.CONFIRM_RESTORE_TEXT)

    assert exc.value.status_code == 409
    assert "users 3, 7" in exc.value.detail
    assert "example.test" not in exc.value.detail


# Second review ---------------------------------------------------------------

def test_a_local_time_the_clocks_skip_is_refused(client, db, admin_headers):
    from app.models.setting import Setting
    db.add(Setting(key="display_timezone", value="America/Chicago"))
    db.commit()
    pilot_id = _pilot(db).id

    skipped = client.post("/api/flight-plans", headers=admin_headers,
                          json={"title": "Gap", "date_planned": "2026-03-08T02:30", "pilot_id": pilot_id})
    after = client.post("/api/flight-plans", headers=admin_headers,
                        json={"title": "After", "date_planned": "2026-03-08T03:30", "pilot_id": pilot_id})
    repeated = client.post("/api/flight-plans", headers=admin_headers,
                           json={"title": "Fall", "date_planned": "2026-11-01T01:30", "pilot_id": pilot_id})

    assert skipped.status_code == 422
    assert "skip" in skipped.json()["detail"]
    assert after.status_code == 200
    assert after.json()["date_planned"] == "2026-03-08T08:30:00Z"
    # The autumn hour that happens twice is accepted, as its first time.
    assert repeated.status_code == 200
    assert repeated.json()["date_planned"] == "2026-11-01T06:30:00Z"


def test_the_last_day_still_ends_at_local_midnight_east_of_utc():
    from datetime import date, timezone
    from sqlalchemy import column
    from app.services.local_time import stamped_on_or_before

    clause = stamped_on_or_before(column("t"), date.max, ZoneInfo("Europe/Paris"))

    bound = clause.right.value
    assert bound == datetime(9999, 12, 31, 23, 0, tzinfo=timezone.utc)


def test_a_session_ended_by_a_reset_mid_request_makes_no_key(client, db, admin_user, admin_headers, monkeypatch):
    from app.models.api_token import ApiToken
    from app.models.user_session import UserSession
    from app.routers import api_tokens as tokens_router

    checks = tokens_router._problems

    def reset_meanwhile(session, admin, data):
        # The request signed in; a password reset ends the session before the key is written.
        session.query(UserSession).filter(UserSession.user_id == admin.id).delete()
        session.commit()
        return checks(session, admin, data)

    monkeypatch.setattr(tokens_router, "_problems", reset_meanwhile)

    resp = client.post("/api/api-tokens", headers=admin_headers,
                       json={"name": "late", "permissions": {"flights.view": "yes"}})

    assert resp.status_code == 401
    db.expire_all()
    assert db.query(ApiToken).count() == 0
