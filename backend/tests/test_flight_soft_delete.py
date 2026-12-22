"""Flight soft delete: a deleted flight leaves every list, total, report, export
and analytics endpoint, and a restore brings it back everywhere.

The sweep takes each endpoint's answer with one live flight, adds a second
flight (its own pilot, aircraft, battery, sensor and attachment, so every
endpoint can see it), deletes it, and expects the first answer again. A
restore must then give the answer with both flights. The endpoint list was
built by searching the app for every query on the flights table; only sync and
import dedupe, the Deleted view, restore and purge read deleted flights.
"""

from datetime import date, datetime, timedelta

import pytest

from app.models.attachment import Attachment
from app.models.battery import Battery
from app.models.flight import Flight
from app.models.photo import Photo, PhotoFlight, PhotoIncident
from app.models.pilot import Pilot
from app.models.sensor import SensorPackage
from app.models.telemetry import TelemetryPoint
from app.models.incident import Incident
from app.models.vehicle import Vehicle
from app.services import email_digest

FLIGHTS = "/api/flights"
MARKER = "Sweepmarker"
# Values that change on every read or save, not with the flights in view.
VOLATILE_KEYS = {"updated_at", "created_at", "cache_age_seconds"}


def _flight(db, pilot, vehicle, *, serial, purpose, seconds, when):
    flight = Flight(
        pilot_id=pilot.id, vehicle_id=vehicle.id, date=when,
        takeoff_time=datetime.combine(when, datetime.min.time()) + timedelta(hours=15),
        duration_seconds=seconds, purpose=purpose, review_status="needs_review",
        battery_serial=f"BAT-{serial}", sensor_package=f"SEN-{serial}", attachment_top=f"ATT-{serial}",
        external_id=f"EXT-{serial}", case_number=f"CASE-{serial}", max_altitude_m=40.0, max_speed_mps=9.0,
        takeoff_lat=8.5, takeoff_lon=-12.5,
    )
    db.add(flight)
    db.commit()
    return flight


def _equipment(db, serial):
    battery = Battery(serial_number=f"BAT-{serial}")
    sensor = SensorPackage(serial_number=f"SEN-{serial}")
    attachment = Attachment(serial_number=f"ATT-{serial}")
    db.add_all([battery, sensor, attachment])
    db.commit()
    return battery, sensor, attachment


@pytest.fixture
def scene(db):
    """One live flight. Returns the ids the sweep needs."""
    when = date.today() - timedelta(days=3)
    first_pilot = Pilot(first_name="Avery", last_name="Example", status="active")
    second_pilot = Pilot(first_name="Blake", last_name="Example", status="active")
    first_vehicle = Vehicle(serial_number="VEH-1", manufacturer="Maker", model="M1")
    second_vehicle = Vehicle(serial_number="VEH-2", manufacturer="Maker", model="M2")
    db.add_all([first_pilot, second_pilot, first_vehicle, second_vehicle])
    db.commit()
    _flight(db, first_pilot, first_vehicle, serial="1", purpose="Training", seconds=600, when=when)
    battery, sensor, attachment = _equipment(db, "2")
    return {
        "when": when, "pilot": second_pilot, "vehicle": second_vehicle,
        "pilot_id": second_pilot.id, "vehicle_id": second_vehicle.id,
        "battery_id": battery.id, "sensor_id": sensor.id, "attachment_id": attachment.id,
    }


def _gets(s) -> list[str]:
    start, end = s["when"] - timedelta(days=10), s["when"] + timedelta(days=10)
    return [
        FLIGHTS, f"{FLIGHTS}/count", f"{FLIGHTS}/review",
        "/api/dashboard/stats", "/api/dashboard/trends", "/api/dashboard/activity-by-month",
        "/api/dashboard/top-pilots-30d", "/api/dashboard/top-vehicles-30d",
        "/api/dashboard/analytics/flights-by-purpose", "/api/dashboard/analytics/flights-by-year",
        "/api/dashboard/analytics/flights-by-year-purpose", "/api/dashboard/analytics/flights-by-pilot",
        "/api/dashboard/analytics/avg-duration-by-year", "/api/dashboard/analytics/monthly-flights",
        "/api/dashboard/analytics/vehicle-hours", "/api/dashboard/analytics/pilot-hours",
        f"/api/dashboard/analytics/pilot-performance/{s['pilot_id']}",
        "/api/dashboard/analytics/fleet-health", "/api/dashboard/compliance",
        "/api/vehicles", f"/api/vehicles/{s['vehicle_id']}/stats", f"/api/pilots/{s['pilot_id']}/stats",
        f"/api/batteries/{s['battery_id']}/stats", f"/api/batteries/{s['battery_id']}/flights",
        f"/api/batteries/{s['battery_id']}/pilots",
        f"/api/sensors/{s['sensor_id']}/stats", f"/api/sensors/{s['sensor_id']}/flights",
        f"/api/sensors/{s['sensor_id']}/pilots",
        f"/api/attachments/{s['attachment_id']}/stats", f"/api/attachments/{s['attachment_id']}/flights",
        f"/api/attachments/{s['attachment_id']}/pilots",
        f"/api/calendar?start={start}&end={end}", f"/api/search?q={MARKER}",
        "/api/export/flights/csv", "/api/export/vehicles/csv",
    ]


REPORTS = ["flight_summary", "pilot_hours", "equipment_utilization", "pilot_activity_summary",
           "annual_unit_report", "per_pilot_annual_review"]


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _answer(resp):
    assert resp.status_code == 200, f"{resp.request.url}: {resp.status_code} {resp.text[:300]}"
    if resp.headers.get("content-type", "").startswith("application/json"):
        return _strip(resp.json())
    return resp.text


def _snapshot(client, headers, s) -> dict:
    answers = {path: _answer(client.get(path, headers=headers)) for path in _gets(s)}
    year = s["when"].year
    for report in REPORTS:
        body = {"report_type": report, "date_from": f"{year - 1}-01-01", "date_to": f"{year + 1}-12-31"}
        answers[f"report {report}"] = _answer(client.post("/api/reports/generate", headers=headers, json=body))
    return answers


def _differences(expected: dict, actual: dict) -> list[str]:
    return sorted(name for name in expected if expected[name] != actual[name])


def test_deleted_flight_leaves_every_endpoint_and_restore_brings_it_back(client, db, admin_headers, scene):
    before = _snapshot(client, admin_headers, scene)
    second = _flight(db, scene["pilot"], scene["vehicle"], serial="2", purpose=MARKER, seconds=4321,
                     when=scene["when"])
    with_second = _snapshot(client, admin_headers, scene)
    # Every endpoint in the sweep sees the second flight, or the sweep proves nothing.
    assert _differences(before, with_second) == sorted(before), "endpoints blind to the second flight"

    assert client.delete(f"{FLIGHTS}/{second.id}", headers=admin_headers).status_code == 200
    assert _differences(before, _snapshot(client, admin_headers, scene)) == []

    assert client.post(f"{FLIGHTS}/{second.id}/restore", headers=admin_headers).status_code == 200
    assert _differences(with_second, _snapshot(client, admin_headers, scene)) == []


def test_deleted_flight_is_out_of_reach_by_id(client, db, telemetry_db, admin_headers, scene):
    second = _flight(db, scene["pilot"], scene["vehicle"], serial="2", purpose=MARKER, seconds=60,
                     when=scene["when"])
    telemetry_db.add(TelemetryPoint(flight_id=second.id, timestamp_ms=0, lat=8.5, lon=-12.5, altitude_m=1.0))
    telemetry_db.commit()
    paths = [f"{FLIGHTS}/{second.id}", f"/api/telemetry/flight/{second.id}",
             f"/api/export/flights/{second.id}/gpx", f"/api/export/flights/{second.id}/kml"]
    assert all(client.get(p, headers=admin_headers).status_code == 200 for p in paths)

    client.delete(f"{FLIGHTS}/{second.id}", headers=admin_headers)

    for path in paths:
        assert client.get(path, headers=admin_headers).status_code == 404, path
    assert client.patch(f"{FLIGHTS}/{second.id}", headers=admin_headers, json={"notes": "x"}).status_code == 404


def test_email_digest_counts_only_live_flights(db, scene):
    second = _flight(db, scene["pilot"], scene["vehicle"], serial="2", purpose=MARKER, seconds=60,
                     when=scene["when"])
    assert email_digest._build_needs_review(db) == [{"count": 2}]
    second.deleted_at = datetime(2026, 1, 1)
    db.commit()
    assert email_digest._build_needs_review(db) == [{"count": 1}]


# The Deleted view, restore and purge ----------------------------------------------

def _deleted_flight(db, scene, **extra):
    flight = _flight(db, scene["pilot"], scene["vehicle"], serial="2", purpose=MARKER, seconds=60,
                     when=scene["when"])
    for key, value in extra.items():
        setattr(flight, key, value)
    flight.deleted_at = datetime(2026, 1, 1)
    db.commit()
    return flight


def test_deleted_view_lists_deleted_flights(client, db, admin_headers, admin_user, scene):
    flight = _deleted_flight(db, scene, deleted_by_id=admin_user.id)

    rows = client.get(f"{FLIGHTS}/deleted", headers=admin_headers).json()

    assert [r["id"] for r in rows] == [flight.id]
    assert rows[0]["deleted_by"] == admin_user.display_name
    assert rows[0]["pilot_name"] == "Blake Example"
    assert rows[0]["legal_hold"] is False


def test_pilot_cannot_see_the_deleted_view(client, pilot_headers):
    assert client.get(f"{FLIGHTS}/deleted", headers=pilot_headers).status_code == 403


def test_restore_of_a_live_flight_is_refused(client, db, admin_headers, scene):
    live = db.query(Flight).first()
    assert client.post(f"{FLIGHTS}/{live.id}/restore", headers=admin_headers).status_code == 409


def test_purge_needs_admin_and_a_prior_delete(client, db, admin_headers, supervisor_headers, scene):
    live = db.query(Flight).first()
    assert client.delete(f"{FLIGHTS}/{live.id}/purge", headers=admin_headers).status_code == 409

    flight_id = _deleted_flight(db, scene).id
    assert client.delete(f"{FLIGHTS}/{flight_id}/purge", headers=supervisor_headers).status_code == 403
    assert client.delete(f"{FLIGHTS}/{flight_id}/purge", headers=admin_headers).status_code == 200
    db.expire_all()
    assert db.get(Flight, flight_id) is None


def test_a_hold_that_lands_during_the_purge_is_refused_and_not_logged(
        client, db, admin_headers, scene, monkeypatch):
    """The purgeable check passes, then a hold lands before the delete: the
    flight stays, and neither the answer nor the audit log claims a purge."""
    from app.models.audit_log import AuditLog
    from app.services import flight_delete
    flight_id = _deleted_flight(db, scene).id
    calls = []

    def held_on_second_look(db, ids):
        calls.append(ids)
        return set() if len(calls) == 1 else set(ids)

    monkeypatch.setattr(flight_delete, "held_flight_ids", held_on_second_look)

    resp = client.delete(f"{FLIGHTS}/{flight_id}/purge", headers=admin_headers)

    assert resp.status_code == 409
    assert resp.json()["detail"] == flight_delete.FLIGHT_HELD
    db.expire_all()
    assert db.get(Flight, flight_id) is not None
    assert db.query(AuditLog).filter_by(action="purge").count() == 0


def _held_photo(db):
    photo = Photo(filename="h.png", original_filename="h.png", mime_type="image/png", legal_hold=True)
    db.add(photo)
    db.commit()
    return photo


def test_flight_linked_to_held_evidence_cannot_be_purged(client, db, telemetry_db, admin_headers, scene):
    flight = _deleted_flight(db, scene)
    photo = _held_photo(db)
    db.add(PhotoFlight(photo_id=photo.id, flight_id=flight.id))
    db.commit()
    telemetry_db.add(TelemetryPoint(flight_id=flight.id, timestamp_ms=0, altitude_m=1.0))
    telemetry_db.commit()

    resp = client.delete(f"{FLIGHTS}/{flight.id}/purge", headers=admin_headers)

    assert resp.status_code == 409
    assert "legal hold" in resp.json()["detail"]
    db.expire_all()
    assert db.get(Flight, flight.id) is not None
    assert db.query(PhotoFlight).filter(PhotoFlight.flight_id == flight.id).count() == 1
    telemetry_db.expire_all()
    assert telemetry_db.query(TelemetryPoint).filter(TelemetryPoint.flight_id == flight.id).count() == 1
    assert client.get(f"{FLIGHTS}/deleted", headers=admin_headers).json()[0]["legal_hold"] is True


def test_incident_linked_to_held_evidence_cannot_be_deleted(client, db, admin_headers):
    incident = Incident(date=date(2026, 1, 1), title="I", severity="minor", category="other", description="d")
    db.add(incident)
    db.commit()
    photo = _held_photo(db)
    db.add(PhotoIncident(photo_id=photo.id, incident_id=incident.id))
    db.commit()

    resp = client.delete(f"/api/incidents/{incident.id}", headers=admin_headers)

    assert resp.status_code == 409
    db.expire_all()
    assert db.get(Incident, incident.id) is not None
    assert db.query(PhotoIncident).count() == 1


def test_bulk_delete_is_capped(client, admin_headers):
    resp = client.post(f"{FLIGHTS}/bulk-delete", headers=admin_headers, json={"flight_ids": list(range(1, 102))})

    assert resp.status_code == 422


def test_sync_dedupe_still_sees_a_deleted_flight(db, scene):
    """Import dedupe matches a deleted flight, so a deleted flight is not imported again."""
    from app.services import flight_log_import

    flight = _deleted_flight(db, scene)

    assert flight_log_import._check_duplicate_by_external_id({"external_id": flight.external_id}, db) is not None
