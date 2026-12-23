# Ported from pineops/signal90 src/domain/auth/sign-in-policy.ts (completePasswordReset, revokeEarlierResetTokens) at a4c206d.
"""Self-service password reset by email, and the break-glass sign-in link.

"Forgot password" takes a username or an email address and always answers the
same way. A link goes only to an active account's confirmed address; it lasts
1 hour and works once. Asking again sends another link that ends with the
first, so nobody can cancel the owner's link by asking for more. A completed
reset ends every session, forgets trusted devices, ends waiting codes and
clears a dormant lock.

The break-glass link is made on the server's command line (app.cli) for an
active administrator: one use, 15 minutes, audited.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.sign_in import EmailChange, PasswordReset, SignInLink
from app.models.user import User, email_key
from app.services import api_tokens as api_tokens_service, email_codes, sessions as sessions_service, trusted_devices
from app.services.audit import log_action
from app.services.one_time import new_token, token_hash, usable, use_up
from app.services.sign_in_policy import _aware, now_utc, unlock

RESET_TTL = timedelta(hours=1)
LINK_TTL = timedelta(minutes=15)
MAX_IDENTIFIER_LENGTH = 320


def reset_candidates(db: Session, identifier: str) -> list[User]:
    """Active accounts with a confirmed address that the username or address names."""
    text = identifier.strip()
    if not text:
        return []
    return (db.query(User)
            .filter(User.is_active.is_(True), User.email_confirmed_at.isnot(None), User.email.isnot(None),
                    or_(User.username == text, func.lower(User.email) == email_key(text)))
            .order_by(User.id).all())


def issue_reset(db: Session, user: User, now: datetime | None = None) -> str:
    """A new reset link's token. Links already sent keep working, and the new
    one ends when the earliest live one does: asking again, whoever asks,
    neither cancels the owner's link nor makes a link last longer. The caller
    commits, then sends it."""
    now = now or now_utc()
    mine = db.query(PasswordReset).filter(PasswordReset.user_id == user.id)
    mine.filter(PasswordReset.expires_at <= now).delete(synchronize_session=False)
    earliest = mine.with_entities(func.min(PasswordReset.expires_at)).scalar()
    raw = new_token()
    db.add(PasswordReset(user_id=user.id, token_hash=token_hash(raw), created_at=now,
                         expires_at=_aware(earliest) if earliest else now + RESET_TTL))
    return raw


def find_reset(db: Session, raw: str | None, now: datetime | None = None) -> PasswordReset | None:
    """The live link a token names, for an account that is still turned on."""
    if not usable(raw):
        return None
    row = db.query(PasswordReset).filter(PasswordReset.token_hash == token_hash(raw)).first()
    if row is None or _aware(row.expires_at) <= (now or now_utc()):
        return None
    user = db.get(User, row.user_id)
    return row if user is not None and user.is_active else None


def after_password_set(db: Session, user: User, now: datetime | None = None) -> None:
    """What every password change, reset and admin reset does to the account:
    every session ends, no device stays trusted, codes and reset links already
    sent stop working, and a dormant lock is cleared. The caller commits."""
    user.password_set_at = now or now_utc()
    user.code_forced_at = None
    sessions_service.end_sessions(db, user.id)
    trusted_devices.forget(db, user.id)
    email_codes.end_codes(db, user.id)
    db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete(synchronize_session=False)
    unlock(db, user, "Unlocked by a password reset")


def complete_reset(db: Session, row: PasswordReset, password_hash: str) -> User | None:
    """Set the new password from a reset link; None when the link was used in
    the meantime. The caller commits."""
    if not use_up(db, PasswordReset, row):
        return None
    user = db.get(User, row.user_id)
    user.password_hash = password_hash
    after_password_set(db, user)
    # A reset means the old password may be known to someone else, so the
    # account's API keys go with it. An ordinary password change keeps them.
    api_tokens_service.revoke_owner_tokens(db, user, user, "password reset")
    log_action(db, user.id, user.display_name, "password_reset", "user", user.id, user.username,
               details="Password reset with an emailed link")
    return user


# Break-glass ------------------------------------------------------------------

def issue_sign_in_link(db: Session, username: str, now: datetime | None = None) -> str:
    """A one-time sign-in link token for an active administrator, audited.
    Raises ValueError when there is no such account. Commits."""
    user = db.query(User).filter(User.username == username).first()
    if user is None or not user.is_active or user.role != "admin":
        raise ValueError(f"No active administrator is named {username!r}.")
    now = now or now_utc()
    db.query(SignInLink).filter(SignInLink.user_id == user.id).delete(synchronize_session=False)
    raw = new_token()
    db.add(SignInLink(user_id=user.id, token_hash=token_hash(raw), created_at=now, expires_at=now + LINK_TTL))
    log_action(db, None, "System", "sign_in_link", "user", user.id, user.username,
               details="One-time sign-in link made on the server's command line (valid 15 minutes)")
    db.commit()
    return raw


def use_sign_in_link(db: Session, raw: str | None, now: datetime | None = None) -> User | None:
    """The administrator a live link signs in; the link is used up. None for a
    link that is unknown, used, expired, or whose account is no longer an
    active administrator. The caller commits."""
    if not usable(raw):
        return None
    row = db.query(SignInLink).filter(SignInLink.token_hash == token_hash(raw)).first()
    if row is None or not use_up(db, SignInLink, row):
        return None
    if _aware(row.expires_at) <= (now or now_utc()):
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.role != "admin":
        return None
    return user


def prune_links(db: Session, now: datetime | None = None) -> int:
    """Remove reset links, sign-in links and address confirmations past their
    end. Commits."""
    now = now or now_utc()
    removed = 0
    for model in (PasswordReset, SignInLink, EmailChange):
        removed += db.query(model).filter(model.expires_at <= now).delete(synchronize_session=False)
    db.commit()
    return removed
