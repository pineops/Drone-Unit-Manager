# Ported from pineops/signal90 src/domain/auth/rate-limits.ts at a4c206d.
"""Per-address ceilings on the sign-in routes, as abuse protection only.

The real limits are per account (services.sign_in_policy), so people who share
an office address never lock each other out; these ceilings only stop one
address from hammering the sign-in routes. Counts are kept in the database, so
a restart does not reset them, and each is keyed by the SHA-256 of the address
and the route group, so no address is stored.

A window runs from the first request counted in it; a client that stays under
the ceiling is never refused.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from app.models.sign_in import RateLimit
from app.services.auth_lock import key_lock
from app.services.ip_blocks import ip_ban_key
from app.services.sign_in_policy import _aware, now_utc, wait_text


@dataclass(frozen=True)
class RateLimitRule:
    window: timedelta
    max: int


# Route groups and their ceilings. Generous on purpose: an office behind one
# address must never reach them in normal use.
IP_RATE_LIMITS = {
    "sign-in": RateLimitRule(timedelta(minutes=1), 60),
    "code": RateLimitRule(timedelta(minutes=1), 120),
    "reset-request": RateLimitRule(timedelta(minutes=10), 20),
    "link": RateLimitRule(timedelta(minutes=1), 60),
}
LONGEST_WINDOW = max(rule.window for rule in IP_RATE_LIMITS.values())


def stored_key(address: str, group: str) -> str:
    return hashlib.sha256(f"{address}|{group}".encode()).hexdigest()


def consume(address: str, group: str, now: datetime | None = None) -> timedelta | None:
    """Count one request from the address (an IPv6 address as its /64) against
    the group's ceiling. None when allowed; otherwise the wait until the
    window ends. A refused request counts nothing."""
    rule = IP_RATE_LIMITS[group]
    key = stored_key(ip_ban_key(address), group)
    with key_lock("rate", key) as conn:
        now = now or now_utc()
        row = conn.execute(select(RateLimit.count, RateLimit.window_start).where(RateLimit.key == key)).first()
        if row is None:
            conn.execute(insert(RateLimit).values(key=key, count=1, window_start=now))
            return None
        start = _aware(row.window_start)
        if now - start >= rule.window:
            conn.execute(update(RateLimit).where(RateLimit.key == key).values(count=1, window_start=now))
            return None
        if row.count >= rule.max:
            return start + rule.window - now
        conn.execute(update(RateLimit).where(RateLimit.key == key).values(count=row.count + 1))
        return None


def ceiling(group: str):
    """A route dependency that refuses (429) a request over the group's ceiling."""
    def check(request: Request) -> None:
        from app.routers.auth import _client_ip
        wait = consume(_client_ip(request), group)
        if wait is not None:
            raise HTTPException(429, f"Too many requests from this network. Try again in {wait_text(wait)}.")
    return check


def prune(db: Session, now: datetime | None = None) -> int:
    """Remove counts whose window ended under every rule; an ended count and a
    removed one both start again at 1, so this changes no answer. Commits."""
    cutoff = (now or now_utc()) - LONGEST_WINDOW
    removed = db.execute(delete(RateLimit).where(RateLimit.window_start <= cutoff)).rowcount
    db.commit()
    return removed
