from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from datetime import date
from typing import Annotated, Literal, Optional

from app.constants import RECORD_NOT_FOUND
from app.deps import DBSession
from app.routers.auth import require_permission
from app.services import permissions as permissions_service
from app.models.attachment import Attachment
from app.models.battery import Battery
from app.models.controller import Controller
from app.models.dock import Dock
from app.models.maintenance import MaintenanceRecord
from app.models.other_equipment import OtherEquipment
from app.models.sensor import SensorPackage
from app.models.user import User
from app.models.vehicle import Vehicle
from app.responses import responses
from app.services.documents_filed import refuse_if_documents_filed


# entity_type -> model. None means the type is allowed but has no table to
# verify against (existence check is skipped).
ENTITY_MODELS = {
    "vehicle": Vehicle,
    "battery": Battery,
    "controller": Controller,
    "dock": Dock,
    "sensor": SensorPackage,
    "attachment": Attachment,
    "organization": None,
    "other": OtherEquipment,
}

# "other" predates the other_equipment table, so legacy records have no
# entity_id; it stays optional for that type.
OPTIONAL_ENTITY_ID = {"other"}


def _validate_entity(db, entity_type: str, entity_id: int | None) -> None:
    """Reject unknown entity_type (400) and a missing entity_id row (404).

    "organization" has no table; the existence check is skipped and no
    entity_id is required. "other" accepts a null entity_id for legacy
    records but verifies the row when one is supplied."""
    if entity_type not in ENTITY_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid entity_type '{entity_type}'. Allowed: {', '.join(sorted(ENTITY_MODELS))}",
        )
    model = ENTITY_MODELS[entity_type]
    if model is not None:
        if entity_id is None:
            if entity_type not in OPTIONAL_ENTITY_ID:
                raise HTTPException(status_code=400, detail=f"entity_id is required for entity_type '{entity_type}'")
        elif not db.query(model).filter(model.id == entity_id).first():
            raise HTTPException(status_code=404, detail=f"{entity_type} #{entity_id} not found")


MaintenanceType = Literal["scheduled", "unscheduled", "inspection"]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
DUE_BEFORE_PERFORMED = "Next due date cannot be before the performed date"


def _check_due_after_performed(performed: date | None, next_due: date | None) -> None:
    if performed and next_due and next_due < performed:
        raise HTTPException(status_code=422, detail=DUE_BEFORE_PERFORMED)


class MaintenanceCreate(BaseModel):
    entity_type: str
    entity_id: Optional[int] = None
    maintenance_type: MaintenanceType = "scheduled"
    description: Description
    performed_by: Optional[str] = Field(None, max_length=200)
    performed_date: Optional[date] = None
    next_due_date: Optional[date] = None
    next_due_hours: Optional[float] = Field(None, ge=0)
    cost: Optional[float] = Field(None, ge=0)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _due_after_performed(self):
        if self.performed_date and self.next_due_date and self.next_due_date < self.performed_date:
            raise ValueError(DUE_BEFORE_PERFORMED)
        return self


class MaintenanceUpdate(BaseModel):
    entity_type: Optional[str] = None
    entity_id: Optional[int] = None
    maintenance_type: Optional[MaintenanceType] = None
    description: Optional[Description] = None
    performed_by: Optional[str] = Field(None, max_length=200)
    performed_date: Optional[date] = None
    next_due_date: Optional[date] = None
    next_due_hours: Optional[float] = Field(None, ge=0)
    cost: Optional[float] = Field(None, ge=0)
    notes: Optional[str] = None


class MaintenanceOut(BaseModel):
    id: int
    entity_type: str
    entity_id: int
    maintenance_type: str
    description: str
    performed_by: Optional[str] = None
    performed_date: Optional[date] = None
    next_due_date: Optional[date] = None
    next_due_hours: Optional[float] = None
    cost: Optional[float] = None
    notes: Optional[str] = None
    created_by_id: Optional[int] = None

    model_config = {"from_attributes": True}


router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])

MAINTENANCE_EDIT = "maintenance.edit"

ViewUser = Annotated[User, Depends(require_permission("maintenance.view"))]
CreateUser = Annotated[User, Depends(require_permission("maintenance.create"))]
EditUser = Annotated[User, Depends(require_permission(MAINTENANCE_EDIT))]


def _require_edit(db, user: User, record: MaintenanceRecord) -> None:
    """Raise 403 unless the user's maintenance.edit level covers this record."""
    permissions_service.require_record_access(db, user, MAINTENANCE_EDIT, record.created_by_id == user.id)


@router.get("", response_model=list[MaintenanceOut])
def list_maintenance(
    db: DBSession,
    user: ViewUser,
    entity_type: str | None = None,
    entity_id: int | None = None,
    upcoming: bool = False):
    q = db.query(MaintenanceRecord)
    if entity_type:
        q = q.filter(MaintenanceRecord.entity_type == entity_type)
    if entity_id:
        q = q.filter(MaintenanceRecord.entity_id == entity_id)
    if upcoming:
        # A due date a later record for the same task replaced is not upcoming.
        from app.services.maintenance_due import superseded_record_ids
        superseded = superseded_record_ids(db)
        q = q.filter(MaintenanceRecord.next_due_date.isnot(None)).order_by(MaintenanceRecord.next_due_date)
        rows = [m for m in q.all() if m.id not in superseded][:200]
    else:
        rows = q.order_by(MaintenanceRecord.performed_date.desc()).limit(200).all()
    return [MaintenanceOut.model_validate(m) for m in rows]


@router.get("/{record_id}", response_model=MaintenanceOut, responses=responses(401, 404))
def get_maintenance(record_id: int, db: DBSession, user: ViewUser):
    record = db.query(MaintenanceRecord).filter(MaintenanceRecord.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail=RECORD_NOT_FOUND)
    return MaintenanceOut.model_validate(record)


@router.post("", response_model=MaintenanceOut, responses=responses(401))
def create_maintenance(data: MaintenanceCreate, db: DBSession, admin: CreateUser):
    from app.services.audit import log_action
    _validate_entity(db, data.entity_type, data.entity_id)
    # entity_id is NOT NULL in the table; table-less types ("other",
    # "organization") use the same sentinel 0 as schedule completion.
    payload = data.model_dump()
    if payload["entity_id"] is None:
        payload["entity_id"] = 0
    record = MaintenanceRecord(**payload, created_by_id=admin.id)
    db.add(record)
    db.flush()
    log_action(db, admin.id, admin.display_name, "create", "maintenance", record.id, record.description[:100] if record.description else None)
    db.commit()
    db.refresh(record)
    return MaintenanceOut.model_validate(record)


def _resolve_entity_change(db, record, update_data: dict) -> None:
    """When an update touches entity_type/entity_id, validate the target entity
    and normalize the sentinel 0 for types whose id is optional. Mutates
    update_data in place; raises 400 on an invalid combination."""
    if "entity_type" not in update_data and "entity_id" not in update_data:
        return
    new_type = update_data.get("entity_type", record.entity_type)
    id_optional = ENTITY_MODELS.get(new_type) is None or new_type in OPTIONAL_ENTITY_ID
    # Changing to a different table-backed type requires a fresh entity_id;
    # the old id must not be reinterpreted against the new type's table.
    if new_type != record.entity_type and "entity_id" not in update_data:
        if id_optional:
            update_data["entity_id"] = 0
        else:
            raise HTTPException(status_code=400, detail=f"entity_id is required when changing entity_type to '{new_type}'")
    new_id = update_data.get("entity_id", record.entity_id)
    # The stored sentinel 0 ("no entity") is None for validation.
    _validate_entity(db, new_type, new_id or None)
    if id_optional and not new_id:
        update_data["entity_id"] = 0


@router.patch("/{record_id}", response_model=MaintenanceOut, responses=responses(401, 404))
def update_maintenance(record_id: int, data: MaintenanceUpdate, db: DBSession, admin: EditUser):
    from app.services.audit import log_action
    record = db.query(MaintenanceRecord).filter(MaintenanceRecord.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail=RECORD_NOT_FOUND)
    _require_edit(db, admin, record)
    update_data = data.model_dump(exclude_unset=True)
    _check_due_after_performed(update_data.get("performed_date", record.performed_date),
                               update_data.get("next_due_date", record.next_due_date))
    _resolve_entity_change(db, record, update_data)
    for key, value in update_data.items():
        setattr(record, key, value)
    log_action(db, admin.id, admin.display_name, "update", "maintenance", record.id, record.description[:100] if record.description else None)
    db.commit()
    db.refresh(record)
    return MaintenanceOut.model_validate(record)


@router.delete("/{record_id}", responses=responses(401, 404, 409))
def delete_maintenance(record_id: int, db: DBSession, admin: EditUser):
    from app.services.audit import log_action
    record = db.query(MaintenanceRecord).filter(MaintenanceRecord.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail=RECORD_NOT_FOUND)
    _require_edit(db, admin, record)
    refuse_if_documents_filed(db, "maintenance", record.id)
    log_action(db, admin.id, admin.display_name, "delete", "maintenance", record.id, record.description[:100] if record.description else None)
    db.delete(record)
    db.commit()
    return {"ok": True}
