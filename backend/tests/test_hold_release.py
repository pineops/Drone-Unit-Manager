"""Releasing a legal hold: admin only, with a reason, on the audit log.

Placing a hold stays with files.custody. Taking one off is the step that lets
evidence be deleted and purged, so only an admin at a signed-in browser may do
it, and must say why.
"""

import pytest

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.photo import Photo


@pytest.fixture
def held(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    doc = Document(entity_type="general", document_type="other", title="Statement", filename="s.pdf",
                   file_path=str(tmp_path / "s.pdf"), mime_type="application/pdf", file_size_bytes=1,
                   legal_hold=True)
    photo = Photo(filename="p.png", original_filename="p.png", mime_type="image/png", legal_hold=True)
    db.add_all([doc, photo])
    db.commit()
    return {"documents": doc.id, "photos": photo.id}


def _url(kind, held):
    return f"/api/{kind}/{held[kind]}/hold"


def _is_held(db, kind, item_id) -> bool:
    db.expire_all()
    return db.get(Document if kind == "documents" else Photo, item_id).legal_hold


@pytest.mark.parametrize("kind", ["documents", "photos"])
def test_supervisor_cannot_release(client, db, supervisor_headers, held, kind):
    resp = client.put(_url(kind, held), headers=supervisor_headers,
                      json={"legal_hold": False, "reason": "Case closed"})

    assert resp.status_code == 403
    assert _is_held(db, kind, held[kind])


@pytest.mark.parametrize("kind", ["documents", "photos"])
def test_supervisor_can_still_place_a_hold(client, db, supervisor_headers, held, kind):
    item_id = held[kind]
    model = Document if kind == "documents" else Photo
    db.get(model, item_id).legal_hold = False
    db.commit()

    resp = client.put(_url(kind, held), headers=supervisor_headers, json={"legal_hold": True})

    assert resp.status_code == 200
    assert _is_held(db, kind, item_id)


@pytest.mark.parametrize("kind", ["documents", "photos"])
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_release_needs_a_reason(client, db, admin_headers, held, kind, reason):
    body = {"legal_hold": False} if reason is None else {"legal_hold": False, "reason": reason}

    resp = client.put(_url(kind, held), headers=admin_headers, json=body)

    assert resp.status_code == 422
    assert "reason" in resp.text.lower()
    assert _is_held(db, kind, held[kind])


@pytest.mark.parametrize("kind", ["documents", "photos"])
def test_admin_release_is_audited_with_its_reason(client, db, admin_headers, held, kind):
    resp = client.put(_url(kind, held), headers=admin_headers,
                      json={"legal_hold": False, "reason": "  Case 0000 closed by court order  "})

    assert resp.status_code == 200, resp.text
    assert resp.json()["legal_hold"] is False
    assert not _is_held(db, kind, held[kind])
    entry = db.query(AuditLog).filter(AuditLog.action == "release_hold").one()
    assert entry.entity_id == held[kind]
    assert entry.details == "Reason: Case 0000 closed by court order"


def test_reason_is_bounded(client, admin_headers, held):
    resp = client.put(_url("photos", held), headers=admin_headers,
                      json={"legal_hold": False, "reason": "x" * 501})

    assert resp.status_code == 422
