import json
import logging
from dataclasses import asdict
from datetime import datetime

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.constants import UTC_OFFSET
from app.deps import DBSession, AdminUser
from app.models.setting import Setting
from app.services.audit_capture import actor_fields, machine_run, set_actor
from app.services.flight_delete import delete_flights, purge_flight_telemetry
from app.services.local_time import display_zone, local_flight_date
from app.services import jobs
from app.services.sync_lock import acquire_or_409, release, sync_guard_http
from app.services.sync_manager import SYNC_RUN, SYSTEM_ENTITY, SyncManager, SyncResult
from app.responses import responses

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sync", tags=["sync"])


class TestConnectionResponse(BaseModel):
    ok: bool
    message: str
    user_info: dict = {}


class SyncResultResponse(BaseModel):
    vehicles_synced: int = 0
    flights_new: int = 0
    flights_skipped: int = 0
    batteries_synced: int = 0
    controllers_synced: int = 0
    docks_synced: int = 0
    sensors_synced: int = 0
    attachments_synced: int = 0
    media_synced: int = 0
    users_synced: int = 0
    errors: list[str] = []


class SyncStatusResponse(BaseModel):
    last_sync: str | None = None
    sync_interval: str | None = None
    provider: str | None = None
    last_sync_result: dict | None = None
    last_telemetry_sync: str | None = None
    telemetry_sync_interval: str | None = None
    last_telemetry_sync_result: dict | None = None
    telemetry_remaining: int = 0


@router.post("/test", response_model=TestConnectionResponse)
def test_connection(
    db: DBSession,
    admin: AdminUser,
):
    ok, message, user_info = SyncManager.test_connection("skydio", db)
    return TestConnectionResponse(ok=ok, message=message, user_info=user_info)


def _run_sync(db, full: bool, sync_telemetry: bool, admin_id: int, admin_name: str) -> dict:
    """A manual sync, optionally followed by a telemetry batch. The caller
    holds the sync lock."""
    from app.services.audit import log_action
    with machine_run(db, SYNC_RUN, SYSTEM_ENTITY, details=f"Manual {'full' if full else 'incremental'} sync"):
        result = SyncManager.sync_all("skydio", db, full_sync=full)

        if full:
            # After full sync, clean up any flights with no useful data
            removed = _delete_empty_flights(db)
            if removed:
                logger.info("Auto-cleanup: removed %d empty flights", removed)
                result.errors.append(f"Auto-cleaned {removed} flights with no data")

        # Auto-fetch telemetry for flights that don't have it yet
        if sync_telemetry:
            try:
                telemetry_result = SyncManager.batch_sync_telemetry(db, limit=10)
                if telemetry_result > 0:
                    logger.info("Auto-synced telemetry for %d flights", telemetry_result)
            except Exception as e:
                logger.warning("Auto telemetry sync failed (%s)", type(e).__name__)
                db.rollback()

    log_action(db, admin_id, admin_name, "sync", "system",
               details=f"{'Full' if full else 'Incremental'} sync: {result.flights_new} new flights, {result.vehicles_synced} vehicles")
    db.commit()
    return asdict(result)


def _run_telemetry(db) -> dict:
    """A telemetry batch and what is left. The caller holds the sync lock."""
    from sqlalchemy import func
    from app.models.flight import Flight

    synced = SyncManager.batch_sync_telemetry(db, limit=10)
    remaining = db.query(func.count(Flight.id)).filter(
        Flight.telemetry_synced.is_(False),
        Flight.external_id.isnot(None),
    ).scalar()
    return {"synced": synced, "remaining": max(0, remaining)}


TOKEN_NOT_CONFIGURED = "Skydio API token not configured. Save a token under Integrations first."
TOKEN_REJECTED = "Skydio rejected the token"
SKYDIO_UNREACHABLE = "Skydio could not be reached"


def _require_token(db) -> None:
    """A sync with no stored token can only fail, so refuse it up front."""
    from app.services.sync_manager import _build_creds
    if not _build_creds(db, "skydio").api_token:
        raise HTTPException(400, TOKEN_NOT_CONFIGURED)


def _start_job(kind: str, work, actor: dict) -> dict:
    """Take the sync lock here, so a busy lock is a 409 on this request, and
    run work(db) as a job on its own session; the job releases the lock.
    ``actor`` is who started it, in plain values for the job's audit entries."""
    from app import database
    acquire_or_409()

    def run():
        db = database.SessionLocal()
        set_actor(db, actor)
        try:
            return work(db)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise jobs.JobFailed(TOKEN_REJECTED) from exc
            raise jobs.JobFailed(SKYDIO_UNREACHABLE) from exc
        except httpx.HTTPError as exc:
            raise jobs.JobFailed(SKYDIO_UNREACHABLE) from exc
        finally:
            db.close()

    try:
        return {"job_id": jobs.start(kind, run, on_finish=release)}
    except Exception:
        release()
        raise


@router.post("/now", response_model=SyncResultResponse, responses=responses(400, 409))
def sync_now(
    db: DBSession,
    admin: AdminUser,
    full: bool = False,
    sync_telemetry: bool = True):
    """Run a sync, optionally followed by batch telemetry fetch.

    Args:
        full: If True, fetch all flights and clean up empties.
        sync_telemetry: If True (default), auto-fetch telemetry for up to 10 un-synced flights after sync.
    """
    _require_token(db)
    logger.info("Manual sync triggered by admin (full=%s, sync_telemetry=%s)", full, sync_telemetry)
    with sync_guard_http():
        return SyncResultResponse(**_run_sync(db, full, sync_telemetry, admin.id, admin.display_name))


@router.post("/now/start", responses=responses(400, 401, 409))
def start_sync(
    db: DBSession,
    admin: AdminUser,
    full: bool = False,
    sync_telemetry: bool = True):
    """Start a sync as a background job and return its id; poll /jobs/{id}."""
    _require_token(db)
    logger.info("Background sync started by admin (full=%s, sync_telemetry=%s)", full, sync_telemetry)
    # Plain values, not the ORM user: the job outlives this request's session.
    admin_id, admin_name = admin.id, admin.display_name
    return _start_job("sync", lambda db: _run_sync(db, full, sync_telemetry, admin_id, admin_name), actor_fields(admin))


@router.post("/telemetry", responses=responses(400, 401, 409))
def sync_telemetry_batch(db: DBSession, user: AdminUser):
    """Fetch telemetry for up to 10 flights that don't have it yet."""
    _require_token(db)
    with sync_guard_http():
        return _run_telemetry(db)


@router.post("/telemetry/start", responses=responses(400, 401, 409))
def start_telemetry(db: DBSession, user: AdminUser):
    """Start a telemetry batch as a background job; poll /jobs/{id}."""
    _require_token(db)
    return _start_job("telemetry", _run_telemetry, actor_fields(user))


@router.get("/jobs/{job_id}", responses=responses(401, 404))
def get_job(job_id: str, user: AdminUser):
    """A background job's status: running, done (with result) or failed."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@router.post("/deep", response_model=SyncResultResponse, responses=responses(409))
def sync_deep(
    db: DBSession,
    admin: AdminUser,
):
    from app.services.audit import log_action
    logger.info("Deep sync triggered by admin")
    with sync_guard_http():
        result = SyncManager.sync_all_deep("skydio", db)
    log_action(db, admin.id, admin.display_name, "sync_deep", "flight",
               details=f"vehicles={result.vehicles_synced}, flights_new={result.flights_new}, errors={len(result.errors)}")
    db.commit()
    return SyncResultResponse(**asdict(result))


# Location/metric flight fields mapped to the API detail keys to try, in order.
_ENRICHMENT_FIELDS = {
    "takeoff_lat": ("takeoff_latitude", "takeoff_lat", "latitude"),
    "takeoff_lon": ("takeoff_longitude", "takeoff_lon", "longitude"),
    "landing_lat": ("landing_latitude", "landing_lat"),
    "landing_lon": ("landing_longitude", "landing_lon"),
    "takeoff_address": ("takeoff_address", "location", "address"),
    "max_altitude_m": ("max_altitude_m", "max_altitude", "max_height"),
    "max_speed_mps": ("max_speed_mps", "max_speed", "max_ground_speed"),
    "distance_m": ("distance_m", "total_distance", "distance"),
}

# Equipment flight fields mapped the same way.
_EQUIPMENT_FIELDS = {
    "battery_serial": ("battery_serial", "battery"),
    "sensor_package": ("sensor_package",),
    "attachment_top": ("attachment_top",),
    "attachment_bottom": ("attachment_bottom",),
    "attachment_left": ("attachment_left",),
    "attachment_right": ("attachment_right",),
    "carrier": ("carrier", "carriers"),
}


def _apply_first_present(flight, detail: dict, field_map: dict) -> None:
    """Fill each flight attribute in field_map from the first truthy API value
    among its candidate keys, but only when the flight field is currently empty."""
    for field, api_keys in field_map.items():
        if getattr(flight, field, None):
            continue
        for key in api_keys:
            val = detail.get(key)
            if val:
                setattr(flight, field, val)
                break


def _enrich_timestamps(flight, detail: dict, zone) -> None:
    """Set takeoff/landing time and date from the API detail, tolerating bad values."""
    takeoff_str = detail.get("takeoff_time") or detail.get("start_time") or detail.get("created_at")
    landing_str = detail.get("landing_time") or detail.get("end_time")
    if takeoff_str:
        try:
            takeoff = datetime.fromisoformat(takeoff_str.replace("Z", UTC_OFFSET))
            flight.takeoff_time = takeoff
            flight.date = local_flight_date(takeoff, zone)
        except (ValueError, AttributeError):
            pass
    if landing_str:
        try:
            flight.landing_time = datetime.fromisoformat(landing_str.replace("Z", UTC_OFFSET))
        except (ValueError, AttributeError):
            pass


def _enrich_duration(flight, detail: dict) -> None:
    """Set duration from the API detail, else derive it from takeoff/landing."""
    duration = detail.get("duration_seconds") or detail.get("duration") or detail.get("flight_duration")
    if duration is not None:
        flight.duration_seconds = int(float(duration))
    elif flight.takeoff_time and flight.landing_time:
        flight.duration_seconds = int((flight.landing_time - flight.takeoff_time).total_seconds())


def _enrich_pilot(flight, detail: dict, db) -> None:
    """Match a pilot by the API detail's operator name when the flight has none."""
    from app.services.sync_manager import _match_pilot
    pilot_name = detail.get("pilot_name") or detail.get("operator_name") or detail.get("user_name")
    if pilot_name and not flight.pilot_id:
        flight.pilot_id = _match_pilot(db, pilot_name)


def _enrich_vehicle(flight, detail: dict, db) -> None:
    """Match a vehicle by serial from the API detail when the flight has none."""
    from app.models.vehicle import Vehicle
    vehicle_serial = detail.get("vehicle_serial") or detail.get("serial_number") or detail.get("vehicle_id")
    if vehicle_serial and not flight.vehicle_id:
        vehicle = db.query(Vehicle).filter(
            (Vehicle.provider_serial == vehicle_serial) | (Vehicle.serial_number == vehicle_serial)
        ).first()
        if vehicle:
            flight.vehicle_id = vehicle.id


def _apply_enrichment_detail(flight, detail: dict, db):
    """Apply all enrichment data from an API detail response to a flight."""
    _enrich_timestamps(flight, detail, display_zone(db))
    _enrich_duration(flight, detail)
    _apply_first_present(flight, detail, _ENRICHMENT_FIELDS)
    _enrich_pilot(flight, detail, db)
    _enrich_vehicle(flight, detail, db)
    _apply_first_present(flight, detail, _EQUIPMENT_FIELDS)
    if flight.battery_serial:
        from app.integrations.skydio import _clean_serial
        flight.battery_serial = _clean_serial(flight.battery_serial)


def _enrich_one(provider, creds, flight, db) -> str:
    """Enrich one flight: "enriched", "empty" (no usable data, or Skydio says it
    does not exist) or "failed" (the lookup errored; the flight is kept)."""
    try:
        detail = provider.get_flight_detail(creds, flight.external_id)
    except Exception as exc:
        logger.warning("Enrich lookup failed for %s (%s)", flight.external_id, type(exc).__name__)
        return "failed"
    if detail is None:
        return "empty"
    logger.info("Enriching flight %s with keys: %s", flight.external_id, list(detail.keys()))
    _apply_enrichment_detail(flight, detail, db)
    return "enriched" if (flight.date or flight.duration_seconds or flight.pilot_id) else "empty"


def _delete_empty_flights(db) -> int:
    """Delete flights with neither a date nor a duration; returns the count."""
    from app.models.flight import Flight
    empty = db.query(Flight).filter(
        Flight.date.is_(None),
        Flight.duration_seconds.is_(None),
    ).all()
    if not empty:
        return 0
    ids = delete_flights(db, empty)
    db.commit()
    purge_flight_telemetry(ids)
    return len(ids)


@router.post("/enrich", response_model=SyncResultResponse, responses=responses(409))
def enrich_flights(
    db: DBSession,
    admin: AdminUser,
):
    """Fetch full details for flights that have no date/pilot/duration."""
    from app.integrations.skydio import SkydioProvider
    from app.models.flight import Flight
    from app.services.sync_manager import _build_creds

    result = SyncResult()

    creds = _build_creds(db, "skydio")
    if not creds.api_token:
        result.errors.append("API token not configured")
        return SyncResultResponse(**asdict(result))

    provider = SkydioProvider()

    # Find flights with no useful data
    empty_flights = db.query(Flight).filter(
        Flight.api_provider == "skydio",
        Flight.date.is_(None),
        Flight.external_id.isnot(None),
    ).all()

    logger.info("Found %d flights needing enrichment", len(empty_flights))

    with machine_run(db, "enrich_run", "flight", details="Enrichment from Skydio"):
        with sync_guard_http():
            outcomes = {flight: _enrich_one(provider, creds, flight, db) for flight in empty_flights}
        ids = delete_flights(db, [f for f, o in outcomes.items() if o == "empty"])
    enriched = sum(1 for o in outcomes.values() if o == "enriched")
    failed = sum(1 for o in outcomes.values() if o == "failed")

    from app.services.audit import log_action
    log_action(db, admin.id, admin.display_name, "enrich_flights", "flight",
               details=f"enriched={enriched}, deleted_with_no_detail={len(ids)}, lookup_failed={failed}")
    db.commit()
    purge_flight_telemetry(ids)

    result.flights_new = enriched
    result.flights_skipped = len(ids)
    if ids:
        result.errors.append(f"Deleted {len(ids)} flights with no available data")
    if failed:
        result.errors.append(f"Could not reach Skydio for {failed} flights; they were kept")

    logger.info("Enrichment complete: %d enriched, %d deleted, %d failed", enriched, len(ids), failed)
    return SyncResultResponse(**asdict(result))


@router.post("/cleanup", responses=responses(409))
def cleanup_empty_flights(
    db: DBSession,
    admin: AdminUser,
):
    """Delete all flights that have no date and no duration."""
    from app.services.audit import log_action

    with sync_guard_http():
        count = _delete_empty_flights(db)
    if count:
        log_action(db, admin.id, admin.display_name, "cleanup", "flight",
                   details=f"deleted {count} empty flight(s) with no date/duration")
        db.commit()

    logger.info("Cleanup: deleted %d empty flights", count)
    return {"ok": True, "deleted": count}


@router.get("/status", response_model=SyncStatusResponse)
def sync_status(
    db: DBSession,
    admin: AdminUser,
):
    from sqlalchemy import func
    from app.models.flight import Flight

    last_sync_setting = db.query(Setting).filter(Setting.key == "last_sync_timestamp").first()
    interval_setting = db.query(Setting).filter(Setting.key == "sync_interval").first()
    provider_setting = db.query(Setting).filter(Setting.key == "last_sync_provider").first()
    result_setting = db.query(Setting).filter(Setting.key == "last_sync_result").first()

    def _parse_result(setting):
        if setting and setting.value:
            try:
                parsed = json.loads(setting.value)
                if isinstance(parsed, dict):
                    return parsed
            except (ValueError, TypeError):
                return None
        return None

    tele_ts = db.query(Setting).filter(Setting.key == "last_telemetry_sync_timestamp").first()
    tele_interval = db.query(Setting).filter(Setting.key == "telemetry_sync_interval").first()
    tele_result = db.query(Setting).filter(Setting.key == "last_telemetry_sync_result").first()

    telemetry_remaining = db.query(func.count(Flight.id)).filter(
        Flight.telemetry_synced.is_(False),
        Flight.external_id.isnot(None),
    ).scalar() or 0

    return SyncStatusResponse(
        last_sync=last_sync_setting.value if last_sync_setting else None,
        sync_interval=interval_setting.value if interval_setting else None,
        provider=provider_setting.value if provider_setting else None,
        last_sync_result=_parse_result(result_setting),
        last_telemetry_sync=tele_ts.value if tele_ts else None,
        telemetry_sync_interval=tele_interval.value if tele_interval else None,
        last_telemetry_sync_result=_parse_result(tele_result),
        telemetry_remaining=telemetry_remaining,
    )


@router.post("/disconnect")
def disconnect(
    db: DBSession,
    admin: AdminUser,
):
    """Clear the Skydio credentials. The bulk settings-save guard skips empty
    secret values, so this dedicated endpoint is needed to actually clear them."""
    from app.services.audit import log_action

    for key in ("skydio_api_token", "skydio_token_id"):
        setting = db.query(Setting).filter(Setting.key == key).first()
        if setting:
            setting.value = ""

    log_action(db, admin.id, admin.display_name, "disconnect", "system",
               details="Cleared Skydio credentials")
    db.commit()
    return {"ok": True}
