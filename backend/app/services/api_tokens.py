"""API token generation and request authentication.

Tokens look like "dum_<43 url-safe chars>" so they are distinguishable from
other credentials at a glance. Only the SHA-256 hash is stored. Every request
authenticated by a token is checked against the token's read_only flag and
area scopes; any path outside the scope map (auth, settings, users, backup,
sync, the token API itself) is denied to all tokens. The audit log is reachable
only by a token that names the "audit" scope, and the import routes under
/api/export only by a token that names the "flights" scope (or all areas).

A token acts for its owner only while the owner is an active admin. Deactivating
or demoting the owner revokes every token they made (``revoke_owner_tokens``),
and the owner is still checked on every request as a backstop. An owner locked
for not being used (the inactivity lock) stops their tokens on each request
without revoking them. The token request checks the dates itself, so an owner
past the inactivity period is locked and refused even when nobody has tried to
sign in to the account.
"""

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.api_token import ApiToken
from app.models.user import User
from app.services import sign_in_policy
from app.services.audit_capture import set_actor

TOKEN_PREFIX = "dum_"

# The audit log and its export. Only a token that names the "audit" scope
# reaches them: all-areas tokens and the reports scope do not.
AUDIT_PREFIXES = ["/api/audit", "/api/export/audit"]

# Imports that live under /api/export. They write flights, so the reports scope
# (exports are reads) does not reach them; the flights scope does.
IMPORT_PREFIXES = ["/api/export/flights/import", "/api/export/excel/import"]
IMPORT_SCOPE = "flights"

# API areas selectable when creating a token, mapped to route prefixes.
# A request path must fall under one of the token's areas to be allowed.
SCOPE_PREFIXES = {
    "fleet": [
        "/api/fleet", "/api/vehicles", "/api/batteries", "/api/controllers", "/api/docks",
        "/api/sensors", "/api/attachments", "/api/other-equipment",
        "/api/components", "/api/vehicle-registrations", "/api/equipment-checkouts",
    ],
    "flights": [
        "/api/flights", "/api/telemetry", "/api/flight-plans",
        "/api/mission-logs", "/api/training-logs",
    ],
    "pilots": [
        "/api/pilots", "/api/certification-types", "/api/pilot-certifications",
        "/api/pilot-equipment-quals", "/api/certifications",
        "/api/requirements",
    ],
    "maintenance": ["/api/maintenance"],
    "operations": [
        "/api/calendar", "/api/checklists", "/api/incidents", "/api/alerts",
        "/api/weather", "/api/adsb", "/api/search",
    ],
    "documents": ["/api/documents", "/api/folders", "/api/photos", "/api/media"],
    "reports": ["/api/reports", "/api/export", "/api/dashboard", "/api/compliance"],
    "audit": AUDIT_PREFIXES,
}

READ_METHODS = {"GET", "HEAD", "OPTIONS"}

# last_used_at write throttle so hot polling doesn't write on every request.
_LAST_USED_MIN_INTERVAL = timedelta(seconds=60)


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def token_scopes(token: ApiToken) -> list[str] | None:
    """Parse the stored scopes JSON. None means all areas."""
    if not token.scopes:
        return None
    try:
        return json.loads(token.scopes)
    except ValueError:
        return []


def _under(path: str, prefixes: list[str]) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def _path_allowed(path: str, scopes: list[str] | None) -> bool:
    if _under(path, AUDIT_PREFIXES):
        return scopes is not None and "audit" in scopes
    if _under(path, IMPORT_PREFIXES):
        return scopes is None or IMPORT_SCOPE in scopes
    areas = SCOPE_PREFIXES.keys() if scopes is None else scopes
    return any(_under(path, SCOPE_PREFIXES.get(area, [])) for area in areas)


def authenticate_api_token(db: Session, raw: str, method: str, path: str) -> User:
    """Resolve an API token to its owning user, enforcing scopes.

    Raises 401 for unknown/revoked tokens and 403 for out-of-scope or
    write-with-read-only requests.
    """
    token = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(raw)).first()
    if not token or token.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    # Aware, like the token's own timestamps (UTCDateTime).
    now = datetime.now(timezone.utc)
    if token.expires_at is not None and now >= token.expires_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    if token.read_only and method.upper() not in READ_METHODS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token is read-only")
    if not _path_allowed(path, token_scopes(token)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token scope does not allow this endpoint")
    # Only admins create tokens. One whose owner was deactivated or is no longer
    # an admin stops here, on this request, without anyone revoking it. So does
    # one whose owner is locked for not being used: that lock is not a
    # revocation, so the token works again once the account is unlocked. The
    # dates are checked here too, so an owner past the inactivity period is
    # locked on this request, as a sign-in attempt would lock them.
    user = db.query(User).filter(User.id == token.user_id, User.is_active.is_(True),
                                 User.role == "admin", User.locked_at.is_(None)).first()
    if not user or sign_in_policy.check_dormant(db, user, now):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token owner is no longer an active admin")
    set_actor(db, user)
    if token.last_used_at is None or now - token.last_used_at > _LAST_USED_MIN_INTERVAL:
        token.last_used_at = now
        db.commit()
    return user


def revoke_owner_tokens(db: Session, owner: User, actor: User, reason: str) -> int:
    """Revoke every live token ``owner`` made, in the caller's transaction, and
    audit each one as the manual revoke does. Returns how many were revoked."""
    from app.services.audit import log_action

    tokens = (db.query(ApiToken)
              .filter(ApiToken.user_id == owner.id, ApiToken.revoked_at.is_(None)).all())
    now = datetime.now(timezone.utc)
    for token in tokens:
        token.revoked_at = now
        log_action(db, actor.id, actor.display_name, "delete", "api_token", token.id, token.name,
                   details=f"revoked: {reason}")
    return len(tokens)
