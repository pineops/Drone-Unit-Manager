"""Deleting flights: the soft delete people do, and the purge that removes one.

A delete from the flights page only marks the flight deleted. It keeps the
flight, its telemetry and its photo, media and incident links, so a restore
brings all of it back. Removing a flight for good (an admin purge, and the sync
cleanups of empty and ghost flights) goes through delete_flights, so none of
them can leave incidents, plans, checklists, media, photo links or telemetry
pointing at a flight id. A flight linked to a photo on legal hold is never
removed: the hold protects the links and the flight's telemetry.
"""

from datetime import datetime, timezone

from fastapi import HTTPException

from app.models.flight import Flight
from app.services.audit_capture import delete_recorded

# The most flights one bulk delete may take: one page of the flights list.
BULK_DELETE_MAX = 100
FLIGHT_HELD = (
    "This flight is linked to a photo on legal hold. Release the hold before purging the flight."
)


def held_flight_ids(db, ids: list[int]) -> set[int]:
    """The ids among ``ids`` of flights linked to a photo on legal hold."""
    if not ids:
        return set()
    from app.models.photo import Photo, PhotoFlight
    rows = (db.query(PhotoFlight.flight_id).join(Photo, Photo.id == PhotoFlight.photo_id)
            .filter(PhotoFlight.flight_id.in_(ids), Photo.legal_hold.is_(True)).distinct())
    return {flight_id for (flight_id,) in rows}


def soft_delete_flights(flights: list[Flight], user) -> None:
    """Mark ``flights`` deleted by ``user``. Their telemetry and links stay."""
    # Naive UTC through UTCDateTime, as every server-stamped time.
    now = datetime.now(timezone.utc)
    for flight in flights:
        flight.deleted_at = now
        flight.deleted_by_id = user.id


def restore_flight(flight: Flight) -> None:
    """Bring a deleted flight back, with its telemetry and links.

    Raises:
        HTTPException: 409 when the flight is not deleted.
    """
    if flight.deleted_at is None:
        raise HTTPException(409, "This flight is not deleted.")
    flight.deleted_at = None
    flight.deleted_by_id = None


def check_flight_purgeable(db, flight: Flight) -> None:
    """Refuse a purge unless the flight is already deleted and holds no
    evidence on legal hold.

    Raises:
        HTTPException: 409 otherwise.
    """
    if flight.deleted_at is None:
        raise HTTPException(409, "Delete this flight before purging it.")
    if held_flight_ids(db, [flight.id]):
        raise HTTPException(409, FLIGHT_HELD)


def purge_flight_references(db, ids: list[int]) -> None:
    """Detach or remove rows that reference the given flights."""
    if not ids:
        return
    from app.models.incident import Incident
    from app.models.checklist import ChecklistCompletion
    from app.models.flight_approval import FlightPlan
    from app.models.media import MediaFile
    from app.models.photo import PhotoFlight
    for model, field in ((Incident, "flight_id"), (ChecklistCompletion, "flight_id"), (FlightPlan, "linked_flight_id")):
        for row in db.query(model).filter(getattr(model, field).in_(ids)).all():
            setattr(row, field, None)
    for media in db.query(MediaFile).filter(MediaFile.flight_id.in_(ids)).all():
        db.delete(media)
    # These models have no relationship to Flight, so one flush could delete the
    # flight first and break the foreign keys. Clear them before it goes.
    db.flush()
    delete_recorded(db, db.query(PhotoFlight).filter(PhotoFlight.flight_id.in_(ids)))


def purge_flight_telemetry(ids: list[int]) -> None:
    """Remove telemetry for the given flights. Call AFTER the main commit: the
    telemetry lives in its own database and cannot share that transaction."""
    if not ids:
        return
    from app.models.telemetry import TelemetryPoint
    from app.database import TelemetrySessionLocal
    tdb = TelemetrySessionLocal()
    try:
        tdb.query(TelemetryPoint).filter(TelemetryPoint.flight_id.in_(ids)).delete(synchronize_session=False)
        tdb.commit()
    finally:
        tdb.close()


def delete_flights(db, flights: list[Flight]) -> list[int]:
    """Delete ``flights`` for good and clear their references in the main
    database. A flight linked to a photo on legal hold is kept.

    Returns the deleted ids; the caller commits, then passes them to
    purge_flight_telemetry.
    """
    held = held_flight_ids(db, [f.id for f in flights])
    flights = [f for f in flights if f.id not in held]
    ids = [f.id for f in flights]
    purge_flight_references(db, ids)
    for flight in flights:
        db.delete(flight)
    return ids
