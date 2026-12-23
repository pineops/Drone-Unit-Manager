"""Admin management of long-lived API tokens for external integrations."""

import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.deps import AdminUser, DBSession
from app.models.api_token import ApiToken
from app.models.user_session import UserSession
from app.responses import responses
from app.services import permissions as perms
from app.services.api_tokens import (
    READ_KEYS, SENSITIVE_AREAS, SENSITIVE_LEVELS, generate_token, hash_token, token_permissions, token_sensitive,
)

router = APIRouter(prefix="/api/api-tokens", tags=["api-tokens"])

TOKEN_NOT_FOUND = "API token not found"


class ApiTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # Role grid key -> value. A key left out is off.
    permissions: dict[str, str] = Field(default_factory=dict)
    # Sensitive area -> "view" or "manage". An area left out is off.
    sensitive: dict[str, str] = Field(default_factory=dict)
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=3650)  # null = never expires


class ApiTokenOut(BaseModel):
    id: int
    name: str
    token_prefix: str
    permissions: dict[str, str]
    sensitive: dict[str, str]
    created_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


def _to_out(t: ApiToken) -> ApiTokenOut:
    return ApiTokenOut(
        id=t.id, name=t.name, token_prefix=t.token_prefix,
        permissions=token_permissions(t), sensitive=token_sensitive(t), created_at=t.created_at,
        last_used_at=t.last_used_at, revoked_at=t.revoked_at, expires_at=t.expires_at,
    )


def _problems(db, admin, data: ApiTokenCreate) -> list[str]:
    """Every reason the requested permissions cannot be given to a key."""
    errors = []
    for key, value in data.permissions.items():
        definition = perms.REGISTRY.get(key)
        if definition is None:
            errors.append(f"{key}: unknown permission")
        elif value not in perms.OPTIONS[definition.kind]:
            errors.append(f"{key}: invalid value '{value}'")
        else:
            options = perms.OPTIONS[definition.kind]
            if options.index(value) > options.index(perms.level(db, admin, key)):
                errors.append(f"{key}: above your own permission")
            elif definition.requires and value != options[0] and not _held(data.permissions, definition.requires):
                errors.append(f"{key}: needs {definition.requires} as well")
    for area, value in data.sensitive.items():
        if area not in SENSITIVE_AREAS:
            errors.append(f"{area}: unknown sensitive area")
        elif value not in SENSITIVE_LEVELS:
            errors.append(f"{area}: invalid level '{value}'")
    if not errors and not any(_held(data.permissions, k) for k in data.permissions) \
            and not any(v != "none" for v in data.sensitive.values()):
        errors.append("Give the key at least one permission")
    return errors


def _held(values: dict[str, str], key: str) -> bool:
    return values.get(key) in (perms.YES, perms.OWN, perms.ALL)


@router.get("", response_model=list[ApiTokenOut], responses=responses(401))
def list_api_tokens(db: DBSession, admin: AdminUser):
    tokens = db.query(ApiToken).order_by(ApiToken.created_at.desc()).all()
    return [_to_out(t) for t in tokens]


@router.get("/options", responses=responses(401))
def list_permission_options(db: DBSession, admin: AdminUser):
    """What a key can be given: the role grid's features and keys, capped at
    the admin's own values, and the sensitive areas with what each opens."""
    features: dict[str, list] = {}
    for key, definition in perms.REGISTRY.items():
        features.setdefault(definition.feature, []).append({
            "key": key, "action": definition.action, "options": list(perms.OPTIONS[definition.kind]),
            "max": perms.level(db, admin, key), "requires": definition.requires, "read": key in READ_KEYS,
        })
    return {
        "features": [{"feature": name, "keys": keys} for name, keys in features.items()],
        "sensitive": [{"area": area, "description": text, "levels": list(SENSITIVE_LEVELS)}
                      for area, text in SENSITIVE_AREAS.items()],
    }


@router.post("", responses=responses(400, 401))
def create_api_token(data: ApiTokenCreate, request: Request, db: DBSession, admin: AdminUser):
    """Create a token. The raw token appears in this response only."""
    from app.routers.auth import SESSION_ENDED, current_session_id
    from app.services.audit import log_action

    errors = _problems(db, admin, data)
    if errors:
        raise HTTPException(400, "; ".join(errors))
    held = {k: v for k, v in data.permissions.items() if _held(data.permissions, k)}
    sensitive = {a: v for a, v in data.sensitive.items() if v != "none"}

    raw = generate_token()
    expires_at = None
    if data.expires_in_days is not None:
        expires_at = datetime.now(timezone.utc) + timedelta(days=data.expires_in_days)
    t = ApiToken(
        name=data.name,
        token_hash=hash_token(raw),
        token_prefix=raw[:12],
        user_id=admin.id,
        permissions=json.dumps(held, sort_keys=True),
        sensitive=json.dumps(sensitive, sort_keys=True),
        expires_at=expires_at,
    )
    db.add(t)
    db.flush()
    # A password reset ends the account's sessions and revokes its keys in one
    # write. The flush above holds the write lock, so a reset that finished
    # after this request signed in is seen here, and its session makes no key.
    session_id = current_session_id(request)
    if session_id is not None and \
            db.query(UserSession.id).filter(UserSession.id == session_id).first() is None:
        db.rollback()
        raise HTTPException(401, SESSION_ENDED)
    log_action(db, admin.id, admin.display_name, "create", "api_token", t.id, t.name,
               details=f"permissions={', '.join(f'{k}={v}' for k, v in sorted(held.items())) or 'none'}; "
                       f"sensitive={', '.join(f'{a}={v}' for a, v in sorted(sensitive.items())) or 'none'}; "
                       f"expires={expires_at.date().isoformat() if expires_at else 'never'}")
    db.commit()
    db.refresh(t)
    return {"token": raw, **_to_out(t).model_dump()}


@router.delete("/{token_id}", responses=responses(401, 404))
def revoke_api_token(token_id: int, db: DBSession, admin: AdminUser):
    """Revoke a token immediately. The row is kept for the audit trail."""
    from app.services.audit import log_action

    t = db.query(ApiToken).filter(ApiToken.id == token_id).first()
    if not t:
        raise HTTPException(404, TOKEN_NOT_FOUND)
    if t.revoked_at is None:
        t.revoked_at = datetime.now(timezone.utc)
        log_action(db, admin.id, admin.display_name, "delete", "api_token", t.id, t.name, details="revoked")
        db.commit()
    return {"ok": True}
