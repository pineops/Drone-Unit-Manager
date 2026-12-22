# Ported from pineops/signal90 src/domain/users/own-sessions.ts and src/lib/user-agent.ts at a4c206d.
"""Server-side sessions: create, resolve, end and prune.

A session is a row keyed by the SHA-256 of a random 256-bit value that only
the browser's HttpOnly cookie holds. The server decides when it ends: after an
absolute lifetime, after the idle limit (the ``idle_lock_minutes`` setting)
without a request, or when it is ended (sign out, sign out other devices, an
account change). ``last_seen_at`` is written at most once a minute.

The ending functions run query-level deletes and leave the commit to the
caller, so an account change and the sessions it ends commit together.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.models.setting import Setting
from app.models.user_session import UserSession

TOUCH_INTERVAL = timedelta(minutes=1)
DEFAULT_IDLE_MINUTES = 30
# A cookie value longer than this is not one the server issued; it is refused
# before it is hashed.
MAX_TOKEN_LENGTH = 128
LABEL_MAX = 100


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_session_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _browser_of(ua: str) -> str:
    if "Edg/" in ua:
        return "Edge"
    if "Firefox/" in ua or "FxiOS/" in ua:
        return "Firefox"
    if "Chrome/" in ua or "CriOS/" in ua:
        return "Chrome"
    if "Safari/" in ua:
        return "Safari"
    return "Unknown browser"


def _system_of(ua: str) -> str:
    for marker, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                         ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")):
        if marker in ua:
            return name
    return "Unknown system"


def device_label(user_agent: str | None) -> str:
    """A short browser and system name for the user's own list of sign-ins,
    for example "Firefox on Windows". The user agent itself is not kept."""
    if not user_agent:
        return "Unknown browser on Unknown system"
    return f"{_browser_of(user_agent)} on {_system_of(user_agent)}"[:LABEL_MAX]


def idle_limit(db: Session) -> timedelta:
    """The idle limit admins chose in Settings, or the default for anything else."""
    from app.routers.settings import IDLE_LOCK_CHOICES, IDLE_LOCK_KEY
    row = db.query(Setting).filter(Setting.key == IDLE_LOCK_KEY).first()
    value = row.value if row else None
    minutes = int(value) if value in IDLE_LOCK_CHOICES else DEFAULT_IDLE_MINUTES
    return timedelta(minutes=minutes)


def create_session(db: Session, user_id: int, user_agent: str | None,
                   trusted_until: datetime | None = None) -> str:
    """Add a session for the user and return the raw value for its cookie. On a
    trusted device it lasts as long as the trust; otherwise 12 hours. The
    caller commits."""
    now = _now()
    raw = secrets.token_urlsafe(32)
    expires = trusted_until or now + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES)
    db.add(UserSession(
        token_hash=hash_session_token(raw), user_id=user_id, created_at=now, last_seen_at=now,
        expires_at=expires, trusted=trusted_until is not None, label=device_label(user_agent),
    ))
    return raw


def find_session(db: Session, raw: str | None) -> UserSession | None:
    """The session a cookie value names, live or not."""
    if not raw or len(raw) > MAX_TOKEN_LENGTH:
        return None
    return db.query(UserSession).filter(UserSession.token_hash == hash_session_token(raw)).first()


def resolve_session(db: Session, raw: str | None) -> UserSession | None:
    """The live session a cookie value names, or None.

    A session past its end or its idle limit is deleted here, so the next
    request with the same cookie finds nothing either. A live one has its last
    use recorded, at most once a minute. Commits when it writes.
    """
    row = find_session(db, raw)
    if row is None:
        return None
    now = _now()
    if row.expires_at <= now or row.last_seen_at + idle_limit(db) <= now:
        db.delete(row)
        db.commit()
        return None
    if now - row.last_seen_at >= TOUCH_INTERVAL:
        row.last_seen_at = now
        db.commit()
    return row


def end_trust(db: Session, session_id: int | None, now: datetime | None = None) -> None:
    """Make a trusted session an ordinary one: no longer marked trusted, and
    ending within the normal lifetime from now. The caller commits."""
    row = db.get(UserSession, session_id) if session_id is not None else None
    if row is None or not row.trusted:
        return
    row.trusted = False
    row.expires_at = min(row.expires_at, (now or _now()) + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES))


def end_sessions(db: Session, user_id: int, keep_id: int | None = None) -> int:
    """End every session of the user, except ``keep_id`` when given. Returns
    how many ended. The caller commits."""
    query = db.query(UserSession).filter(UserSession.user_id == user_id)
    if keep_id is not None:
        query = query.filter(UserSession.id != keep_id)
    return query.delete(synchronize_session=False)


def live_sessions(db: Session, user_id: int, current_id: int | None) -> list[UserSession]:
    """The user's live sessions, this one first, then newest first."""
    now = _now()
    rows = (
        db.query(UserSession)
        .filter(UserSession.user_id == user_id, UserSession.expires_at > now,
                UserSession.last_seen_at > now - idle_limit(db))
        .order_by(UserSession.created_at.desc(), UserSession.id.desc())
        .all()
    )
    return [r for r in rows if r.id == current_id] + [r for r in rows if r.id != current_id]


def prune_sessions(db: Session) -> int:
    """Delete every session past its end or its idle limit. Commits."""
    now = _now()
    ended = (
        db.query(UserSession)
        .filter(or_(UserSession.expires_at <= now, UserSession.last_seen_at <= now - idle_limit(db)))
        .delete(synchronize_session=False)
    )
    db.commit()
    return ended
