"""Long-lived API tokens: creation, scoping, and request authentication.

Tokens are admin-created, shown once, stored hashed, and act as their
owning user. Enforcement layers under test: read_only blocks non-GET,
area scopes gate by route prefix, and sensitive areas (auth, settings,
the token API itself) are denied to every token.
"""

import pytest

from app.models.api_token import ApiToken


def _create_token(client, admin_headers, **overrides):
    payload = {"name": "Home Assistant", "read_only": True, **overrides}
    resp = client.post("/api/api-tokens", headers=admin_headers, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_create_returns_token_once_and_lists_prefix_only(client, db, admin_headers):
    created = _create_token(client, admin_headers)
    assert created["token"].startswith("dum_")
    assert created["read_only"] is True
    assert created["scopes"] is None

    listing = client.get("/api/api-tokens", headers=admin_headers).json()
    assert len(listing) == 1
    assert "token" not in listing[0]
    assert created["token"].startswith(listing[0]["token_prefix"])
    # Only the hash is stored
    row = db.query(ApiToken).one()
    assert created["token"] not in (row.token_hash, row.token_prefix)


def test_token_reads_scoped_area(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["fleet"])["token"]

    resp = client.get("/api/vehicles", headers=_bearer(token))
    assert resp.status_code == 200, resp.text


def test_fleet_token_reads_fleet_options(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["fleet"])["token"]

    assert client.get("/api/fleet/options", headers=_bearer(token)).status_code == 200


def test_pilots_token_reads_flight_requirements(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["pilots"])["token"]

    assert client.get("/api/requirements", headers=_bearer(token)).status_code == 200
    assert client.get("/api/requirements/status", headers=_bearer(token)).status_code == 200


def test_all_areas_token_reads_flight_requirements(client, admin_headers):
    token = _create_token(client, admin_headers)["token"]

    assert client.get("/api/requirements", headers=_bearer(token)).status_code == 200


def test_flights_token_cannot_read_flight_requirements(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["flights"])["token"]

    assert client.get("/api/requirements", headers=_bearer(token)).status_code == 403


def test_token_blocked_outside_scope(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["flights"])["token"]

    resp = client.get("/api/vehicles", headers=_bearer(token))
    assert resp.status_code == 403


def test_read_only_token_cannot_write(client, admin_headers):
    token = _create_token(client, admin_headers, scopes=["fleet"])["token"]

    resp = client.post("/api/batteries", headers=_bearer(token), json={"serial_number": "TOK-B1"})
    assert resp.status_code == 403


def test_read_write_token_can_write_in_scope(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False, scopes=["fleet"])["token"]

    resp = client.post("/api/batteries", headers=_bearer(token), json={"serial_number": "TOK-B2"})
    assert resp.status_code == 200, resp.text


def test_sensitive_areas_denied_to_all_tokens(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False)["token"]

    assert client.get("/api/auth/me", headers=_bearer(token)).status_code == 403
    assert client.get("/api/settings/timezone", headers=_bearer(token)).status_code == 403
    assert client.get("/api/api-tokens", headers=_bearer(token)).status_code == 403
    assert client.post("/api/api-tokens", headers=_bearer(token), json={"name": "x"}).status_code == 403


def test_revoked_token_is_rejected(client, admin_headers):
    created = _create_token(client, admin_headers, scopes=["fleet"])
    assert client.get("/api/vehicles", headers=_bearer(created["token"])).status_code == 200

    assert client.delete(f"/api/api-tokens/{created['id']}", headers=admin_headers).status_code == 200
    assert client.get("/api/vehicles", headers=_bearer(created["token"])).status_code == 401


def test_unknown_scope_rejected(client, admin_headers):
    resp = client.post("/api/api-tokens", headers=admin_headers,
                       json={"name": "bad", "scopes": ["everything"]})
    assert resp.status_code == 400


def test_token_management_is_admin_only(client, pilot_headers):
    assert client.get("/api/api-tokens", headers=pilot_headers).status_code == 403
    assert client.post("/api/api-tokens", headers=pilot_headers, json={"name": "x"}).status_code == 403


def test_garbage_dum_token_is_401(client):
    assert client.get("/api/vehicles", headers=_bearer("dum_notarealtoken")).status_code == 401


# Phase 6: the owner is checked on every request, evidence actions need a
# signed-in session, and the reports scope stops at the import routes.

def test_token_stops_when_owner_deactivated(client, db, admin_headers, admin_user):
    token = _create_token(client, admin_headers, scopes=["fleet"])["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    admin_user.is_active = False
    db.commit()

    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 401


def test_token_stops_when_owner_no_longer_admin(client, db, admin_headers, admin_user):
    """The request-time owner check, a backstop for a role changed outside the
    Users screen: the Users screen also revokes the token (see below)."""
    token = _create_token(client, admin_headers, scopes=["fleet"])["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    admin_user.role = "supervisor"
    db.commit()
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 401

    # Checked on each request, not at issue: made admin again, it works again.
    admin_user.role = "admin"
    db.commit()
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200


def test_token_stops_while_owner_is_dormant_locked(client, db, admin_headers, admin_user):
    """The inactivity lock stops the owner's tokens at request time. It does
    not revoke them: once the account is unlocked they work again."""
    from datetime import datetime, timezone
    created = _create_token(client, admin_headers, scopes=["fleet"])
    token = created["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    admin_user.locked_at = datetime.now(timezone.utc)
    admin_user.lock_reason = "inactivity"
    db.commit()
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 401

    db.expire_all()
    assert db.get(ApiToken, created["id"]).revoked_at is None

    admin_user.locked_at = None
    admin_user.lock_reason = None
    db.commit()
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200


def test_token_stops_when_owner_has_gone_dormant_without_a_sign_in_attempt(client, db, admin_headers, admin_user):
    """An owner past the inactivity period is refused by date on the token
    request itself, even though nobody tried to sign in to set the lock. The
    request locks the account, as a sign-in attempt would, and does not revoke
    the token."""
    from datetime import datetime, timedelta, timezone
    created = _create_token(client, admin_headers, scopes=["fleet"])
    token = created["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    long_ago = datetime.now(timezone.utc) - timedelta(days=400)
    admin_user.last_sign_in_at = long_ago
    admin_user.created_at = long_ago
    admin_user.password_set_at = long_ago
    admin_user.locked_at = None
    db.commit()
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 401

    db.expire_all()
    owner = db.get(type(admin_user), admin_user.id)
    assert owner.locked_at is not None
    assert owner.lock_reason == "inactivity"
    assert db.get(ApiToken, created["id"]).revoked_at is None


def test_evidence_purge_refuses_tokens(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False)["token"]

    for path in ("/api/documents/999/purge", "/api/photos/999/purge", "/api/flights/999/purge"):
        resp = client.delete(path, headers=_bearer(token))
        assert resp.status_code == 403, path
        assert "signed-in session" in resp.json()["detail"]
        # The same admin, signed in, gets past the check to the missing record.
        assert client.delete(path, headers=admin_headers).status_code == 404, path


def test_legal_hold_release_refuses_tokens(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False)["token"]
    body = {"legal_hold": False, "reason": "Case closed"}

    for path in ("/api/documents/999/hold", "/api/photos/999/hold"):
        resp = client.put(path, headers=_bearer(token), json=body)
        assert resp.status_code == 403, path
        assert client.put(path, headers=admin_headers, json=body).status_code == 404, path


def test_reports_scope_does_not_reach_imports(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False, scopes=["reports"])["token"]

    for path in ("/api/export/flights/import", "/api/export/excel/import", "/api/export/flights/import/log"):
        assert client.post(path, headers=_bearer(token)).status_code == 403, path
    # The reports scope still reads exports.
    assert client.get("/api/export/flights/csv", headers=_bearer(token)).status_code == 200


def test_flights_scope_reaches_imports(client, admin_headers):
    token = _create_token(client, admin_headers, read_only=False, scopes=["flights"])["token"]

    # Past the scope check: refused for the missing file, not for scope.
    resp = client.post("/api/export/flights/import", headers=_bearer(token))
    assert resp.status_code != 403, resp.text


def _second_admin_token(db, user):
    """``user`` made an admin, with a token of their own."""
    from app.services import api_tokens as api_tokens_service
    user.role = "admin"
    raw = api_tokens_service.generate_token()
    token = ApiToken(name="Second admin token", token_hash=api_tokens_service.hash_token(raw),
                     token_prefix=raw[:12], user_id=user.id)
    db.add(token)
    db.commit()
    return raw, token.id


@pytest.mark.parametrize("change,reason", [
    ({"role": "supervisor"}, "owner is no longer an admin"),
    ({"is_active": False}, "owner deactivated"),
])
def test_demoting_or_deactivating_the_owner_revokes_their_tokens(
        client, db, admin_headers, admin_user, supervisor_user, change, reason):
    from app.models.audit_log import AuditLog
    raw, token_id = _second_admin_token(db, supervisor_user)
    assert client.get("/api/vehicles", headers=_bearer(raw)).status_code == 200

    resp = client.patch(f"/api/auth/users/{supervisor_user.id}", headers=admin_headers, json=change)
    assert resp.status_code == 200, resp.text

    db.expire_all()
    assert db.get(ApiToken, token_id).revoked_at is not None
    entry = db.query(AuditLog).filter(AuditLog.entity_type == "api_token", AuditLog.entity_id == token_id).one()
    assert entry.details == f"revoked: {reason}"
    assert entry.user_id == admin_user.id

    # Revoked, not suspended: undoing the change does not bring the token back.
    undo = {"role": "admin"} if "role" in change else {"is_active": True}
    assert client.patch(f"/api/auth/users/{supervisor_user.id}", headers=admin_headers, json=undo).status_code == 200
    assert client.get("/api/vehicles", headers=_bearer(raw)).status_code == 401


def test_other_user_changes_leave_tokens_alone(client, db, admin_headers, supervisor_user):
    raw, token_id = _second_admin_token(db, supervisor_user)

    resp = client.patch(f"/api/auth/users/{supervisor_user.id}", headers=admin_headers,
                        json={"display_name": "Renamed Admin"})

    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(ApiToken, token_id).revoked_at is None
    assert client.get("/api/vehicles", headers=_bearer(raw)).status_code == 200
