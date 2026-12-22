"""Trusted devices: a browser that skips the emailed code for a set number of days.

Trust is a random value in its own HttpOnly cookie, stored hashed with the user
and an expiry. A password change or reset, an email change, deactivation and
signing out of other devices or of every device forget every trusted device of
the account.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models.sign_in import TrustedDevice
from app.services.one_time import new_token, token_hash, usable
from app.services.sign_in_policy import _aware, now_utc


def trust(db: Session, user_id: int, days: int, now: datetime | None = None) -> tuple[str, datetime]:
    """Trust this browser for ``days``; returns the cookie value and when trust
    ends. The caller commits."""
    now = now or now_utc()
    raw = new_token()
    until = now + timedelta(days=days)
    db.add(TrustedDevice(user_id=user_id, token_hash=token_hash(raw), created_at=now, expires_at=until))
    return raw, until


def find(db: Session, raw: str | None, user_id: int, now: datetime | None = None) -> TrustedDevice | None:
    """The live trust this cookie value gives the user, if any. A value of
    another account gives nothing."""
    if not usable(raw):
        return None
    row = db.query(TrustedDevice).filter(TrustedDevice.token_hash == token_hash(raw)).first()
    if row is None or row.user_id != user_id or _aware(row.expires_at) <= (now or now_utc()):
        return None
    return row


def forget(db: Session, user_id: int) -> int:
    """Forget every trusted device of the account. The caller commits."""
    return db.query(TrustedDevice).filter(TrustedDevice.user_id == user_id).delete(synchronize_session=False)


def prune(db: Session, now: datetime | None = None) -> int:
    """Remove trust that has run out. Commits."""
    removed = (db.query(TrustedDevice).filter(TrustedDevice.expires_at <= (now or now_utc()))
               .delete(synchronize_session=False))
    db.commit()
    return removed
