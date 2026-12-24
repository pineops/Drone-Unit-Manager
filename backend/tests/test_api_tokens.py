"""Long-lived API tokens: creation, permissions, and request authentication.

Tokens are admin-created, shown once, stored hashed, and act as their owning
user. Each token holds its own role-grid permissions, which cap the owner's on
every request, and a level for each sensitive area. A request reaches a path
only through the rule for that path (see app.services.api_tokens); the token
API itself and the owner's own sign-in routes are closed to every token.
"""

import json
from datetime import datetime, timezone

import pytest

from app.main import app
from app.models.api_token import ApiToken
from app.services import api_tokens as api_tokens_service
from app.services import permissions as perms

FLEET_READ = {"fleet.view": "yes"}
FLEET_WRITE = {"fleet.view": "yes", "fleet.manage": "yes"}
# Every data key at its highest value: a key with no sensitive area.
ALL_DATA = {key: perms.OPTIONS[d.kind][-1] for key, d in perms.REGISTRY.items()}


def _create_token(client, admin_headers, permissions=None, sensitive=None, **overrides):
    payload = {"name": "Home Assistant", "permissions": FLEET_READ if permissions is None else permissions,
               "sensitive": sensitive or {}, **overrides}
    resp = client.post("/api/api-tokens", headers=admin_headers, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_create_returns_token_once_and_lists_prefix_only(client, db, admin_headers):
    created = _create_token(client, admin_headers)
    assert created["token"].startswith("dum_")
    assert created["permissions"] == FLEET_READ
    assert created["sensitive"] == {}

    listing = client.get("/api/api-tokens", headers=admin_headers).json()
    assert len(listing) == 1
    assert "token" not in listing[0]
    assert listing[0]["permissions"] == FLEET_READ
    assert created["token"].startswith(listing[0]["token_prefix"])
    # Only the hash is stored
    row = db.query(ApiToken).one()
    assert created["token"] not in (row.token_hash, row.token_prefix)


def test_values_at_their_lowest_are_not_stored(client, admin_headers):
    created = _create_token(client, admin_headers, {"fleet.view": "yes", "fleet.manage": "no"},
                            {"backup": "none"})
    assert created["permissions"] == {"fleet.view": "yes"}
    assert created["sensitive"] == {}


def test_a_view_key_reads_its_area(client, admin_headers):
    token = _create_token(client, admin_headers)["token"]

    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200
    assert client.get("/api/fleet/options", headers=_bearer(token)).status_code == 200


def test_a_key_is_refused_outside_its_areas(client, admin_headers):
    token = _create_token(client, admin_headers)["token"]

    assert client.get("/api/flights", headers=_bearer(token)).status_code == 403
    assert client.get("/api/requirements", headers=_bearer(token)).status_code == 403


def test_requirements_need_their_own_keys(client, admin_headers):
    token = _create_token(client, admin_headers, {"requirements.view": "yes"})["token"]

    assert client.get("/api/requirements", headers=_bearer(token)).status_code == 200
    assert client.get("/api/requirements/status", headers=_bearer(token)).status_code == 200


def test_view_keys_cannot_write(client, admin_headers):
    token = _create_token(client, admin_headers)["token"]

    resp = client.post("/api/batteries", headers=_bearer(token), json={"serial_number": "TOK-B1"})
    assert resp.status_code == 403


def test_a_write_key_writes_in_its_area(client, admin_headers):
    token = _create_token(client, admin_headers, FLEET_WRITE)["token"]

    resp = client.post("/api/batteries", headers=_bearer(token), json={"serial_number": "TOK-B2"})
    assert resp.status_code == 200, resp.text


def test_the_key_caps_the_owner_on_the_route_itself(client, admin_headers):
    """A write key gets the request past the path rule, but the route's own
    check sees the token's value for its key, not the admin owner's."""
    token = _create_token(client, admin_headers, {"fleet.view": "yes", "fleet.location": "yes"})["token"]

    resp = client.post("/api/batteries", headers=_bearer(token), json={"serial_number": "TOK-B3"})
    assert resp.status_code == 403


def test_a_session_request_after_a_key_request_has_the_full_role(client, admin_headers):
    """The tests share one database session, so the owner's user object is the
    same on both requests: the key's caps must not carry over to the session."""
    token = _create_token(client, admin_headers)["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    resp = client.post("/api/batteries", headers=admin_headers, json={"serial_number": "TOK-B4"})
    assert resp.status_code == 200, resp.text


def test_operating_authorities_are_reachable(client, admin_headers):
    token = _create_token(client, admin_headers, {"authority.view": "yes"})["token"]

    assert client.get("/api/operating-authorities", headers=_bearer(token)).status_code == 200
    assert client.post("/api/operating-authorities", headers=_bearer(token), json={}).status_code == 403


@pytest.mark.parametrize("path", ["/api/auth/users", "/api/permissions", "/api/auth/sessions",
                                  "/api/auth/trusted-addresses", "/api/auth/ip-blocks", "/api/settings",
                                  "/api/notifications/preferences", "/api/backup/status",
                                  "/api/weather/thresholds"])
def test_sensitive_areas_are_off_for_a_key_holding_every_data_permission(client, admin_headers, path):
    token = _create_token(client, admin_headers, ALL_DATA)["token"]

    assert client.get(path, headers=_bearer(token)).status_code == 403, path


def test_sync_status_is_a_data_read(client, admin_headers):
    token = _create_token(client, admin_headers, {"flights.view": "yes"})["token"]

    assert client.get("/api/sync/status", headers=_bearer(token)).status_code == 200
    assert client.post("/api/sync/now", headers=_bearer(token)).status_code == 403


def test_a_sensitive_area_at_view_reads_but_does_not_write(client, admin_headers):
    token = _create_token(client, admin_headers, {}, {"users": "view"})["token"]

    assert client.get("/api/auth/users", headers=_bearer(token)).status_code == 200
    assert client.post("/api/auth/users", headers=_bearer(token), json={}).status_code == 403
    # The area is users only.
    assert client.get("/api/settings", headers=_bearer(token)).status_code == 403


def test_no_key_creates_changes_or_removes_an_admin(client, db, admin_headers, supervisor_user, admin_user):
    token = _create_token(client, admin_headers, {}, {"users": "manage"})["token"]
    new_admin = {"username": "keyadmin", "password": "LongEnoughPassw0rd!", "display_name": "Key Admin",
                 "role": "admin", "email": "keyadmin@example.test"}

    assert client.post("/api/auth/users", headers=_bearer(token), json=new_admin).status_code == 403
    assert client.patch(f"/api/auth/users/{supervisor_user.id}", headers=_bearer(token),
                        json={"role": "admin"}).status_code == 403
    second = _second_admin_token(db, supervisor_user)  # makes the supervisor an admin
    assert second
    for method, path, body in (("patch", f"/api/auth/users/{supervisor_user.id}", {"display_name": "X"}),
                               ("delete", f"/api/auth/users/{supervisor_user.id}", None),
                               ("post", f"/api/auth/users/{supervisor_user.id}/end-sessions", None),
                               ("post", f"/api/auth/users/{supervisor_user.id}/confirm-link", None)):
        resp = client.request(method.upper(), path, headers=_bearer(token), json=body)
        assert resp.status_code == 403, path
        assert "admin account" in resp.json()["detail"]


def test_no_key_resets_a_password(client, admin_headers, pilot_user):
    token = _create_token(client, admin_headers, {}, {"users": "manage"})["token"]

    resp = client.post(f"/api/auth/users/{pilot_user.id}/reset-password", headers=_bearer(token),
                       json={"new_password": "LongEnoughPassw0rd!"})
    assert resp.status_code == 403
    assert "cannot reset a password" in resp.json()["detail"]


def test_a_users_key_still_manages_other_accounts(client, admin_headers, pilot_user):
    token = _create_token(client, admin_headers, {}, {"users": "manage"})["token"]

    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=_bearer(token), json={"display_name": "Renamed"})
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("key", ["backup_public_key", "smtp_host", "smtp_password"])
def test_no_key_changes_the_backup_key_or_mail_server(client, admin_headers, key):
    token = _create_token(client, admin_headers, {}, {"settings": "manage"})["token"]

    resp = client.put("/api/settings", headers=_bearer(token), json={"key": key, "value": "x"})
    assert resp.status_code == 403
    resp = client.put("/api/settings/bulk", headers=_bearer(token),
                      json=[{"key": "org_name", "value": "Unit"}, {"key": key, "value": "x"}])
    assert resp.status_code == 403
    # Other settings still change.
    assert client.put("/api/settings", headers=_bearer(token),
                      json={"key": "org_name", "value": "Unit"}).status_code == 200


def test_a_sensitive_area_at_manage_writes(client, admin_headers):
    token = _create_token(client, admin_headers, {}, {"users": "manage"})["token"]

    # Past the key's check: refused for the empty body, not for permission.
    assert client.post("/api/auth/users", headers=_bearer(token), json={}).status_code == 422


@pytest.mark.parametrize("method,path", [("get", "/api/api-tokens"), ("post", "/api/api-tokens"),
                                         ("get", "/api/api-tokens/options"), ("delete", "/api/api-tokens/1"),
                                         ("get", "/api/auth/me"), ("post", "/api/auth/change-password"),
                                         ("post", "/api/auth/email-change")])
def test_no_key_manages_keys_or_its_owners_account(client, admin_headers, method, path):
    every_area = {area: "manage" for area in api_tokens_service.SENSITIVE_AREAS}
    token = _create_token(client, admin_headers, ALL_DATA, every_area)["token"]

    resp = client.request(method.upper(), path, headers=_bearer(token), json={"name": "x"})
    assert resp.status_code == 403, path


def test_the_audit_log_needs_its_own_key(client, admin_headers):
    reports = _create_token(client, admin_headers, {"reports.generate": "yes", "reports.export": "yes"})["token"]
    audit = _create_token(client, admin_headers, {"audit.view": "yes"})["token"]

    for url in ("/api/audit", "/api/export/audit/csv"):
        assert client.get(url, headers=_bearer(reports)).status_code == 403, url
    assert client.get("/api/audit", headers=_bearer(audit)).status_code == 200


def test_imports_need_flight_create(client, admin_headers):
    viewer = _create_token(client, admin_headers, {"flights.view": "yes"})["token"]
    creator = _create_token(client, admin_headers, {"flights.view": "yes", "flights.create": "yes"})["token"]

    for path in ("/api/import/preview", "/api/export/flights/import", "/api/export/excel/import"):
        assert client.post(path, headers=_bearer(viewer)).status_code == 403, path
        # Past the key's check: refused for the missing file, not for permission.
        assert client.post(path, headers=_bearer(creator)).status_code != 403, path


def test_reports_keys_read_exports_but_not_imports(client, admin_headers):
    token = _create_token(client, admin_headers, {"reports.generate": "yes", "reports.export": "yes",
                                                  "flights.view": "yes"})["token"]

    for path in ("/api/export/flights/import", "/api/export/excel/import", "/api/export/flights/import/log"):
        assert client.post(path, headers=_bearer(token)).status_code == 403, path
    assert client.get("/api/export/flights/csv", headers=_bearer(token)).status_code == 200


def test_an_export_also_needs_the_records_view_key(client, admin_headers):
    """The flights CSV checks flights.view as well, so the key's value for it counts."""
    token = _create_token(client, admin_headers, {"reports.export": "yes"})["token"]

    assert client.get("/api/export/flights/csv", headers=_bearer(token)).status_code == 403


def test_revoked_token_is_rejected(client, admin_headers):
    created = _create_token(client, admin_headers)
    assert client.get("/api/vehicles", headers=_bearer(created["token"])).status_code == 200

    assert client.delete(f"/api/api-tokens/{created['id']}", headers=admin_headers).status_code == 200
    assert client.get("/api/vehicles", headers=_bearer(created["token"])).status_code == 401


@pytest.mark.parametrize("permissions,sensitive,detail", [
    ({"everything": "yes"}, {}, "unknown permission"),
    ({"fleet.view": "all"}, {}, "invalid value"),
    ({"fleet.manage": "yes"}, {}, "needs fleet.view"),
    ({"checkouts.use": "yes"}, {}, "needs fleet.view"),
    ({}, {"database": "view"}, "unknown sensitive area"),
    ({}, {"backup": "all"}, "invalid level"),
    ({}, {}, "at least one permission"),
    ({"fleet.view": "no"}, {"backup": "none"}, "at least one permission"),
])
def test_invalid_permissions_are_refused(client, admin_headers, permissions, sensitive, detail):
    resp = client.post("/api/api-tokens", headers=admin_headers,
                       json={"name": "bad", "permissions": permissions, "sensitive": sensitive})
    assert resp.status_code == 400
    assert detail in resp.json()["detail"]


def test_options_list_every_key_and_area(client, admin_headers):
    options = client.get("/api/api-tokens/options", headers=admin_headers).json()
    keys = {k["key"] for f in options["features"] for k in f["keys"]}
    assert keys == set(perms.REGISTRY)
    assert {a["area"] for a in options["sensitive"]} == set(api_tokens_service.SENSITIVE_AREAS)
    # An admin may give a key anything.
    assert all(k["max"] == k["options"][-1] for f in options["features"] for k in f["keys"])


def test_token_management_is_admin_only(client, pilot_headers):
    assert client.get("/api/api-tokens", headers=pilot_headers).status_code == 403
    assert client.post("/api/api-tokens", headers=pilot_headers, json={"name": "x"}).status_code == 403


def test_garbage_dum_token_is_401(client):
    assert client.get("/api/vehicles", headers=_bearer("dum_notarealtoken")).status_code == 401


def _matching_prefixes(path):
    return [p for p in api_tokens_service.RULES if api_tokens_service.rule_matches(p, path)]


def test_every_route_has_a_rule_and_every_rule_a_route():
    """A new route outside every rule would be refused to keys silently; a rule
    naming no route is stale. /api/health takes no credentials at all."""
    paths = [p for p in app.openapi()["paths"] if p.startswith("/api/") and not p.startswith("/api/health")]
    assert [p for p in paths if not _matching_prefixes(p)] == []
    assert [r for r in api_tokens_service.RULES if not any(r in _matching_prefixes(p) for p in paths)] == []


def test_flight_setup_needs_the_settings_area(client, db, admin_headers):
    """Flight purposes and a Skydio refresh are admin-only routes no role
    permission covers: a flights key reads purposes but changes nothing."""
    every_flight_key = {k: v for k, v in ALL_DATA.items() if k.startswith("flights.")}
    flights = _create_token(client, admin_headers, every_flight_key)["token"]
    settings = _create_token(client, admin_headers, {"flights.view": "yes"}, {"settings": "manage"})["token"]

    assert client.get("/api/flights/purposes/list", headers=_bearer(flights)).status_code == 200
    for method, path in (("post", "/api/flights/purposes"), ("delete", "/api/flights/purposes/999"),
                         ("post", "/api/flights/999/refresh")):
        assert client.request(method.upper(), path, headers=_bearer(flights), json={"name": "x"}).status_code == 403
        # With the settings area at manage: past the key's check.
        assert client.request(method.upper(), path, headers=_bearer(settings),
                              json={"name": "x"}).status_code != 403, path


def test_registrations_on_a_vehicle_need_registration_keys(client, admin_headers):
    token = _create_token(client, admin_headers, {"registrations.view": "yes"})["token"]

    assert client.get("/api/vehicles/999/registrations", headers=_bearer(token)).status_code == 200
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 403


@pytest.mark.parametrize("prefix,path,expected", [
    ("/api/flights", "/api/flights", True),
    ("/api/flights", "/api/flights/", True),
    ("/api/flights", "/api/flightsX", False),
    ("/api/flights/{id}/refresh", "/api/flights/7/refresh", True),
    ("/api/flights/{id}/refresh", "/api/flights//refresh", False),
    ("/api/flights/{id}/refresh", "/api/flights/7", False),
])
def test_rule_matching(prefix, path, expected):
    assert api_tokens_service.rule_matches(prefix, path) is expected


def test_a_stored_value_above_the_options_is_ignored(client, db, admin_headers):
    created = _create_token(client, admin_headers)
    row = db.get(ApiToken, created["id"])
    row.permissions = json.dumps({"fleet.view": "yes", "fleet.manage": "everything", "nope": "yes"})
    row.sensitive = json.dumps({"backup": "everything"})
    db.commit()

    assert api_tokens_service.token_permissions(row) == {"fleet.view": "yes"}
    assert api_tokens_service.token_sensitive(row) == {}
    assert client.get("/api/backup/status", headers=_bearer(created["token"])).status_code == 403


@pytest.mark.parametrize("read_only,scopes,expected", [
    (True, '["fleet"]', {"fleet.view": "yes", "registrations.view": "yes"}),
    (True, None, None),  # all areas but the audit log, view keys only
    (False, '["audit"]', {"audit.view": "yes"}),
    (False, "not json", {}),
])
def test_a_backup_key_from_before_4_1_keeps_what_it_reached(read_only, scopes, expected):
    row = api_tokens_service.restorable_row(
        {"id": 1, "name": "Old", "token_hash": "h", "token_prefix": "dum_x", "user_id": 1,
         "read_only": read_only, "scopes": scopes})
    assert "read_only" not in row and "scopes" not in row
    assert row["sensitive"] == "{}"
    values = json.loads(row["permissions"])
    if expected is None:
        assert values and all(key in api_tokens_service.READ_KEYS for key in values)
        assert "audit.view" not in values and "authority.view" not in values
    else:
        assert values == expected


def test_a_backup_key_from_4_1_is_kept():
    row = {"id": 1, "permissions": '{"fleet.view": "yes"}', "sensitive": '{"backup": "view"}'}
    assert api_tokens_service.restorable_row(row) == row


# The owner is checked on every request, and evidence actions need a
# signed-in session.

def test_token_stops_when_owner_deactivated(client, db, admin_headers, admin_user):
    token = _create_token(client, admin_headers)["token"]
    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 200

    admin_user.is_active = False
    db.commit()

    assert client.get("/api/vehicles", headers=_bearer(token)).status_code == 401


def test_token_stops_when_owner_no_longer_admin(client, db, admin_headers, admin_user):
    """The request-time owner check, a backstop for a role changed outside the
    Users screen: the Users screen also revokes the token (see below)."""
    token = _create_token(client, admin_headers)["token"]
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
    created = _create_token(client, admin_headers)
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
    created = _create_token(client, admin_headers)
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
    token = _create_token(client, admin_headers, ALL_DATA)["token"]

    for path in ("/api/documents/999/purge", "/api/photos/999/purge", "/api/flights/999/purge"):
        resp = client.delete(path, headers=_bearer(token))
        assert resp.status_code == 403, path
        assert "signed-in session" in resp.json()["detail"]
        # The same admin, signed in, gets past the check to the missing record.
        assert client.delete(path, headers=admin_headers).status_code == 404, path


def test_legal_hold_release_refuses_tokens(client, admin_headers):
    token = _create_token(client, admin_headers, ALL_DATA)["token"]
    body = {"legal_hold": False, "reason": "Case closed"}

    for path in ("/api/documents/999/hold", "/api/photos/999/hold"):
        resp = client.put(path, headers=_bearer(token), json=body)
        assert resp.status_code == 403, path
        assert client.put(path, headers=admin_headers, json=body).status_code == 404, path


def _second_admin_token(db, user):
    """``user`` made an admin, with a token of their own."""
    user.role = "admin"
    raw = api_tokens_service.generate_token()
    token = ApiToken(name="Second admin token", token_hash=api_tokens_service.hash_token(raw),
                     token_prefix=raw[:12], user_id=user.id, permissions=json.dumps(FLEET_READ))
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
