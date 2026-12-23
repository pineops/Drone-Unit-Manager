"""API token generation and request authentication.

Tokens look like "dum_<43 url-safe chars>" so they are distinguishable from
other credentials at a glance. Only the SHA-256 hash is stored.

Each token carries its own permissions, using the role grid's keys and values
(``permissions``), and a level for each sensitive area (``sensitive``). On a
token request:
- the path is matched to one rule (the most specific prefix wins). A data rule names
  the keys that reach it: a read needs any of them, a write needs one of its
  write keys. A sensitive rule needs the area at view (reads) or manage. A path
  with no rule, the token API itself and the owner's own sign-in routes are
  refused to every token.
- the token's values then cap the owner's role values for the rest of the
  request (``permissions.level``), so a route's own permission checks see the
  lower of the two.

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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.api_token import ApiToken
from app.models.user import User
from app.services import permissions as perms
from app.services import sign_in_policy
from app.services.audit_capture import set_actor

TOKEN_PREFIX = "dum_"

READ_METHODS = {"GET", "HEAD", "OPTIONS"}

# Keys that only read, from the role grid. Every other key is a write key.
READ_KEYS = frozenset(
    {key for key, d in perms.REGISTRY.items() if d.action == perms.VIEW} | {"pilots.contacts", "reports.export"}
)

# Sensitive areas: off unless a token names them, each at view (reads only) or manage.
SENSITIVE_LEVELS = ("none", "view", "manage")
SENSITIVE_AREAS = {
    "users": "Users and role permissions: list, create, change and remove accounts. "
             "No key can make, change or remove an admin, or reset a password.",
    "sign_in": "Sign-in security: sessions, trusted addresses and blocked addresses.",
    "settings": "Settings, integrations, Skydio sync control, notifications, flight purposes and a "
                "flight's Skydio refresh. No key can change the backup public key or the mail server.",
    "backup": "Backups: download an encrypted copy of the whole database, and see backup status. "
              "No key can restore one.",
}


@dataclass(frozen=True)
class Rule:
    """What reaches one path prefix. ``keys`` for a data rule (any of them reads,
    any write key among them writes), ``sensitive`` for a sensitive area, neither
    for a path no token reaches. ``write_sensitive`` makes a data rule's writes
    need that sensitive area at manage instead: admin-only setup inside a data
    area, which no role permission covers."""
    keys: frozenset = frozenset()
    sensitive: str | None = None
    write_sensitive: str | None = None


NEVER = Rule()


def _feature(*features: str) -> Rule:
    """A rule for every key of the features, and the view keys they depend on."""
    keys = {k for k, d in perms.REGISTRY.items() if d.feature in features}
    keys |= {perms.REGISTRY[k].requires for k in keys if perms.REGISTRY[k].requires}
    return Rule(keys=frozenset(keys))


def _keys(*keys: str) -> Rule:
    return Rule(keys=frozenset(keys))


FLIGHTS = _feature("Flights")
FLEET = _feature("Fleet equipment")
REPORTS = _feature("Reports and exports")
FILES = _feature("Documents and photos")
PILOTS = _feature("Pilots")
CERTIFICATIONS = _feature("Certifications")
SETTINGS = Rule(sensitive="settings")
# Imports write flights, so they need the create key itself.
IMPORTS = _keys("flights.create")
# Planning helpers: read-only lookups used around flights and plans.
PLANNING = _keys("flights.view", "flight_plans.view")

RULES: dict[str, Rule] = {
    "/api/flights": FLIGHTS,
    # Admin-only: flight purposes are setup, and a refresh calls Skydio.
    "/api/flights/purposes": Rule(keys=FLIGHTS.keys, write_sensitive="settings"),
    "/api/flights/{id}/refresh": Rule(keys=FLIGHTS.keys, write_sensitive="settings"),
    "/api/telemetry": FLIGHTS,
    "/api/import": IMPORTS,
    "/api/export/flights/import": IMPORTS,
    "/api/export/excel/import": IMPORTS,
    "/api/flight-plans": _feature("Flight plans"),
    "/api/incidents": _feature("Incidents"),
    "/api/mission-logs": _feature("Mission and training logs"),
    "/api/training-logs": _feature("Mission and training logs"),
    "/api/maintenance": _feature("Maintenance records", "Maintenance schedules"),
    "/api/fleet": FLEET,
    "/api/vehicles": FLEET,
    "/api/batteries": FLEET,
    "/api/controllers": FLEET,
    "/api/docks": FLEET,
    "/api/sensors": FLEET,
    "/api/attachments": FLEET,
    "/api/other-equipment": FLEET,
    "/api/components": FLEET,
    "/api/equipment-checkouts": _feature("Equipment checkouts"),
    "/api/vehicle-registrations": _feature("Vehicle registrations"),
    "/api/vehicles/{id}/registrations": _feature("Vehicle registrations"),
    "/api/pilots": PILOTS,
    "/api/pilot-equipment-quals": PILOTS,
    "/api/certification-types": CERTIFICATIONS,
    "/api/pilot-certifications": CERTIFICATIONS,
    "/api/certifications": CERTIFICATIONS,
    "/api/requirements": _feature("Flight requirements"),
    "/api/checklists": _feature("Checklists"),
    "/api/calendar": _feature("Calendar"),
    "/api/documents": FILES,
    "/api/photos": FILES,
    "/api/media": FILES,
    "/api/folders": _feature("Folders"),
    "/api/alerts": _feature("Alerts"),
    "/api/operating-authorities": _feature("Operating authority"),
    "/api/reports": REPORTS,
    "/api/export": REPORTS,
    "/api/dashboard": REPORTS,
    "/api/search": REPORTS,
    "/api/audit": _feature("Audit log"),
    "/api/export/audit": _feature("Audit log"),
    "/api/weather": PLANNING,
    "/api/adsb": PLANNING,
    "/api/geocode": PLANNING,
    "/api/sync/status": _keys("fleet.view", "flights.view"),
    "/api/sync/jobs": _keys("fleet.view", "flights.view"),
    # Sensitive areas.
    "/api/auth/users": Rule(sensitive="users"),
    "/api/permissions": Rule(sensitive="users"),
    "/api/auth/sessions": Rule(sensitive="sign_in"),
    "/api/auth/trusted-addresses": Rule(sensitive="sign_in"),
    "/api/auth/ip-blocks": Rule(sensitive="sign_in"),
    "/api/settings": SETTINGS,
    "/api/notifications": SETTINGS,
    "/api/sync": SETTINGS,
    "/api/weather/thresholds": SETTINGS,
    "/api/backup": Rule(sensitive="backup"),
    # Never: the token API itself, and the owner's own sign-in and account.
    "/api/api-tokens": NEVER,
    "/api/auth": NEVER,
}

# Most path segments first, so the most specific rule wins; among equals a
# literal segment beats a {placeholder}, which matches any one segment.
_ORDERED_RULES = sorted(RULES.items(), key=lambda item: (item[0].count("/"), "{" not in item[0]), reverse=True)

# last_used_at write throttle so hot polling doesn't write on every request.
_LAST_USED_MIN_INTERVAL = timedelta(seconds=60)


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _load(raw: str | None) -> dict:
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def token_permissions(token: ApiToken) -> dict[str, str]:
    """The token's stored values, keeping only known keys and valid values."""
    stored = _load(token.permissions)
    return {key: value for key, value in stored.items()
            if key in perms.REGISTRY and value in perms.OPTIONS[perms.REGISTRY[key].kind]}


def token_sensitive(token: ApiToken) -> dict[str, str]:
    """The token's level for each sensitive area it names, above none."""
    stored = _load(token.sensitive)
    return {area: value for area, value in stored.items()
            if area in SENSITIVE_AREAS and value in SENSITIVE_LEVELS[1:]}


def rule_matches(prefix: str, path: str) -> bool:
    """True when ``path`` is ``prefix`` or under it, a {placeholder} in the
    prefix standing for any one path segment."""
    want, got = prefix.split("/"), path.split("/")
    if len(got) < len(want):
        return False
    return all(w == g or (w.startswith("{") and g != "") for w, g in zip(want, got))


def rule_for(path: str) -> Rule:
    """The rule for a request path: the most specific matching prefix, else never."""
    for prefix, rule in _ORDERED_RULES:
        if rule_matches(prefix, path):
            return rule
    return NEVER


def _held(values: dict[str, str], key: str) -> bool:
    return values.get(key, perms.NONE) in (perms.YES, perms.OWN, perms.ALL)


def path_allowed(path: str, method: str, values: dict[str, str], sensitive: dict[str, str]) -> bool:
    """True when a token with these values and sensitive levels may send this request."""
    rule = rule_for(path)
    write = method.upper() not in READ_METHODS
    if rule.sensitive:
        held = sensitive.get(rule.sensitive)
        return held == "manage" or (held == "view" and not write)
    if write and rule.write_sensitive:
        return sensitive.get(rule.write_sensitive) == "manage"
    keys = rule.keys - READ_KEYS if write else rule.keys
    return any(_held(values, key) for key in keys)


def authenticate_api_token(db: Session, raw: str, method: str, path: str) -> User:
    """Resolve an API token to its owning user, enforcing its permissions.

    Raises 401 for an unknown, revoked or expired token or an owner who may no
    longer use it, and 403 for a request the token's permissions do not reach.
    """
    token = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(raw)).first()
    if not token or token.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    # Aware, like the token's own timestamps (UTCDateTime).
    now = datetime.now(timezone.utc)
    if token.expires_at is not None and now >= token.expires_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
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
    values = token_permissions(token)
    if not path_allowed(path, method, values, token_sensitive(token)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This API key does not have permission for this request")
    # The token's values cap the owner's for the rest of the request.
    user._token_caps = values
    set_actor(db, user)
    if token.last_used_at is None or now - token.last_used_at > _LAST_USED_MIN_INTERVAL:
        token.last_used_at = now
        db.commit()
    return user


def restorable_row(row: dict) -> dict:
    """A backup's api_tokens row as this release stores it.

    A row from before 4.1.0 holds a read-only switch and a list of areas; it is
    converted as migration 0028 converts a live key, so a restored key reaches
    what it reached when it was backed up, and its two old columns are dropped.
    """
    row = dict(row)
    if "permissions" not in row:
        row["permissions"] = json.dumps(_legacy_permissions(row.get("read_only", True), row.get("scopes")))
        row["sensitive"] = "{}"
    row.pop("read_only", None)
    row.pop("scopes", None)
    return row


def _legacy_permissions(read_only, scopes) -> dict:
    """Migration 0028's conversion of a 4.0.0 key (it keeps its own frozen copy)."""
    if not scopes:
        areas = [area for area in _LEGACY_AREAS if area != "audit"]
    else:
        try:
            areas = json.loads(scopes)
        except ValueError:
            areas = []
        if not isinstance(areas, list):
            areas = []
    values = {}
    for area in areas:
        for feature in _LEGACY_AREAS.get(area, ()):
            for key, definition in perms.REGISTRY.items():
                if definition.feature == feature and (not read_only or key in READ_KEYS):
                    values[key] = perms.OPTIONS[definition.kind][-1]
    return values


# The 4.0.0 areas, as the features of the role grid they covered.
_LEGACY_AREAS = {
    "fleet": ("Fleet equipment", "Equipment checkouts", "Vehicle registrations"),
    "flights": ("Flights", "Flight plans", "Mission and training logs"),
    "pilots": ("Pilots", "Certifications", "Flight requirements"),
    "maintenance": ("Maintenance records", "Maintenance schedules"),
    "operations": ("Calendar", "Checklists", "Incidents", "Alerts"),
    "documents": ("Documents and photos", "Folders"),
    "reports": ("Reports and exports",),
    "audit": ("Audit log",),
}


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
