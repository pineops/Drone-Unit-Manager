from datetime import date, datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.deps import DBSession
from app.routers.auth import require_permission
from app.services import permissions as permissions_service
from app.models.incident import Incident
from app.models.pilot import Pilot
from app.models.vehicle import Vehicle
from app.models.user import User
from app.constants import (
    INCIDENT_CATEGORIES, INCIDENT_NOT_FOUND, INCIDENT_REPORT_TYPES, INCIDENT_SEVERITIES,
    INCIDENT_STATUSES,
)
from app.services.choices import require_choices
from app.services.audit import log_action
from app.services.audit_capture import delete_links
from app.services.local_time import display_zone
from app.responses import responses

router = APIRouter(prefix="/api/incidents", tags=["incidents"])

INCIDENT_HELD = "This incident is linked to a photo on legal hold. Release the hold before deleting the incident."

ViewUser = Annotated[User, Depends(require_permission("incidents.view"))]
CreateUser = Annotated[User, Depends(require_permission("incidents.create"))]
EditUser = Annotated[User, Depends(require_permission("incidents.edit"))]
DeleteUser = Annotated[User, Depends(require_permission("incidents.delete"))]

# Resolution fields. Changing them needs incidents.resolve on top of edit access.
INCIDENT_CHOICES = {
    "severity": INCIDENT_SEVERITIES,
    "category": INCIDENT_CATEGORIES,
    "status": INCIDENT_STATUSES,
    "report_type": INCIDENT_REPORT_TYPES,
}
RESOLVE_FIELDS = ("status", "resolution", "resolution_date", "corrective_actions")

IncidentTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
IncidentText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Cost = Annotated[float, Field(ge=0)]


class IncidentCreate(BaseModel):
    date: str
    title: IncidentTitle
    severity: str
    category: str
    status: Optional[str] = None  # checked only; a new incident always starts open
    description: IncidentText
    location: Optional[str] = None
    lat: Optional[Latitude] = None
    lon: Optional[Longitude] = None
    flight_id: Optional[int] = None
    pilot_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    equipment_grounded: bool = False
    damage_description: Optional[str] = None
    estimated_cost: Optional[Cost] = None
    notes: Optional[str] = None
    report_type: str = "incident"
    impact_level: Optional[str] = None
    outcome_description: Optional[str] = None


class IncidentUpdate(BaseModel):
    date: Optional[str] = None
    title: Optional[IncidentTitle] = None
    severity: Optional[str] = None
    category: Optional[str] = None
    description: Optional[IncidentText] = None
    location: Optional[str] = None
    lat: Optional[Latitude] = None
    lon: Optional[Longitude] = None
    flight_id: Optional[int] = None
    pilot_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    status: Optional[str] = None
    resolution: Optional[str] = None
    resolution_date: Optional[str] = None
    equipment_grounded: Optional[bool] = None
    damage_description: Optional[str] = None
    corrective_actions: Optional[str] = None
    estimated_cost: Optional[Cost] = None
    notes: Optional[str] = None
    report_type: Optional[str] = None
    impact_level: Optional[str] = None
    outcome_description: Optional[str] = None

    @field_validator("date", "title", "severity", "category", "description", "status", "report_type")
    @classmethod
    def _not_null(cls, v):
        # Optional only so a patch can leave them out; a sent null is refused.
        if v is None:
            raise ValueError("cannot be empty")
        return v


class IncidentOut(BaseModel):
    id: int
    date: date
    title: str
    severity: str
    category: str
    description: str
    location: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    flight_id: Optional[int] = None
    pilot_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    reported_by_id: Optional[int] = None
    status: str
    resolution: Optional[str] = None
    resolution_date: Optional[date] = None
    equipment_grounded: bool
    damage_description: Optional[str] = None
    corrective_actions: Optional[str] = None
    estimated_cost: Optional[float] = None
    notes: Optional[str] = None
    report_type: Optional[str] = "incident"
    impact_level: Optional[str] = None
    outcome_description: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    pilot_name: Optional[str] = None
    vehicle_name: Optional[str] = None
    reported_by_name: Optional[str] = None

    model_config = {"from_attributes": True}


def _cached_or_query(cache, db: Session, model, obj_id):
    """Fetch a row from a prebuilt id->object cache, or query it directly when no
    cache was supplied (single-item callers)."""
    if cache is not None:
        return cache.get(obj_id)
    return db.query(model).filter(model.id == obj_id).first()


def _enrich(incident: Incident, db: Session, pilot_cache=None, vehicle_cache=None, user_cache=None) -> IncidentOut:
    """Serialize an incident. For the list endpoint, pass prebuilt caches
    (id -> object) to avoid a pilot/vehicle/user query per row; single-item
    callers omit them and fall back to direct lookups."""
    out = IncidentOut.model_validate(incident)
    if incident.pilot_id:
        pilot = _cached_or_query(pilot_cache, db, Pilot, incident.pilot_id)
        if pilot:
            out.pilot_name = pilot.full_name
    if incident.vehicle_id:
        v = _cached_or_query(vehicle_cache, db, Vehicle, incident.vehicle_id)
        if v:
            out.vehicle_name = f"{v.manufacturer} {v.model}" + (f" ({v.nickname})" if v.nickname else "")
    if incident.reported_by_id:
        u = _cached_or_query(user_cache, db, User, incident.reported_by_id)
        if u:
            out.reported_by_name = u.display_name
    return out


def _check_dates(db: Session, incident_date: date, resolution_date: date | None) -> None:
    """Refuse an incident dated after today (display zone) or resolved before it happened."""
    if incident_date > datetime.now(display_zone(db)).date():
        raise HTTPException(status_code=422, detail="Incident date cannot be in the future")
    if resolution_date is not None and resolution_date < incident_date:
        raise HTTPException(status_code=422, detail="Resolution date cannot be before the incident date")


def _ground_vehicle_if_needed(incident: Incident, db: Session, user, was_grounded: bool = False) -> None:
    """Auto-ground the linked vehicle when an incident flags equipment as grounded.

    Moves an active vehicle to "maintenance" (out of service) so a grounded
    airframe can't be flown. Never resurrects a retired vehicle, and never
    auto-reactivates: clearing the incident flag does not put a vehicle back in
    service, since airworthiness is a separate maintenance decision.

    Fires only on a false->true transition of equipment_grounded. If the flag
    was already set (was_grounded), editing other fields must not re-ground a
    vehicle a human has returned to service.
    """
    if was_grounded:
        return
    if not incident.equipment_grounded or not incident.vehicle_id:
        return
    vehicle = db.query(Vehicle).filter(Vehicle.id == incident.vehicle_id).first()
    if vehicle and vehicle.status == "active":
        vehicle.status = "maintenance"
        log_action(db, user.id, user.display_name, "update", "vehicle", vehicle.id,
                   f"{vehicle.manufacturer} {vehicle.model}",
                   details=f"Auto-grounded (status -> maintenance) by incident #{incident.id}: {incident.title}")



@router.get("/stats", responses=responses(401))
def incident_stats(db: DBSession, user: ViewUser):
    status_counts = dict(
        db.query(Incident.status, func.count(Incident.id))
        .group_by(Incident.status).all()
    )
    severity_counts = dict(
        db.query(Incident.severity, func.count(Incident.id))
        .group_by(Incident.severity).all()
    )
    category_counts = dict(
        db.query(Incident.category, func.count(Incident.id))
        .group_by(Incident.category).all()
    )
    return {
        "by_status": status_counts,
        "by_severity": severity_counts,
        "by_category": category_counts,
        "total": db.query(func.count(Incident.id)).scalar() or 0,
    }


@router.get("", response_model=list[IncidentOut])
def list_incidents(

    db: DBSession,

    user: ViewUser,

    status: str | None = None,

    severity: str | None = None,

    category: str | None = None,

    pilot_id: int | None = None,

    vehicle_id: int | None = None,

    date_from: date | None = None,

    date_to: date | None = None,

    report_type: str | None = None,

    page: Annotated[int, Query(ge=1)] = 1,

    per_page: Annotated[int, Query(ge=1, le=200)] = 50,
):
    q = db.query(Incident)
    if status:
        q = q.filter(Incident.status == status)
    if severity:
        q = q.filter(Incident.severity == severity)
    if category:
        q = q.filter(Incident.category == category)
    if report_type:
        q = q.filter(Incident.report_type == report_type)
    if pilot_id:
        q = q.filter(Incident.pilot_id == pilot_id)
    if vehicle_id:
        q = q.filter(Incident.vehicle_id == vehicle_id)
    if date_from:
        q = q.filter(Incident.date >= date_from)
    if date_to:
        q = q.filter(Incident.date <= date_to)
    incidents = q.order_by(Incident.date.desc(), Incident.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    # Batch-load referenced pilots, vehicles and users once, then enrich from caches.
    pilot_ids = {i.pilot_id for i in incidents if i.pilot_id}
    vehicle_ids = {i.vehicle_id for i in incidents if i.vehicle_id}
    user_ids = {i.reported_by_id for i in incidents if i.reported_by_id}
    pilot_cache = {
        p.id: p for p in db.query(Pilot).filter(Pilot.id.in_(pilot_ids)).all()
    } if pilot_ids else {}
    vehicle_cache = {
        v.id: v for v in db.query(Vehicle).filter(Vehicle.id.in_(vehicle_ids)).all()
    } if vehicle_ids else {}
    user_cache = {
        u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()
    } if user_ids else {}
    return [_enrich(i, db, pilot_cache, vehicle_cache, user_cache) for i in incidents]


@router.get("/{incident_id}", response_model=IncidentOut, responses=responses(401, 404))
def get_incident(incident_id: int, db: DBSession, user: ViewUser):
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail=INCIDENT_NOT_FOUND)
    return _enrich(incident, db)


@router.post("", response_model=IncidentOut, responses=responses(401, 422))
def create_incident(data: IncidentCreate, db: DBSession, user: CreateUser):
    require_choices(data.model_dump(), None, INCIDENT_CHOICES)
    try:
        parsed_date = date.fromisoformat(data.date)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid date format: {data.date}")
    _check_dates(db, parsed_date, None)
    incident = Incident(
        date=parsed_date,
        title=data.title,
        severity=data.severity,
        category=data.category,
        description=data.description,
        location=data.location,
        lat=data.lat,
        lon=data.lon,
        flight_id=data.flight_id,
        pilot_id=data.pilot_id,
        vehicle_id=data.vehicle_id,
        reported_by_id=user.id,
        equipment_grounded=data.equipment_grounded,
        damage_description=data.damage_description,
        estimated_cost=data.estimated_cost,
        notes=data.notes,
        report_type=data.report_type,
        impact_level=data.impact_level,
        outcome_description=data.outcome_description,
    )
    db.add(incident)
    db.flush()
    log_action(db, user.id, user.display_name, "create", "incident", incident.id, incident.title,
               details=f"Reported incident: {incident.title} (severity={incident.severity})")
    _ground_vehicle_if_needed(incident, db, user)
    db.commit()
    db.refresh(incident)
    return _enrich(incident, db)


def _check_resolve_allowed(db: Session, user: User, incident: Incident, update_data: dict) -> None:
    """Raise 403 when the update changes a resolution field without incidents.resolve.

    Values are compared with the stored ones, so a form that echoes unchanged
    fields back is not refused.
    """
    changed = [f for f in RESOLVE_FIELDS if f in update_data and update_data[f] != getattr(incident, f)]
    if changed and not permissions_service.can(db, user, "incidents.resolve"):
        raise HTTPException(status_code=403, detail="You do not have permission to resolve or close incidents")


@router.patch("/{incident_id}", response_model=IncidentOut, responses=responses(401, 403, 404, 422))
def update_incident(incident_id: int, data: IncidentUpdate, db: DBSession, user: EditUser):
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail=INCIDENT_NOT_FOUND)
    permissions_service.require_record_access(db, user, "incidents.edit", incident.reported_by_id == user.id)
    was_grounded = bool(incident.equipment_grounded)
    update_data = data.model_dump(exclude_unset=True)
    if "date" in update_data and update_data["date"] is not None:
        try:
            update_data["date"] = date.fromisoformat(update_data["date"])
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid date format: {update_data['date']}")
    if "resolution_date" in update_data and update_data["resolution_date"] is not None:
        try:
            update_data["resolution_date"] = date.fromisoformat(update_data["resolution_date"])
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid resolution_date format: {update_data['resolution_date']}")
    require_choices(update_data, incident, INCIDENT_CHOICES)
    _check_resolve_allowed(db, user, incident, update_data)
    if "date" in update_data or update_data.get("resolution_date") is not None:
        _check_dates(db, update_data.get("date", incident.date),
                     update_data.get("resolution_date", incident.resolution_date))
    for key, value in update_data.items():
        setattr(incident, key, value)
    log_action(db, user.id, user.display_name, "update", "incident", incident.id, incident.title,
               details=f"Updated incident fields: {', '.join(update_data.keys())}")
    _ground_vehicle_if_needed(incident, db, user, was_grounded)
    db.commit()
    db.refresh(incident)
    return _enrich(incident, db)


@router.delete("/{incident_id}", responses=responses(401, 404, 409))
def delete_incident(incident_id: int, db: DBSession, user: DeleteUser):
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail=INCIDENT_NOT_FOUND)
    title = incident.title
    from app.models.photo import Photo, PhotoIncident
    # Deleting an incident removes it for good, so a hold on a linked photo
    # protects the incident as it protects a flight from purge.
    held = (db.query(PhotoIncident.id).join(Photo, Photo.id == PhotoIncident.photo_id)
            .filter(PhotoIncident.incident_id == incident_id, Photo.legal_hold.is_(True)).first())
    if held:
        raise HTTPException(status_code=409, detail=INCIDENT_HELD)
    links = delete_links(db.query(PhotoIncident).filter(PhotoIncident.incident_id == incident_id))
    log_action(db, user.id, user.display_name, "delete", "incident", incident_id, title,
               changes=links or None, details=f"Deleted incident: {title}")
    db.delete(incident)
    db.commit()
    return {"ok": True}
