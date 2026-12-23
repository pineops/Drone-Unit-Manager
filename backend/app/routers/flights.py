from collections import Counter
from datetime import date
from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from app.constants import FLIGHT_NOT_FOUND, UTC_OFFSET
from app.models.flight import Flight, FlightPurpose
from app.models.pilot import Pilot
from app.models.vehicle import Vehicle
from app.deps import DBSession, CurrentUser, AdminUser, SessionAdmin
from app.models.user import User
from app.routers.auth import require_permission
from app.responses import responses
from app.services.audit import log_action
from app.services.audit_capture import update_recorded
from app.services.operating_cost import estimate_operating_cost
from app.services.flight_delete import (
    BULK_DELETE_MAX, FLIGHT_HELD, check_flight_purgeable, delete_flights, held_flight_ids, purge_flight_telemetry,
    restore_flight, soft_delete_flights,
)
from app.services.flight_scope import live_flight_clause
from app.services.flight_track import fill_track_fields
from app.services import permissions as permissions_service
from app.services.local_time import display_zone, local_flight_date
from app.schemas.flight import (
    FlightCreate, FlightUpdate, FlightOut,
    FlightPurposeCreate, FlightPurposeOut,
    FlightBulkUpdate,
)

router = APIRouter(prefix="/api/flights", tags=["flights"])

EDIT_KEY = "flights.edit"
DELETE_KEY = "flights.delete"
REVIEW_KEY = "flights.review"
NEEDS_REVIEW = "needs_review"
REVIEWED = "reviewed"

ViewUser = Annotated[User, Depends(require_permission("flights.view"))]
ReviewUser = Annotated[User, Depends(require_permission(REVIEW_KEY))]
DeleteUser = Annotated[User, Depends(require_permission(DELETE_KEY))]


def _refresh_capable_providers() -> set[str]:
    """Registered providers that can look up a single flight's live detail.

    A provider is refresh-capable only if it implements get_flight_detail; the
    abstract base does not, so a sync-only provider is excluded automatically.
    """
    from app.integrations import registry
    capable = set()
    for name in registry.list_providers():
        if hasattr(registry.get_provider(name), "get_flight_detail"):
            capable.add(name)
    return capable


def _refresh_provider_name(flight: Flight) -> str | None:
    """The provider that can refresh this flight, following the drone.

    The drone's own provider wins over the flight's import source, so a Skydio
    vehicle whose flights arrived through Airdata or Excel still refreshes,
    while a BRINC flight (no live API) does not. Falls back to the vehicle
    manufacturer, then the flight's recorded provider.
    """
    capable = _refresh_capable_providers()
    candidates = []
    if flight.vehicle:
        if flight.vehicle.api_provider:
            candidates.append(flight.vehicle.api_provider)
        if flight.vehicle.manufacturer:
            candidates.append(flight.vehicle.manufacturer)
    if flight.api_provider:
        candidates.append(flight.api_provider)
    for candidate in candidates:
        name = candidate.strip().lower()
        if name in capable:
            return name
    return None


def _flight_to_out(flight: Flight) -> FlightOut:
    pilot_name = None
    if flight.pilot:
        pilot_name = f"{flight.pilot.first_name} {flight.pilot.last_name}".strip()
    vehicle_name = None
    if flight.vehicle:
        vehicle_name = flight.vehicle.nickname or f"{flight.vehicle.manufacturer} {flight.vehicle.model}"
    can_refresh = bool(flight.external_id) and _refresh_provider_name(flight) is not None
    return FlightOut.model_validate({
        **flight.__dict__,
        "pilot_name": pilot_name,
        "vehicle_name": vehicle_name,
        "can_refresh": can_refresh,
        "operating_cost_estimate": estimate_operating_cost(flight),
    })


def _flight_name(flight: Flight) -> str:
    return f"Flight {flight.external_id or flight.id}"


def _flight_or_404(db, flight_id: int) -> Flight:
    """The flight whether deleted or not, for the restore and purge routes."""
    flight = db.query(Flight).filter(Flight.id == flight_id).first()
    if not flight:
        raise HTTPException(status_code=404, detail=FLIGHT_NOT_FOUND)
    return flight


def _deleted_row(flight: Flight, users_by_id: dict, held: bool) -> dict:
    """One row of the Deleted flights view."""
    who = users_by_id.get(flight.deleted_by_id)
    pilot = flight.pilot
    return {
        "id": flight.id,
        "name": _flight_name(flight),
        "date": flight.date.isoformat() if flight.date else None,
        "pilot_name": f"{pilot.first_name} {pilot.last_name}".strip() if pilot else None,
        "purpose": flight.purpose,
        "deleted_at": flight.deleted_at.isoformat() if flight.deleted_at else None,
        "deleted_by": who.display_name if who else None,
        "legal_hold": held,
    }


def _flight_search(text: str):
    """Flights whose pilot, vehicle, purpose, location, case number or flight ID
    contains ``text``. Run in the database so a search covers every page."""
    return or_(
        (Pilot.first_name + " " + Pilot.last_name).icontains(text, autoescape=True),
        Vehicle.nickname.icontains(text, autoescape=True),
        (Vehicle.manufacturer + " " + Vehicle.model).icontains(text, autoescape=True),
        Vehicle.serial_number.icontains(text, autoescape=True),
        Flight.purpose.icontains(text, autoescape=True),
        Flight.takeoff_address.icontains(text, autoescape=True),
        Flight.case_number.icontains(text, autoescape=True),
        Flight.external_id.icontains(text, autoescape=True),
    )


# Sortable columns: the list page's headers, ordered over every flight rather
# than only the page in view. Ties fall back to newest first.
FLIGHT_SORTS = {
    "date": (Flight.date, Flight.takeoff_time),
    "pilot_name": (Pilot.first_name, Pilot.last_name),
    "vehicle_name": (func.coalesce(Vehicle.nickname, Vehicle.model),),
    "purpose": (Flight.purpose,),
    "duration_seconds": (Flight.duration_seconds,),
    "distance_m": (Flight.distance_m,),
    "review_status": (Flight.review_status,),
}


def _flight_order(sort: str, order: str) -> list:
    columns = FLIGHT_SORTS.get(sort, FLIGHT_SORTS["date"])
    direction = "asc" if order == "asc" else "desc"
    keys = [getattr(c, direction)().nulls_last() for c in columns]
    return keys + [Flight.date.desc().nulls_first(), Flight.takeoff_time.desc().nulls_first(), Flight.id.desc()]


def filtered_flights(db, pilot_id=None, vehicle_id=None, purpose=None, date_from=None,
                     date_to=None, review_status=None, search=None):
    """The Flights page's filters as a query, joined to pilot and vehicle for the
    search. Shared by the list and the CSV export so both cover the same flights.
    Deleted flights are left out."""
    filters = [live_flight_clause()]
    if pilot_id:
        filters.append(Flight.pilot_id == pilot_id)
    if vehicle_id:
        filters.append(Flight.vehicle_id == vehicle_id)
    if purpose == "__none__":
        filters.append((Flight.purpose.is_(None)) | (Flight.purpose == ""))
    elif purpose:
        filters.append(Flight.purpose == purpose)
    if date_from:
        filters.append(Flight.date >= date_from)
    if date_to:
        filters.append(Flight.date <= date_to)
    if review_status:
        filters.append(Flight.review_status == review_status)
    if search and search.strip():
        filters.append(_flight_search(search.strip()))
    return (db.query(Flight).outerjoin(Pilot, Pilot.id == Flight.pilot_id)
            .outerjoin(Vehicle, Vehicle.id == Flight.vehicle_id).filter(*filters))

@router.get("")
def list_flights(
    db: DBSession,
    user: ViewUser,
    pilot_id: int | None = None,
    vehicle_id: int | None = None,
    purpose: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    review_status: str | None = None,
    search: str | None = None,
    sort: str = "date",
    order: str = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    # 1000 is what the Analytics page asks for when it pages through every flight.
    per_page: Annotated[int, Query(ge=1, le=1000)] = 100):
    base = filtered_flights(db, pilot_id, vehicle_id, purpose, date_from, date_to, review_status, search)
    total = base.with_entities(func.count(Flight.id)).scalar()
    offset = (page - 1) * per_page
    flights = base.options(
        joinedload(Flight.pilot), joinedload(Flight.vehicle)
    ).order_by(*_flight_order(sort, order)).offset(offset).limit(per_page).all()
    return {
        "flights": [_flight_to_out(f) for f in flights],
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": ceil(total / per_page),
    }


@router.get("/count")
def count_flights(
    db: DBSession,
    user: ViewUser,
    review_status: str | None = None):
    q = db.query(func.count(Flight.id)).filter(live_flight_clause())
    if review_status:
        q = q.filter(Flight.review_status == review_status)
    return {"count": q.scalar()}


@router.get("/review", response_model=list[FlightOut])
def list_review_queue(
    db: DBSession,
    user: ViewUser,
):
    flights = db.query(Flight).options(
        joinedload(Flight.pilot), joinedload(Flight.vehicle)
    ).filter(
        live_flight_clause(), Flight.review_status == NEEDS_REVIEW
    ).order_by(Flight.date.desc(), Flight.takeoff_time.desc()).all()
    return [_flight_to_out(f) for f in flights]


@router.get("/deleted", responses=responses(401, 403))
def list_deleted_flights(db: DBSession, user: DeleteUser):
    """Deleted flights the user may restore, newest deletion first."""
    every = permissions_service.level(db, user, DELETE_KEY) == permissions_service.ALL
    flights = (db.query(Flight).options(joinedload(Flight.pilot), joinedload(Flight.vehicle))
               .filter(Flight.deleted_at.is_not(None)).order_by(Flight.deleted_at.desc()).all())
    flights = [f for f in flights if every or owns_flight(user, f)]
    user_ids = {f.deleted_by_id for f in flights if f.deleted_by_id}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    held = held_flight_ids(db, [f.id for f in flights])
    return [_deleted_row(f, users, f.id in held) for f in flights]


@router.get("/purposes/list", response_model=list[FlightPurposeOut], responses=responses(401))
def list_purposes(db: DBSession, user: CurrentUser):
    return [FlightPurposeOut.model_validate(p) for p in db.query(FlightPurpose).order_by(FlightPurpose.sort_order, FlightPurpose.name).all()]


@router.get("/purposes/usage", responses=responses(401))
def list_purposes_with_usage(db: DBSession, user: ReviewUser):
    """Purposes plus how many records reference each, for the Settings editor.

    Kept separate from /purposes/list, which every flight page calls on load and
    should not pay for these counts.

    Flight.purpose and MissionLog.reason hold the purpose NAME rather than a
    foreign key, so usage is a string match and deleting a purpose cannot
    cascade on its own.
    """
    from app.models.mission_log import MissionLog

    purposes = db.query(FlightPurpose).order_by(FlightPurpose.sort_order, FlightPurpose.name).all()

    flight_counts = dict(
        db.query(Flight.purpose, func.count(Flight.id))
          .filter(Flight.purpose.isnot(None)).group_by(Flight.purpose).all()
    )
    mission_counts = dict(
        db.query(MissionLog.reason, func.count(MissionLog.id))
          .filter(MissionLog.reason.isnot(None)).group_by(MissionLog.reason).all()
    )

    return [
        {
            "id": p.id,
            "name": p.name,
            "sort_order": p.sort_order,
            "flight_count": flight_counts.get(p.name, 0),
            "mission_count": mission_counts.get(p.name, 0),
        }
        for p in purposes
    ]


def _overdue_maintenance_warnings(db, vehicle_id: int, today: date) -> list[str]:
    from app.models.maintenance_schedule import MaintenanceSchedule

    overdue = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.entity_type == "vehicle",
        MaintenanceSchedule.entity_id == vehicle_id,
        MaintenanceSchedule.is_active.is_(True),
        MaintenanceSchedule.next_due.isnot(None),
        MaintenanceSchedule.next_due < today,
    ).all()
    return [f"Overdue maintenance: {s.name} (due {s.next_due})." for s in overdue]


def _expired_registration_warnings(db, vehicle_id: int, today: date) -> list[str]:
    from app.models.vehicle_registration import VehicleRegistration

    current_reg = db.query(VehicleRegistration).filter(
        VehicleRegistration.vehicle_id == vehicle_id,
        VehicleRegistration.is_current.is_(True),
    ).order_by(VehicleRegistration.registration_date.desc()).first()
    if current_reg and current_reg.expiry_date and current_reg.expiry_date < today:
        return [f"FAA registration expired on {current_reg.expiry_date}."]
    return []


@router.get("/preflight-check", responses=responses(401))
def preflight_check(vehicle_id: int, db: DBSession, user: ViewUser):
    """Non-blocking pre-flight readiness warnings for a vehicle: a non-active
    status, overdue active maintenance schedules, or an expired current FAA
    registration. Surfaced in the Add Flight form so the logger sees airframe
    issues without being blocked from recording a flight that already happened.
    Maintenance and registration warnings need those features' view permissions.
    """
    from app.models.vehicle import Vehicle

    today = date.today()
    warnings = []
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        return {"warnings": warnings}

    if vehicle.status and vehicle.status != "active":
        warnings.append(f"Vehicle status is '{vehicle.status}', not active.")

    if permissions_service.can(db, user, "maintenance.view"):
        warnings += _overdue_maintenance_warnings(db, vehicle_id, today)
    if permissions_service.can(db, user, "registrations.view"):
        warnings += _expired_registration_warnings(db, vehicle_id, today)

    return {"warnings": warnings}


@router.get("/{flight_id}", response_model=FlightOut, responses=responses(401, 404))
def get_flight(flight_id: int, db: DBSession, user: ViewUser):
    flight = db.query(Flight).options(
        joinedload(Flight.pilot), joinedload(Flight.vehicle)
    ).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(status_code=404, detail=FLIGHT_NOT_FOUND)
    return _flight_to_out(flight)


def _refresh_timestamps(flight: Flight, detail: dict, updated_fields: list, zone):
    """Apply timestamp fields from API detail to flight."""
    from datetime import datetime

    takeoff_str = detail.get("takeoff_time") or detail.get("start_time")
    if takeoff_str:
        try:
            takeoff = datetime.fromisoformat(str(takeoff_str).replace("Z", UTC_OFFSET))
            flight.takeoff_time = takeoff
            flight.date = local_flight_date(takeoff, zone)
            updated_fields.append("date")
        except (ValueError, AttributeError):
            pass

    landing_str = detail.get("landing_time") or detail.get("end_time")
    if landing_str:
        try:
            flight.landing_time = datetime.fromisoformat(str(landing_str).replace("Z", UTC_OFFSET))
            updated_fields.append("landing_time")
        except (ValueError, AttributeError):
            pass

    duration = detail.get("duration_seconds") or detail.get("duration")
    if duration is not None:
        flight.duration_seconds = int(float(duration))
        updated_fields.append("duration")
    elif flight.takeoff_time and flight.landing_time:
        flight.duration_seconds = int((flight.landing_time - flight.takeoff_time).total_seconds())
        updated_fields.append("duration")


def _refresh_location_and_metrics(flight: Flight, detail: dict, updated_fields: list):
    """Apply location, speed, altitude, distance from API detail to flight."""
    for api_key, fld in [
        ("takeoff_latitude", "takeoff_lat"), ("takeoff_longitude", "takeoff_lon"),
        ("landing_latitude", "landing_lat"), ("landing_longitude", "landing_lon"),
    ]:
        val = detail.get(api_key) or detail.get(fld)
        if val is not None:
            setattr(flight, fld, val)
            updated_fields.append(fld)

    addr = detail.get("takeoff_address") or detail.get("location") or detail.get("address")
    if addr:
        flight.takeoff_address = str(addr)
        updated_fields.append("address")

    for api_key, fld in [
        ("max_altitude_m", "max_altitude_m"), ("max_speed_mps", "max_speed_mps"),
        ("distance_m", "distance_m"),
    ]:
        val = detail.get(api_key) or detail.get(fld.removesuffix("_mps").removesuffix("_m"))
        if val is not None:
            setattr(flight, fld, val)
            updated_fields.append(fld)


def _refresh_pilot(flight: Flight, detail: dict, db, updated_fields: list):
    """Match pilot by email or name from API detail."""
    from app.models.pilot import Pilot
    from app.services.sync_manager import _match_pilot

    if flight.pilot_id:
        return
    user_email = detail.get("user_email")
    if user_email:
        pilot = db.query(Pilot).filter(
            Pilot.email.ilike(str(user_email)),
            Pilot.status == "active",
        ).first()
        if pilot:
            flight.pilot_id = pilot.id
            updated_fields.append("pilot")
    if not flight.pilot_id:
        pilot_name = detail.get("pilot_name") or detail.get("operator_name") or detail.get("user_name")
        if pilot_name:
            flight.pilot_id = _match_pilot(db, pilot_name)
            if flight.pilot_id:
                updated_fields.append("pilot")


def _apply_attachments(flight: Flight, attachments, updated_fields: list):
    """Map API mount-point attachments onto the flight's top/bottom/left/right fields."""
    if not isinstance(attachments, list):
        return
    mount_map = {"TOP": "attachment_top", "BOTTOM": "attachment_bottom",
                 "LEFT": "attachment_left", "RIGHT": "attachment_right"}
    for att in attachments:
        if not isinstance(att, dict):
            continue
        fld = mount_map.get(att.get("mount_point", "").upper())
        if fld:
            label = f"{att.get('attachment_type', '')} ({att.get('attachment_serial', '')})"
            setattr(flight, fld, label.strip())
            updated_fields.append(fld)


def _apply_battery_sensor(flight: Flight, detail: dict, updated_fields: list):
    """Fill battery_serial / sensor_package from the API detail's nested or string
    forms, only when the flight does not already have that value."""
    from app.integrations.skydio import _clean_serial, _to_str

    battery = detail.get("battery")
    if isinstance(battery, dict) and not flight.battery_serial:
        flight.battery_serial = _clean_serial(
            battery.get("battery_serial") or battery.get("serial_number") or _to_str(battery))
        updated_fields.append("battery_serial")
    elif isinstance(battery, str) and not flight.battery_serial:
        flight.battery_serial = _clean_serial(battery)
        updated_fields.append("battery_serial")

    sensor = detail.get("sensor_package")
    if isinstance(sensor, dict) and not flight.sensor_package:
        flight.sensor_package = sensor.get("sensor_package_serial") or sensor.get("serial_number") or _to_str(sensor)
        updated_fields.append("sensor_package")


def _refresh_equipment(flight: Flight, detail: dict, updated_fields: list):
    """Apply equipment fields (battery, sensor, attachments, carrier) from API detail."""
    from app.integrations.skydio import _clean_serial, _to_str

    for api_key, fld, convert in [
        ("battery_serial", "battery_serial", _clean_serial), ("sensor_package", "sensor_package", _to_str),
        ("carrier", "carrier", _to_str),
    ]:
        val = detail.get(api_key)
        if val is not None:
            setattr(flight, fld, convert(val))
            updated_fields.append(fld)

    _apply_attachments(flight, detail.get("attachments"), updated_fields)
    _apply_battery_sensor(flight, detail, updated_fields)


def _refresh_vehicle(flight: Flight, detail: dict, db, updated_fields: list):
    """Match vehicle from API detail."""
    from app.models.vehicle import Vehicle

    vehicle_data = detail.get("vehicle")
    vs = detail.get("vehicle_serial") or (vehicle_data.get("serial_number") if isinstance(vehicle_data, dict) else None)
    if vs and not flight.vehicle_id:
        vehicle = db.query(Vehicle).filter(
            (Vehicle.provider_serial == str(vs)) |
            (Vehicle.serial_number == str(vs))
        ).first()
        if vehicle:
            flight.vehicle_id = vehicle.id
            updated_fields.append("vehicle")


def _parse_telemetry_timestamp(ts) -> int:
    """Parse a telemetry timestamp value to milliseconds."""
    from datetime import datetime
    if isinstance(ts, str):
        try:
            parsed = datetime.fromisoformat(ts.replace("Z", UTC_OFFSET))
            return int(parsed.timestamp() * 1000)
        except (ValueError, AttributeError):
            return 0
    if isinstance(ts, (int, float)):
        return int(ts)
    return 0


def _refresh_telemetry(flight: Flight, provider, creds, updated_fields: list, logger) -> int:
    """Fetch and save telemetry data. Returns number of points saved."""
    telemetry_data = None
    try:
        telemetry_data = provider.get_flight_telemetry(creds, flight.external_id)
    except Exception as exc:
        logger.warning("Telemetry fetch failed for %s: %s", flight.external_id, exc)

    if not telemetry_data or not isinstance(telemetry_data, list) or len(telemetry_data) == 0:
        return 0

    from app.models.telemetry import TelemetryPoint
    from app.database import TelemetrySessionLocal

    tdb = TelemetrySessionLocal()
    try:
        tdb.query(TelemetryPoint).filter(TelemetryPoint.flight_id == flight.id).delete()

        max_alt = 0
        max_speed = 0

        for point in telemetry_data:
            if not isinstance(point, dict):
                continue

            timestamp_ms = _parse_telemetry_timestamp(point.get("timestamp_ms"))
            alt = point.get("altitude_m") or 0
            speed = point.get("speed_mps") or 0

            if alt > max_alt:
                max_alt = alt
            if speed > max_speed:
                max_speed = speed

            tp = TelemetryPoint(
                flight_id=flight.id,
                timestamp_ms=timestamp_ms,
                lat=point.get("lat"),
                lon=point.get("lon"),
                altitude_m=alt,
                speed_mps=speed,
                heading_deg=point.get("heading_deg"),
                battery_pct=point.get("battery_pct"),
            )
            tdb.add(tp)

        tdb.commit()
        telemetry_points = len(telemetry_data)
        updated_fields.append(f"telemetry({telemetry_points}pts)")

        if max_alt > 0:
            flight.max_altitude_m = round(max_alt, 2)
            updated_fields.append("max_altitude")
        if max_speed > 0:
            flight.max_speed_mps = round(max_speed, 2)
            updated_fields.append("max_speed")

        return telemetry_points
    except Exception as exc:
        logger.exception("Telemetry save failed")
        tdb.rollback()
        return 0
    finally:
        tdb.close()


@router.post("/{flight_id}/refresh", responses=responses(400, 401, 404, 502))
def refresh_flight_from_api(flight_id: int, db: DBSession, admin: AdminUser):
    """Fetch fresh data from the drone's provider API for a single flight."""
    import logging
    from app.integrations import registry
    from app.services.sync_manager import _build_creds

    logger = logging.getLogger(__name__)

    flight = db.query(Flight).options(
        joinedload(Flight.vehicle)
    ).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(status_code=404, detail=FLIGHT_NOT_FOUND)
    if not flight.external_id:
        raise HTTPException(status_code=400, detail="Flight has no external ID to look up")

    provider_name = _refresh_provider_name(flight)
    if not provider_name:
        raise HTTPException(status_code=400, detail="This drone has no connected API to refresh from")

    creds = _build_creds(db, provider_name)
    if not creds.api_token:
        raise HTTPException(status_code=400, detail=f"{provider_name.title()} API not configured")

    provider = registry.get_provider(provider_name)
    try:
        detail = provider.get_flight_detail(creds, flight.external_id)
    except Exception as exc:
        logger.warning("Flight detail fetch failed for %s: %s", flight.external_id, exc)
        detail = None

    if not detail:
        raise HTTPException(status_code=502, detail="Could not fetch flight data from the provider")

    updated_fields = []

    _refresh_timestamps(flight, detail, updated_fields, display_zone(db))
    _refresh_location_and_metrics(flight, detail, updated_fields)
    _refresh_pilot(flight, detail, db, updated_fields)
    _refresh_equipment(flight, detail, updated_fields)
    _refresh_vehicle(flight, detail, db, updated_fields)

    telemetry_points = _refresh_telemetry(flight, provider, creds, updated_fields, logger)

    if telemetry_points > 0:
        flight.telemetry_synced = True
        flight.has_telemetry = True
        fill_track_fields(flight)

    db.commit()

    logger.info("Refreshed flight %s: updated %s", flight.external_id, updated_fields)

    return {
        "ok": True,
        "flight_id": flight.id,
        "external_id": flight.external_id,
        "updated_fields": updated_fields,
        "telemetry_points": telemetry_points,
        "api_keys_returned": list(detail.keys()),
    }


# A typed duration may differ from the times by this much: the edit forms round
# times to the minute.
DURATION_TOLERANCE_S = 60
TIME_FIELDS = ("takeoff_time", "landing_time")


def _fill_and_check_times(db, values: dict, sent: set, stored: Flight | None = None) -> None:
    """Fill a missing date and duration from the times, then check the three agree.

    ``values`` is what will be written; ``stored`` the flight it overlays (None on
    create). The date follows a changed takeoff and the duration follows changed
    times unless the caller sent them. Only rules touching a sent field are
    checked, so an edit of something else still saves an imported flight whose
    stored values disagree.
    """
    def current(name):
        if name in values:
            return values[name]
        return getattr(stored, name) if stored is not None else None

    takeoff, landing = current("takeoff_time"), current("landing_time")
    times_sent = bool(sent & set(TIME_FIELDS))
    if "takeoff_time" in sent and "date" not in sent and takeoff is not None:
        values["date"] = local_flight_date(takeoff, display_zone(db))
    if times_sent and "duration_seconds" not in sent and takeoff and landing and landing > takeoff:
        values["duration_seconds"] = int((landing - takeoff).total_seconds())

    if times_sent and takeoff and landing and landing <= takeoff:
        raise HTTPException(422, "Landing time must be after takeoff time")
    day = current("date")
    if sent & {"date", "takeoff_time"} and day and takeoff:
        expected = local_flight_date(takeoff, display_zone(db))
        if day != expected:
            raise HTTPException(422, f"Date must match the takeoff date ({expected})")
    duration = current("duration_seconds")
    if sent & {"duration_seconds", *TIME_FIELDS} and duration is not None and takeoff and landing:
        if abs(duration - (landing - takeoff).total_seconds()) > DURATION_TOLERANCE_S:
            raise HTTPException(422, "Duration must match the takeoff and landing times")


@router.post("", response_model=FlightOut, responses=responses(401, 422))
def create_flight(
    data: FlightCreate,
    db: DBSession,
    admin: Annotated[User, Depends(require_permission("flights.create"))],
):
    from app.services.audit import log_action
    values = data.model_dump()
    permissions_service.require_pilot_choice(db, admin, EDIT_KEY, values.get("pilot_id"))
    _fill_and_check_times(db, values, {k for k, v in values.items() if v is not None})
    flight = Flight(**values, review_status=NEEDS_REVIEW, pilot_confirmed=True,
                    data_source="manual", created_by_id=admin.id)
    db.add(flight)
    db.flush()
    # Auto-create Fleet records for any new equipment serials
    from app.services.sync_manager import _ensure_equipment_records
    try:
        _ensure_equipment_records(db, flight)
    except Exception:
        pass
    log_action(db, admin.id, admin.display_name, "create", "flight", flight.id, f"Flight {flight.external_id or flight.id}")
    db.commit()
    db.refresh(flight)
    return _flight_to_out(flight)


# Sign-off fields. Setting them is a review decision, reserved for roles that
# hold flights.review; a general edit must not be a way around that.
REVIEW_FIELDS = ("review_status", "pilot_confirmed", "counts_toward_totals")


def owns_flight(user: User, flight: Flight) -> bool:
    """True when the flight is the user's own pilot's, or the user logged it."""
    if user.pilot_id is not None and user.pilot_id == flight.pilot_id:
        return True
    return flight.created_by_id == user.id


def _changed_fields(flight: Flight, update_data: dict, fields) -> list[str]:
    """The named fields whose incoming value differs from the stored one."""
    return [f for f in fields if f in update_data and update_data[f] != getattr(flight, f)]


def _check_edit_allowed(db, user: User, flight: Flight, update_data: dict) -> None:
    """Raise 403 unless the user may make this edit.

    Values are compared with the stored ones, so a form that echoes unchanged
    fields back is not refused. Reassigning the pilot needs edit at All.
    """
    permissions_service.require_record_access(db, user, EDIT_KEY, owns_flight(user, flight))
    if _changed_fields(flight, update_data, REVIEW_FIELDS) and not permissions_service.can(db, user, REVIEW_KEY):
        raise HTTPException(status_code=403, detail="You do not have permission to change a flight's review fields")
    edit_level = permissions_service.level(db, user, EDIT_KEY)
    if _changed_fields(flight, update_data, ("pilot_id",)) and edit_level != permissions_service.ALL:
        raise HTTPException(status_code=403, detail="You do not have permission to reassign a flight's pilot")


def _returns_to_queue(db, user: User, flight: Flight, update_data: dict) -> bool:
    """True when a non-reviewer changes content on a reviewed flight."""
    if flight.review_status != REVIEWED or permissions_service.can(db, user, REVIEW_KEY):
        return False
    content = [f for f in update_data if f not in REVIEW_FIELDS]
    return bool(_changed_fields(flight, update_data, content))


@router.patch("/{flight_id}", response_model=FlightOut, responses=responses(401, 403, 404, 422))
def update_flight(
    flight_id: int,
    data: FlightUpdate,
    db: DBSession,
    admin: Annotated[User, Depends(require_permission(EDIT_KEY))],
):
    from app.services.audit import log_action, compute_changes
    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(status_code=404, detail=FLIGHT_NOT_FOUND)
    update_data = data.model_dump(exclude_unset=True)
    _check_edit_allowed(db, admin, flight, update_data)
    _fill_and_check_times(db, update_data, set(update_data), flight)
    if _returns_to_queue(db, admin, flight, update_data):
        update_data["review_status"] = NEEDS_REVIEW
    # Flights are records of what happened, so every changed field is audited.
    changes = compute_changes(flight, update_data, list(update_data.keys()))
    for key, value in update_data.items():
        setattr(flight, key, value)
    # Auto-create Fleet records for any new equipment serials
    from app.services.sync_manager import _ensure_equipment_records
    try:
        _ensure_equipment_records(db, flight)
    except Exception:
        pass
    if changes:
        log_action(db, admin.id, admin.display_name, "update", "flight", flight.id, f"Flight {flight.external_id or flight.id}", changes=changes)
    db.commit()
    db.refresh(flight)
    return _flight_to_out(flight)


# The fields one bulk edit may set. Anything else on the payload is neither
# applied nor audited.
BULK_FIELDS = ("pilot_id", "purpose", "review_status", "pilot_confirmed",
               "counts_toward_totals")

# Changing these rewrites what a flight records rather than signing it off, so
# they also need flights.edit at All. The other bulk fields need only flights.review.
BULK_EDIT_FIELDS = ("pilot_id", "purpose")

# Enough of the id list to identify what an edit touched without turning the
# audit table into a wall of digits.
MAX_ID_DETAIL_CHARS = 300

# Flight purposes are free text on import, so the distinct prior values an edit
# replaces are not bounded by the configured purpose list. Cap them.
MAX_DISTINCT_PRIOR_VALUES = 10


def _id_ranges(ids) -> str:
    """``[1, 2, 3, 7, 8]`` -> ``"1-3, 7-8"``."""
    ranges: list[list[int]] = []
    for i in sorted(set(ids)):
        if ranges and i == ranges[-1][1] + 1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)


def _overwritten(flights, field, new_value) -> str:
    """The values this edit replaces, most common first: ``"Map Scan (62), Training (20)"``.

    A bulk edit sets one field on every selected row at once, so the audit entry
    is the only record of what was there before it. Without it, undoing an
    accidental edit means diffing a backup.
    """
    counts = Counter(
        "(none)" if (old := getattr(flight, field)) is None else str(old)
        for flight in flights if getattr(flight, field) != new_value)
    summary = ", ".join(f"{value} ({n})"
                        for value, n in counts.most_common(MAX_DISTINCT_PRIOR_VALUES))
    if len(counts) > MAX_DISTINCT_PRIOR_VALUES:
        summary += f", and {len(counts) - MAX_DISTINCT_PRIOR_VALUES} more"
    return summary


def _changes_bulk_edit_field(flights, updates: dict) -> bool:
    """Echoing the value a flight already holds is not a change."""
    return any(getattr(flight, field) != updates[field]
               for field in BULK_EDIT_FIELDS if field in updates
               for flight in flights)


@router.post("/bulk-update", responses=responses(401))
def bulk_update_flights(
    data: FlightBulkUpdate,
    db: DBSession,
    admin: ReviewUser,
):
    flights = db.query(Flight).filter(Flight.id.in_(data.flight_ids), live_flight_clause()).all()
    updates = {field: value for field in BULK_FIELDS
               if (value := getattr(data, field)) is not None}
    if _changes_bulk_edit_field(flights, updates):
        permissions_service.require_record_access(db, admin, EDIT_KEY, owned=False)

    # Read the old values before writing over them.
    changes = {field: {"old": _overwritten(flights, field, value) or "(no change)",
                       "new": str(value)}
               for field, value in updates.items()}

    for flight in flights:
        for field, value in updates.items():
            setattr(flight, field, value)

    details = f"Updated {len(flights)} flights"
    if flights:
        touched = _id_ranges(f.id for f in flights)
        if len(touched) > MAX_ID_DETAIL_CHARS:
            # Trim back to a whole range so the tail is never a half id.
            touched = touched[:MAX_ID_DETAIL_CHARS].rsplit(", ", 1)[0] + ", ..."
        details += f" (ids {touched})"

    action = "bulk_approve" if data.review_status == REVIEWED else "bulk_update"
    log_action(db, admin.id, admin.display_name, action, "flight",
               changes=changes or None, details=details)
    db.commit()
    return {"ok": True, "updated": len(flights)}


class FlightBulkDelete(BaseModel):
    flight_ids: list[int] = Field(max_length=BULK_DELETE_MAX)


@router.post("/bulk-delete", responses=responses(401, 422))
def bulk_delete_flights(
    data: FlightBulkDelete,
    db: DBSession,
    admin: ReviewUser,
    _delete: DeleteUser,
):
    """Move up to BULK_DELETE_MAX flights to Deleted at once. Their telemetry and
    links stay, so each can be restored. Needs flights.review plus
    flights.delete at All; mirrors the single-flight delete."""
    from app.services.audit import log_action
    permissions_service.require_record_access(db, admin, DELETE_KEY, owned=False)
    flights = db.query(Flight).filter(Flight.id.in_(data.flight_ids), live_flight_clause()).all()
    if not flights:
        return {"ok": True, "deleted": 0}
    soft_delete_flights(flights, admin)
    log_action(db, admin.id, admin.display_name, "bulk_delete", "flight",
               details=f"Deleted {len(flights)} flights (ids {_id_ranges(f.id for f in flights)})")
    db.commit()
    return {"ok": True, "deleted": len(flights)}


class TelemetryStatusUpdate(BaseModel):
    telemetry_synced: bool


@router.patch("/{flight_id}/telemetry-status", responses=responses(404))
def update_telemetry_status(
    flight_id: int,
    data: TelemetryStatusUpdate,
    db: DBSession,
    user: ReviewUser,
):
    """Toggle the telemetry synced flag on a flight."""
    from app.services.audit import log_action
    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(404, FLIGHT_NOT_FOUND)
    flight.telemetry_synced = data.telemetry_synced
    log_action(db, user.id, user.display_name, "update", "flight", flight_id,
               details=f"Telemetry synced set to {data.telemetry_synced}")
    db.commit()
    return {"ok": True, "telemetry_synced": flight.telemetry_synced}


class ReviewStatusUpdate(BaseModel):
    review_status: str  # "reviewed" or "needs_review"


@router.patch("/{flight_id}/review-status", responses=responses(400, 404))
def update_review_status(
    flight_id: int,
    data: ReviewStatusUpdate,
    db: DBSession,
    user: ReviewUser,
):
    """Toggle the review status flag on a flight."""
    from app.services.audit import log_action
    if data.review_status not in (REVIEWED, NEEDS_REVIEW):
        raise HTTPException(400, "review_status must be 'reviewed' or 'needs_review'")
    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(404, FLIGHT_NOT_FOUND)
    flight.review_status = data.review_status
    action = "approve" if data.review_status == REVIEWED else "unapprove"
    log_action(db, user.id, user.display_name, action, "flight", flight_id,
               details=f"Review status set to {data.review_status}")
    db.commit()
    return {"ok": True, "review_status": flight.review_status}


@router.delete("/{flight_id}", responses=responses(401, 404))
def delete_flight(
    flight_id: int,
    db: DBSession,
    admin: DeleteUser,
):
    """Move a flight to Deleted. It leaves every list, total and report, and
    keeps its telemetry and links, so it can be restored; only an admin purge
    removes it for good."""
    from app.services.audit import log_action
    flight = db.query(Flight).filter(Flight.id == flight_id, live_flight_clause()).first()
    if not flight:
        raise HTTPException(status_code=404, detail=FLIGHT_NOT_FOUND)
    permissions_service.require_record_access(db, admin, DELETE_KEY, owns_flight(admin, flight))
    soft_delete_flights([flight], admin)
    log_action(db, admin.id, admin.display_name, "delete", "flight", flight.id, _flight_name(flight))
    db.commit()
    return {"ok": True}


@router.post("/{flight_id}/restore", responses=responses(401, 403, 404, 409))
def restore_deleted_flight(flight_id: int, db: DBSession, user: DeleteUser):
    """Bring a deleted flight back, with its telemetry and links."""
    from app.services.audit import log_action
    flight = _flight_or_404(db, flight_id)
    permissions_service.require_record_access(db, user, DELETE_KEY, owns_flight(user, flight))
    restore_flight(flight)
    log_action(db, user.id, user.display_name, "restore", "flight", flight.id, _flight_name(flight))
    db.commit()
    return {"ok": True}


@router.delete("/{flight_id}/purge", responses=responses(401, 403, 404, 409))
def purge_flight(flight_id: int, db: DBSession, admin: SessionAdmin):
    """Remove a deleted flight for good: its record, its photo and media links,
    its incident and plan links, and its telemetry. Refused unless the flight is
    already deleted and no photo linked to it is on legal hold."""
    from app.services.audit import log_action
    flight = _flight_or_404(db, flight_id)
    check_flight_purgeable(db, flight)
    name = _flight_name(flight)
    # Telemetry lives in a separate DB and is not cascaded by the ORM, so purge
    # it explicitly AFTER the main commit; otherwise it orphans and can collide
    # when an id is reused.
    ids = delete_flights(db, [flight])
    if not ids:
        # A hold landed after the check: the flight stays, and nothing was written.
        raise HTTPException(409, FLIGHT_HELD)
    log_action(db, admin.id, admin.display_name, "purge", "flight", flight_id, name)
    db.commit()
    purge_flight_telemetry(ids)
    return {"ok": True}


@router.post("/purposes", response_model=FlightPurposeOut, responses=responses(400, 401))
def create_purpose(data: FlightPurposeCreate, db: DBSession, admin: AdminUser):
    # Case-insensitive: the exact-match check let "CPTEd" be created alongside
    # "CPTED", leaving two options that look like one.
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Purpose name is required")
    existing = db.query(FlightPurpose).filter(func.lower(FlightPurpose.name) == name.lower()).first()
    if existing:
        raise HTTPException(status_code=400, detail=f'A purpose named "{existing.name}" already exists')

    payload = data.model_dump()
    payload["name"] = name
    purpose = FlightPurpose(**payload)
    db.add(purpose)
    db.flush()
    log_action(db, admin.id, admin.display_name, "create", "flight_purpose", purpose.id, purpose.name)
    db.commit()
    return FlightPurposeOut.model_validate(purpose)


@router.delete("/purposes/{purpose_id}", responses=responses(401, 404))
def delete_purpose(purpose_id: int, db: DBSession, admin: AdminUser):
    """Delete a purpose and clear it from every flight that used it.

    A flight stores the purpose NAME, not a foreign key, so deleting the option
    on its own left flights holding a value no longer in the list - selectable
    nowhere, removable nowhere. Those flights are set to NULL, which the flight
    pages render as an em dash.

    Mission log reasons are counted and returned but deliberately NOT cleared:
    "reason" is descriptive prose on a mission record rather than a picked
    option, and blanking it would destroy written history the caller did not ask
    to lose.
    """
    from app.models.mission_log import MissionLog

    purpose = db.query(FlightPurpose).filter(FlightPurpose.id == purpose_id).first()
    if not purpose:
        raise HTTPException(status_code=404, detail="Purpose not found")

    name = purpose.name
    flights_cleared = update_recorded(db, db.query(Flight).filter(Flight.purpose == name),
                                      {Flight.purpose: (name, None)})
    missions_untouched = db.query(func.count(MissionLog.id)).filter(MissionLog.reason == name).scalar() or 0

    log_action(db, admin.id, admin.display_name, "delete", "flight_purpose", purpose_id, name,
               details=f"Cleared from {flights_cleared} flight(s); {missions_untouched} mission reason(s) left intact")
    db.delete(purpose)
    db.commit()
    return {"ok": True, "flights_cleared": flights_cleared, "missions_untouched": missions_untouched}
