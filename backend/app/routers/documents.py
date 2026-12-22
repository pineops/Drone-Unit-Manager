"""Document management endpoints for uploading, viewing, and organizing files.

Supports attaching documents to pilots, vehicles, and certifications with
file-type validation and path-traversal protection.
"""

import hashlib
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import selectinload
from pydantic import BaseModel

from app.config import settings
from app.constants import DOCUMENT_NOT_FOUND, ACCESS_DENIED
from app.deps import DBSession, SessionAdmin, UploadForm, require_form_user
from app.models.attachment import Attachment
from app.models.battery import Battery
from app.models.certification import PilotCertification
from app.models.controller import Controller
from app.models.dock import Dock
from app.models.document import Document
from app.models.maintenance import MaintenanceRecord
from app.models.maintenance_schedule import MaintenanceSchedule
from app.models.operating_authority import OperatingAuthority
from app.models.other_equipment import OtherEquipment
from app.models.pilot import Pilot
from app.models.sensor import SensorPackage
from app.models.vehicle import Vehicle
from app.models.user import User
from app.schemas.document import DocumentOut, NameText
from app.responses import responses
from app.routers.auth import require_permission
from app.services import evidence
from app.services import permissions as permissions_service
from app.services.audit import compute_changes, log_action
from app.services.file_validation import is_inline_safe, mime_for_filename, user_file_headers
from app.routers.folders import _live_folder

router = APIRouter(prefix="/api/documents", tags=["documents"])

FILES_EDIT = "files.edit"
ViewUser = Annotated[User, Depends(require_permission("files.view"))]
UploadPermissionForm = Annotated[UploadForm, Depends(require_form_user("files.upload"))]
EditUser = Annotated[User, Depends(require_permission(FILES_EDIT))]
CustodyUser = Annotated[User, Depends(require_permission("files.custody"))]

# Whitelist of permitted file extensions for document uploads
ALLOWED_DOCUMENT_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".rtf",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".tif",
    ".ppt", ".pptx", ".odt", ".ods", ".odp",
}

# Permitted parent entity types for document attachment. Anything outside
# this set would let a client steer the upload path to an unintended
# directory. "general" is for standalone documents (forms, authorizations)
# uploaded from the Documents page with no parent entity.
ALLOWED_ENTITY_TYPES = {
    "pilot", "vehicle", "certification",
    "battery", "controller", "dock", "sensor", "attachment", "other",
    "maintenance", "maintenance_schedule",
    "operating_authority",
    "general",
}

# The record each entity_type's entity_id names ("general" has none).
ENTITY_MODELS = {
    "pilot": Pilot, "vehicle": Vehicle, "certification": PilotCertification,
    "battery": Battery, "controller": Controller, "dock": Dock, "sensor": SensorPackage,
    "attachment": Attachment, "other": OtherEquipment,
    "maintenance": MaintenanceRecord, "maintenance_schedule": MaintenanceSchedule,
    "operating_authority": OperatingAuthority,
}


def _doc_to_out(doc: Document) -> DocumentOut:
    """Convert a Document ORM instance to its API response schema with a view URL."""
    out = DocumentOut.model_validate(doc)
    out.certification_pilot_id = doc.certification.pilot_id if doc.certification else None
    out.view_url = f"/api/documents/{doc.id}/view"
    return out


def _live_document(db, doc_id: int) -> Document:
    """The document, unless it is missing or deleted.

    Raises:
        HTTPException: 404 either way; a deleted document is out of reach until restored.
    """
    doc = db.query(Document).filter(Document.id == doc_id, Document.deleted_at.is_(None)).first()
    if not doc:
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND)
    return doc


def _document_or_404(db, doc_id: int) -> Document:
    """The document whether deleted or not, for the restore, hold and purge routes."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND)
    return doc


def _document_entity_fks(entity_type: str, entity_id):
    """Map an entity_type/id to the specific FK column it populates.
    Returns (pilot_id, vehicle_id, certification_id)."""
    return (
        entity_id if entity_type == "pilot" else None,
        entity_id if entity_type == "vehicle" else None,
        entity_id if entity_type == "certification" else None,
    )


def _validate_document_request(entity_type: str, entity_id, ext: str) -> None:
    """Validate the entity type/id combination and file extension for an upload.
    Raises 400 on any violation."""
    # entity_type is part of the destination path, so it must be allowlisted;
    # a free-form value would let the client steer the write to arbitrary dirs.
    if entity_type not in ALLOWED_ENTITY_TYPES:
        raise HTTPException(400, f"entity_type must be one of {sorted(ALLOWED_ENTITY_TYPES)}")
    if entity_type != "general" and entity_id is None:
        raise HTTPException(400, f"entity_id is required for entity_type '{entity_type}'")
    if entity_type == "general" and entity_id is not None:
        raise HTTPException(400, "entity_id is not used for entity_type 'general'")
    # An extension is required: the served content type is derived from it.
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise HTTPException(400, f"File type '{ext or '(none)'}' not allowed.")


def _check_entity_exists(db, entity_type: str, entity_id) -> None:
    """Raises 404 when entity_id names no record of entity_type."""
    model = ENTITY_MODELS.get(entity_type)
    if model is not None and db.get(model, entity_id) is None:
        raise HTTPException(404, f"No {entity_type.replace('_', ' ')} with id {entity_id}")


def _check_own_record(db, user, entity_type: str, entity_id) -> None:
    """At Own, a user attaches documents to their own pilot record and
    certifications only; at All, to anyone's. Raises 403 otherwise."""
    if entity_type not in ("pilot", "certification"):
        return
    if permissions_service.level(db, user, "files.upload") == permissions_service.ALL:
        return
    owner = entity_id
    if entity_type == "certification":
        cert = db.get(PilotCertification, entity_id)
        owner = cert.pilot_id if cert else None
    if owner is None or owner != user.pilot_id:
        raise HTTPException(403, "You can only attach documents to your own record")


class DocumentUploadFields(BaseModel):
    """The text fields sent with a document upload."""

    entity_type: str  # see ALLOWED_ENTITY_TYPES; "general" has no parent entity
    document_type: str  # classification label, e.g. "insurance", "manual"
    title: NameText
    entity_id: int | None = None  # required unless entity_type is "general"
    notes: str | None = None
    folder_id: int | None = None


@router.post("/upload", response_model=DocumentOut, responses=responses(400, 403, 404, 413))
async def upload_document(db: DBSession, upload: UploadPermissionForm):
    """Upload a document, optionally attached to a parent entity.

    The form holds the file and DocumentUploadFields.

    Args:
        db: Database session.
        upload: The form, read once the user is known to hold the upload permission.

    Returns:
        The created document record.
    """
    admin = upload.user
    file = upload.file
    fields = upload.fields(DocumentUploadFields)
    entity_type, entity_id = fields.entity_type, fields.entity_id
    # Strip any directory components from the client-supplied filename. A
    # filename like "../../etc/passwd" would otherwise let the upload land
    # outside upload_dir via path concatenation. Both slash types count: a
    # Windows path keeps its backslashes on a Linux server otherwise.
    safe_filename = Path((file.filename or "upload").replace("\\", "/")).name or "upload"
    ext = Path(safe_filename).suffix.lower()
    _validate_document_request(entity_type, entity_id, ext)
    _check_entity_exists(db, entity_type, entity_id)
    _check_own_record(db, admin, entity_type, entity_id)
    if fields.folder_id is not None:
        _live_folder(db, fields.folder_id)

    # Path build + realpath containment stays inline: the resolved.relative_to
    # check is the taint sanitizer for the write below, and moving it into a
    # helper hides it from static path-traversal analysis.
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    if entity_id is None:
        upload_dir = upload_root / "documents" / entity_type
    else:
        upload_dir = upload_root / "documents" / entity_type / str(entity_id)
    upload_dir.mkdir(parents=True, exist_ok=True)

    # A generated name keeps two uploads of the same file name apart; the name
    # the user gave stays in Document.filename for display and download.
    dest = upload_dir / f"{uuid.uuid4().hex}{ext}"

    # Final realpath check — even with sanitization above, defend in depth.
    resolved = dest.resolve()
    try:
        resolved.relative_to(upload_root)
    except ValueError:
        raise HTTPException(400, "Resolved upload path escapes upload root")

    contents = await file.read()
    if len(contents) > settings.MAX_UPLOAD_SIZE:
        raise HTTPException(413, f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE // (1024*1024)}MB")
    from app.services.file_validation import is_executable, matches_extension
    if is_executable(contents[:512]):
        raise HTTPException(400, "Executable file uploads are not allowed")
    if not matches_extension(contents[:1024], ext):
        raise HTTPException(400, f"File content does not match its '{ext}' extension")
    dest.write_bytes(contents)

    # Map entity_type to the appropriate foreign key column
    pilot_id, vehicle_id, certification_id = _document_entity_fks(entity_type, entity_id)

    doc = Document(
        pilot_id=pilot_id,
        vehicle_id=vehicle_id,
        certification_id=certification_id,
        entity_type=entity_type,
        entity_id=entity_id,
        document_type=fields.document_type,
        title=fields.title,
        filename=safe_filename,
        file_path=str(dest),
        mime_type=mime_for_filename(dest.name),
        file_size_bytes=len(contents),
        sha256=hashlib.sha256(contents).hexdigest(),
        notes=fields.notes,
        folder_id=fields.folder_id,
        uploaded_by_id=admin.id,
    )
    db.add(doc)
    db.flush()
    log_action(db, admin.id, admin.display_name, "upload", "document", doc.id, fields.title,
               details=f"{safe_filename}, {len(contents)} bytes, {entity_type}"
                       + (f" #{entity_id}" if entity_id is not None else "")
                       + f", sha256 {doc.sha256}")
    db.commit()
    db.refresh(doc)
    return _doc_to_out(doc)


@router.get("", response_model=list[DocumentOut])
def list_documents(
    db: DBSession,
    user: ViewUser,
    entity_type: str | None = None,
    entity_id: int | None = None):
    """List documents with optional filtering by entity type and ID.

    Args:
        entity_type: Filter by parent entity type (pilot, vehicle, certification).
        entity_id: Filter by parent entity ID.

    Returns:
        List of document records, newest first.
    """
    q = db.query(Document).filter(Document.deleted_at.is_(None))
    if entity_type:
        q = q.filter(Document.entity_type == entity_type)
    if entity_id:
        q = q.filter(Document.entity_id == entity_id)
    rows = q.options(selectinload(Document.certification)).order_by(Document.uploaded_at.desc()).all()
    return [_doc_to_out(r) for r in rows]


@router.get("/{doc_id}/view", responses=responses(403, 404))
def view_document(
    doc_id: int,
    db: DBSession,
    user: ViewUser,
):
    """Serve a document file for viewing or download.

    PDFs are served inline; all other types as attachments.
    Includes path-traversal prevention.

    Args:
        doc_id: The document record ID.

    Returns:
        FileResponse with the document contents.
    """
    doc = _live_document(db, doc_id)

    # Path traversal prevention
    resolved = Path(doc.file_path).resolve()
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    if not resolved.is_relative_to(upload_root):
        raise HTTPException(status_code=403, detail=ACCESS_DENIED)

    file_path = resolved  # serve the path that was checked
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found on disk")

    # Type comes from the stored file's extension, never the upload's claimed
    # type, so a record saved with a spoofed type cannot be served as HTML.
    # PDFs and images display inline; everything else downloads.
    mime = mime_for_filename(doc.filename or str(file_path))
    log_action(db, user.id, user.display_name, "view", "document", doc.id, doc.title or doc.filename)
    db.commit()
    return FileResponse(
        path=str(file_path),
        media_type=mime,
        filename=doc.filename,
        content_disposition_type="inline" if is_inline_safe(mime) else "attachment",
        headers=user_file_headers(mime),
    )


class DocumentUpdate(BaseModel):
    """Schema for partial document metadata updates."""
    title: NameText | None = None
    document_type: str | None = None
    notes: str | None = None
    folder_id: int | None = None


@router.patch("/{doc_id}", response_model=DocumentOut, responses=responses(404, 409))
def update_document(
    doc_id: int,
    data: DocumentUpdate,
    db: DBSession,
    user: EditUser,
):
    """Update a document's metadata (title, type, notes, folder).

    Args:
        doc_id: The document record ID.
        data: Fields to update (only provided fields are changed).

    Returns:
        The updated document record.
    """
    doc = _live_document(db, doc_id)
    permissions_service.require_record_access(db, user, FILES_EDIT, permissions_service.owns_document(db, user, doc))
    update_fields = data.model_dump(exclude_unset=True)
    # A held document can still be refiled; what it says stays frozen.
    if set(update_fields) - {"folder_id"}:
        evidence.check_editable(doc)
    if update_fields.get("folder_id") is not None:
        _live_folder(db, update_fields["folder_id"])
    changes = compute_changes(doc, update_fields, list(update_fields))
    for key, value in update_fields.items():
        setattr(doc, key, value)
    if changes:
        log_action(db, user.id, user.display_name, "update", "document", doc.id,
                   doc.title or doc.filename, changes=changes)
    db.commit()
    db.refresh(doc)
    return _doc_to_out(doc)


@router.delete("/{doc_id}", responses=responses(404, 409))
def delete_document(
    doc_id: int,
    db: DBSession,
    admin: EditUser,
):
    """Move a document to Recently deleted. The file stays, so a role holding
    files.custody can restore it; only an admin purge removes it for good."""
    doc = _live_document(db, doc_id)
    permissions_service.require_record_access(db, admin, FILES_EDIT, permissions_service.owns_document(db, admin, doc))
    evidence.soft_delete(doc, admin)
    log_action(db, admin.id, admin.display_name, "delete", "document", doc_id, doc.title or doc.filename)
    db.commit()
    return {"ok": True}


@router.get("/deleted", responses=responses(401, 403))
def list_deleted_documents(db: DBSession, _user: CustodyUser):
    """Deleted documents, newest deletion first."""
    docs = (db.query(Document).filter(Document.deleted_at.is_not(None))
            .order_by(Document.deleted_at.desc()).all())
    user_ids = {d.deleted_by_id for d in docs if d.deleted_by_id}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return [evidence.deleted_row(d, d.title or d.filename, users) for d in docs]


@router.post("/{doc_id}/restore", responses=responses(401, 403, 404, 409))
def restore_document(doc_id: int, db: DBSession, user: CustodyUser):
    """Bring a deleted document back where it was."""
    doc = _document_or_404(db, doc_id)
    evidence.restore(doc)
    log_action(db, user.id, user.display_name, "restore", "document", doc_id, doc.title or doc.filename)
    db.commit()
    return {"ok": True}


@router.put("/{doc_id}/hold", responses=responses(401, 403, 404))
def set_document_hold(doc_id: int, data: evidence.HoldUpdate, request: Request, db: DBSession, user: CustodyUser):
    """Place or release a legal hold. A held document cannot be deleted or purged.
    Only an admin, signed in with a session, releases one, and gives a reason."""
    details = evidence.check_release(request, user, data)
    doc = _document_or_404(db, doc_id)
    if doc.legal_hold != data.legal_hold:
        doc.legal_hold = data.legal_hold
        log_action(db, user.id, user.display_name, "hold" if data.legal_hold else "release_hold",
                   "document", doc_id, doc.title or doc.filename, details=details)
        db.commit()
    return {"ok": True, "legal_hold": doc.legal_hold}


@router.delete("/{doc_id}/purge", responses=responses(401, 403, 404, 409))
def purge_document(doc_id: int, db: DBSession, admin: SessionAdmin):
    """Remove a deleted document for good, file and record. Refused unless the
    document is already deleted and not on legal hold."""
    doc = _document_or_404(db, doc_id)
    evidence.check_purgeable(doc)
    file_path = doc.file_path
    log_action(db, admin.id, admin.display_name, "purge", "document", doc_id, doc.title or doc.filename,
               details=f"sha256 {doc.sha256 or 'not recorded'}")
    db.delete(doc)
    db.commit()
    # The file goes only once the record is gone, so a failed commit leaves both.
    evidence.remove_file(file_path, settings.UPLOAD_DIR)
    return {"ok": True}
