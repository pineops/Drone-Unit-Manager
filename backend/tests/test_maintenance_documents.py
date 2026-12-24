"""A maintenance record or schedule with documents filed under it cannot be
deleted (409). Documents attach by (entity_type, entity_id), not a foreign
key, and SQLite reuses row ids, so deleting the record would hand its
paperwork to the next one created. Soft-deleted documents count too."""

from datetime import date, datetime, timezone

import pytest

from app.models.document import Document
from app.models.maintenance import MaintenanceRecord
from app.models.maintenance_schedule import MaintenanceSchedule


def _record(db):
    r = MaintenanceRecord(entity_type="organization", entity_id=0, maintenance_type="inspection",
                          description="Annual inspection", performed_date=date(2026, 3, 1))
    db.add(r)
    db.commit()
    return r


def _schedule(db):
    s = MaintenanceSchedule(name="Quarterly check", entity_type="organization", frequency="quarterly")
    db.add(s)
    db.commit()
    return s


def _file(db, entity_type, entity_id, **kw):
    db.add(Document(entity_type=entity_type, entity_id=entity_id, document_type="other", title="Work order",
                    filename="w.pdf", file_path="documents/w.pdf", mime_type="application/pdf",
                    file_size_bytes=10, **kw))
    db.commit()


KINDS = [("maintenance", _record, "/api/maintenance/{}", MaintenanceRecord),
         ("maintenance_schedule", _schedule, "/api/maintenance/schedules/{}", MaintenanceSchedule)]


@pytest.mark.parametrize("entity_type,make,url,model", KINDS)
def test_a_record_with_a_filed_document_is_not_deleted(client, db, admin_headers, entity_type, make, url, model):
    item = make(db)
    _file(db, entity_type, item.id)

    resp = client.delete(url.format(item.id), headers=admin_headers)

    assert resp.status_code == 409
    assert "documents" in resp.json()["detail"]
    db.expire_all()
    assert db.get(model, item.id) is not None


@pytest.mark.parametrize("entity_type,make,url,model", KINDS)
def test_a_soft_deleted_document_still_counts(client, db, admin_headers, entity_type, make, url, model):
    item = make(db)
    _file(db, entity_type, item.id, deleted_at=datetime(2026, 3, 2, tzinfo=timezone.utc))

    assert client.delete(url.format(item.id), headers=admin_headers).status_code == 409


@pytest.mark.parametrize("entity_type,make,url,model", KINDS)
def test_a_record_without_documents_is_deleted(client, db, admin_headers, entity_type, make, url, model):
    item = make(db)
    other = make(db)
    _file(db, entity_type, other.id)  # filed under another record
    item_id = item.id

    assert client.delete(url.format(item_id), headers=admin_headers).status_code == 200
    db.expire_all()
    assert db.get(model, item_id) is None
