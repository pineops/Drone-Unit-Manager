"""Refuse to delete a record while documents are filed under it."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.document import Document


def refuse_if_documents_filed(db: Session, entity_type: str, entity_id: int) -> None:
    """409 when any document, soft-deleted ones included, is filed under the
    record. Documents attach by (entity_type, entity_id), not a foreign key,
    and SQLite reuses row ids: deleting the record would hand its documents
    to whichever record gets the id next."""
    filed = db.query(Document.id).filter(Document.entity_type == entity_type,
                                         Document.entity_id == entity_id).first()
    if filed is not None:
        raise HTTPException(409, "This record has documents filed under it, so it cannot be deleted. "
                                 "Delete each document, then have an administrator purge it from "
                                 "Recently deleted. A document on legal hold cannot be purged.")
