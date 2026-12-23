"""Org-level operating authority records: COAs and Part 107 waivers.

The unit's own authority to fly, tracked the way a pilot's Part 107 certificate
already is: issue and expiry dates, a derived status, attached documents, and a
feed into the compliance score. Reads need the authority.view permission, and
writes need authority.manage.
"""

from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints, field_validator, model_validator
from sqlalchemy import func

from app.constants import OPERATING_AUTHORITY_NOT_FOUND
from app.deps import DBSession
from app.models.user import User
from app.routers.auth import require_permission
from app.models.document import Document
from app.models.operating_authority import (
    AUTHORITY_TYPES,
    RECORD_STATUSES,
    OperatingAuthority,
    authority_status,
)
from app.config import settings
from app.responses import responses
from app.services import evidence
from app.services.audit import log_action
from app.services import permissions as permissions_service

router = APIRouter(prefix="/api/operating-authorities", tags=["operating-authorities"])

ViewUser = Annotated[User, Depends(require_permission("authority.view"))]
ManageUser = Annotated[User, Depends(require_permission("authority.manage"))]

DOCUMENT_ENTITY_TYPE = "operating_authority"


# The title is required: trimmed, never blank.
AuthorityTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
EXPIRY_BEFORE_ISSUE = "Expiry date cannot be before the issue date"


class AuthorityCreate(BaseModel):
    authority_type: str
    title: AuthorityTitle
    identifier: Optional[str] = None
    issue_date: Optional[date] = None
    expiry_date: Optional[date] = None
    record_status: str = "active"
    grounds_unit: bool = True
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _dates(self):
        if self.issue_date and self.expiry_date and self.expiry_date < self.issue_date:
            raise ValueError(EXPIRY_BEFORE_ISSUE)
        return self


class AuthorityUpdate(BaseModel):
    authority_type: Optional[str] = None
    title: Optional[AuthorityTitle] = None
    identifier: Optional[str] = None
    issue_date: Optional[date] = None
    expiry_date: Optional[date] = None
    record_status: Optional[str] = None
    grounds_unit: Optional[bool] = None
    notes: Optional[str] = None

    @field_validator("title")
    @classmethod
    def _not_null(cls, v):
        # Optional only so a patch can leave it out; a sent null is refused.
        if v is None:
            raise ValueError("cannot be empty")
        return v


def _validate(authority_type: Optional[str], record_status: Optional[str]) -> None:
    if authority_type is not None and authority_type not in AUTHORITY_TYPES:
        raise HTTPException(400, f"authority_type must be one of {sorted(AUTHORITY_TYPES)}")
    if record_status is not None and record_status not in RECORD_STATUSES:
        raise HTTPException(400, f"record_status must be one of {sorted(RECORD_STATUSES)}")


def _document_counts(db, authority_ids: list[int]) -> dict[int, int]:
    """Attached-document count per authority, in one query (avoids an N+1)."""
    if not authority_ids:
        return {}
    rows = (
        db.query(Document.entity_id, func.count(Document.id))
        .filter(
            Document.entity_type == DOCUMENT_ENTITY_TYPE,
            Document.entity_id.in_(authority_ids),
            Document.deleted_at.is_(None),
        )
        .group_by(Document.entity_id)
        .all()
    )
    return dict(rows)


def _serialize(a: OperatingAuthority, today: date, document_count: int = 0) -> dict:
    return {
        "id": a.id,
        "authority_type": a.authority_type,
        "identifier": a.identifier,
        "title": a.title,
        "issue_date": a.issue_date.isoformat() if a.issue_date else None,
        "expiry_date": a.expiry_date.isoformat() if a.expiry_date else None,
        "status": authority_status(a, today),
        "days_remaining": (a.expiry_date - today).days if a.expiry_date else None,
        "record_status": a.record_status,
        "grounds_unit": a.grounds_unit,
        "notes": a.notes,
        "document_count": document_count,
    }


@router.get("", responses=responses(401))
def list_authorities(db: DBSession, user: ViewUser, record_status: Optional[str] = None):
    """List operating authorities, newest expiry first. Superseded and
    not-applicable records are included unless filtered out."""
    q = db.query(OperatingAuthority)
    if record_status:
        _validate(None, record_status)
        q = q.filter(OperatingAuthority.record_status == record_status)
    authorities = q.order_by(
        OperatingAuthority.record_status,
        OperatingAuthority.expiry_date.is_(None),
        OperatingAuthority.expiry_date,
    ).all()
    today = date.today()
    counts = _document_counts(db, [a.id for a in authorities])
    return [_serialize(a, today, counts.get(a.id, 0)) for a in authorities]


@router.get("/{authority_id}", responses=responses(401, 404))
def get_authority(authority_id: int, db: DBSession, user: ViewUser):
    a = db.query(OperatingAuthority).filter(OperatingAuthority.id == authority_id).first()
    if not a:
        raise HTTPException(404, OPERATING_AUTHORITY_NOT_FOUND)
    counts = _document_counts(db, [a.id])
    return _serialize(a, date.today(), counts.get(a.id, 0))


@router.post("", status_code=201, responses=responses(400, 401))
def create_authority(data: AuthorityCreate, db: DBSession, user: ManageUser):
    _validate(data.authority_type, data.record_status)
    a = OperatingAuthority(**data.model_dump())
    db.add(a)
    db.flush()
    log_action(db, user.id, user.display_name, "create", "operating_authority", a.id, a.title)
    db.commit()
    return _serialize(a, date.today())


@router.patch("/{authority_id}", responses=responses(400, 401, 404, 422))
def update_authority(authority_id: int, data: AuthorityUpdate, db: DBSession, user: ManageUser):
    a = db.query(OperatingAuthority).filter(OperatingAuthority.id == authority_id).first()
    if not a:
        raise HTTPException(404, OPERATING_AUTHORITY_NOT_FOUND)
    update_data = data.model_dump(exclude_unset=True)
    _validate(update_data.get("authority_type"), update_data.get("record_status"))
    issue = update_data.get("issue_date", a.issue_date)
    expiry = update_data.get("expiry_date", a.expiry_date)
    if issue and expiry and expiry < issue:
        raise HTTPException(422, EXPIRY_BEFORE_ISSUE)
    for key, val in update_data.items():
        setattr(a, key, val)
    log_action(db, user.id, user.display_name, "update", "operating_authority", a.id, a.title,
               changes={k: str(v) for k, v in update_data.items()})
    db.commit()
    counts = _document_counts(db, [a.id])
    return _serialize(a, date.today(), counts.get(a.id, 0))


@router.delete("/{authority_id}", responses=responses(401, 403, 404, 409))
def delete_authority(authority_id: int, db: DBSession, user: ManageUser):
    a = db.query(OperatingAuthority).filter(OperatingAuthority.id == authority_id).first()
    if not a:
        raise HTTPException(404, OPERATING_AUTHORITY_NOT_FOUND)

    # Documents attach by (entity_type, entity_id) rather than a foreign key, and
    # SQLite reuses row ids, so leaving them behind would hand this authority's
    # paperwork to whichever record is created next. Admins delete them with the
    # record, which is why they are purged rather than kept restorable. Soft-deleted
    # documents still count as attached. A document on legal hold blocks the whole
    # delete for everyone, and any other attached document leaves it to admins.
    docs = db.query(Document).filter(
        Document.entity_type == DOCUMENT_ENTITY_TYPE,
        Document.entity_id == authority_id,
    ).all()
    if any(doc.legal_hold for doc in docs):
        raise HTTPException(409, "A document attached to this authority is on legal hold.")
    if docs and not permissions_service.acting_admin(user):
        raise HTTPException(403, "Only an admin can delete an authority that has documents attached.")
    files = [doc.file_path for doc in docs]
    for doc in docs:
        log_action(db, user.id, user.display_name, "delete", "document", doc.id, doc.title,
                   details=f"Deleted with operating authority {a.id}; sha256 {doc.sha256 or 'unknown'}")
        db.delete(doc)

    log_action(db, user.id, user.display_name, "delete", "operating_authority", a.id, a.title,
               details=f"Deleted {len(docs)} attached document(s)" if docs else None)
    db.delete(a)
    db.commit()
    for path in files:
        evidence.remove_file(path, settings.UPLOAD_DIR)
    return {"ok": True}
