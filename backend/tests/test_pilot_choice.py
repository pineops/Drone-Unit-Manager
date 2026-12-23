"""A user below All on edit may only put flights and plans on their own pilot.

Edit already refused reassigning a flight's pilot below All; create did not, so
a pilot could log a flight, already marked pilot-confirmed, on someone else's
record. Flight plans had the same gap on create and on edit.
"""

from app.models.flight import Flight
from app.models.flight_approval import FlightPlan
from app.models.pilot import Pilot

FLIGHTS_URL = "/api/flights"
PLANS_URL = "/api/flight-plans"


def _other_pilot(db):
    other = Pilot(first_name="Other", last_name="Pilot")
    db.add(other)
    db.commit()
    return other


def _plan(pilot_id):
    return {"title": "Survey", "date_planned": "2026-06-01T10:00:00", "pilot_id": pilot_id}


def test_pilot_cannot_create_a_flight_for_another_pilot(client, db, pilot_headers, linked_pilot):
    other = _other_pilot(db)
    resp = client.post(FLIGHTS_URL, headers=pilot_headers, json={"date": "2026-06-01", "pilot_id": other.id})
    assert resp.status_code == 403
    assert db.query(Flight).count() == 0


def test_pilot_can_create_a_flight_for_their_own_pilot(client, pilot_headers, linked_pilot):
    resp = client.post(FLIGHTS_URL, headers=pilot_headers, json={"date": "2026-06-01", "pilot_id": linked_pilot.id})
    assert resp.status_code == 200, resp.text
    assert resp.json()["pilot_id"] == linked_pilot.id


def test_pilot_can_create_an_unassigned_flight(client, pilot_headers, linked_pilot):
    resp = client.post(FLIGHTS_URL, headers=pilot_headers, json={"date": "2026-06-01"})
    assert resp.status_code == 200, resp.text


def test_unlinked_pilot_cannot_create_a_flight_for_a_pilot(client, db, pilot_headers):
    other = _other_pilot(db)
    resp = client.post(FLIGHTS_URL, headers=pilot_headers, json={"date": "2026-06-01", "pilot_id": other.id})
    assert resp.status_code == 403


def test_supervisor_can_create_a_flight_for_any_pilot(client, db, supervisor_headers):
    other = _other_pilot(db)
    resp = client.post(FLIGHTS_URL, headers=supervisor_headers, json={"date": "2026-06-01", "pilot_id": other.id})
    assert resp.status_code == 200, resp.text


def test_pilot_cannot_submit_a_plan_for_another_pilot(client, db, pilot_headers, linked_pilot):
    other = _other_pilot(db)
    resp = client.post(PLANS_URL, headers=pilot_headers, json=_plan(other.id))
    assert resp.status_code == 403
    assert db.query(FlightPlan).count() == 0


def test_pilot_can_submit_a_plan_for_their_own_pilot(client, pilot_headers, linked_pilot):
    resp = client.post(PLANS_URL, headers=pilot_headers, json=_plan(linked_pilot.id))
    assert resp.status_code == 200, resp.text


def test_pilot_cannot_move_their_plan_to_another_pilot(client, db, pilot_headers, linked_pilot):
    other = _other_pilot(db)
    plan_id = client.post(PLANS_URL, headers=pilot_headers, json=_plan(linked_pilot.id)).json()["id"]
    resp = client.patch(f"{PLANS_URL}/{plan_id}", headers=pilot_headers, json={"pilot_id": other.id})
    assert resp.status_code == 403
    db.expire_all()
    assert db.get(FlightPlan, plan_id).pilot_id == linked_pilot.id


def test_pilot_edit_that_echoes_the_current_pilot_is_allowed(client, pilot_headers, linked_pilot):
    plan_id = client.post(PLANS_URL, headers=pilot_headers, json=_plan(linked_pilot.id)).json()["id"]
    resp = client.patch(f"{PLANS_URL}/{plan_id}", headers=pilot_headers,
                        json={"pilot_id": linked_pilot.id, "title": "Survey 2"})
    assert resp.status_code == 200, resp.text


def test_supervisor_can_submit_a_plan_for_any_pilot(client, db, supervisor_headers):
    other = _other_pilot(db)
    resp = client.post(PLANS_URL, headers=supervisor_headers, json=_plan(other.id))
    assert resp.status_code == 200, resp.text
