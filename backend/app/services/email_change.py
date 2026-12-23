# Ported from pineops/signal90 src/domain/users/email-change.ts at a4c206d.
"""Changing an email address: a link to the new address, a notice to the old.

A new account address takes effect only when the link sent to it is opened
(24 hours, single use). Then every other session of the account ends, no
device stays trusted, a sign-in code or reset link already sent to the old
address stops working, and the address counts as confirmed. The old address is
told when the change is asked for, so its owner can act before it happens.

The digest override (digest.redirect) is confirmed the same way: it is stored
as typed and used only once its link is opened.
"""

from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.notification_preference import NotificationPreference
from app.models.sign_in import EmailChange, PasswordReset
from app.models.user import User, email_key
from app.services import email_codes, sessions as sessions_service, trusted_devices
from app.services.audit import log_action
from app.services.one_time import new_token, token_hash, usable, use_up
from app.services.sign_in_policy import _aware, now_utc

CONFIRM_TTL = timedelta(hours=24)
ACCOUNT, DIGEST = "account", "digest"


def start(db: Session, user: User, new_email: str, purpose: str = ACCOUNT, now: datetime | None = None) -> str:
    """Record a change waiting for its link and return the link's token. An
    earlier waiting change of the same kind stops working. The caller commits,
    then sends the link (and, for the account address, the notice)."""
    now = now or now_utc()
    db.query(EmailChange).filter(EmailChange.user_id == user.id, EmailChange.purpose == purpose) \
        .delete(synchronize_session=False)
    raw = new_token()
    db.add(EmailChange(user_id=user.id, purpose=purpose, new_email=new_email, token_hash=token_hash(raw),
                       created_at=now, expires_at=now + CONFIRM_TTL))
    return raw


def end_pending(db: Session, user_id: int) -> None:
    """End the account address changes waiting for their link, as when an
    admin sets the address directly. The caller commits."""
    db.query(EmailChange).filter(EmailChange.user_id == user_id, EmailChange.purpose == ACCOUNT) \
        .delete(synchronize_session=False)


def pending_email(db: Session, user_id: int, now: datetime | None = None) -> str | None:
    """The account address waiting for its link, if any."""
    row = (db.query(EmailChange)
           .filter(EmailChange.user_id == user_id, EmailChange.purpose == ACCOUNT)
           .order_by(EmailChange.id.desc()).first())
    if row is None or _aware(row.expires_at) <= (now or now_utc()):
        return None
    return row.new_email


def address_taken(db: Session, email: str, user_id: int | None) -> bool:
    """Whether another account already has this address, confirmed or not
    (compared without case): one account per address (users.ux_users_email).
    A blank address is never taken."""
    address = email_key(email)
    if not address:
        return False
    return db.query(User.id).filter(
        func.lower(User.email) == address, User.id != (user_id or 0),
    ).first() is not None


class AddressInUse(Exception):
    """Another account holds the address a link would confirm."""


def find(db: Session, raw: str | None, now: datetime | None = None) -> EmailChange | None:
    """The live change a link's token names."""
    if not usable(raw):
        return None
    row = db.query(EmailChange).filter(EmailChange.token_hash == token_hash(raw)).first()
    if row is None or _aware(row.expires_at) <= (now or now_utc()):
        return None
    return row


def confirm(db: Session, row: EmailChange, keep_session_id: int | None,
            now: datetime | None = None) -> tuple[User | None, int]:
    """Apply a change whose link was opened. Returns the user and how many of
    its sessions ended; no user when the link was used in the meantime, the
    account is turned off, or (for the digest) the override has changed since.
    Raises AddressInUse when another account has the account address confirmed
    (checked again here: the check at the start cannot see an account that
    confirmed it meanwhile); the caller then rolls back, so nothing changed
    and the link still works. The check follows the write that uses the link
    up, so on SQLite it runs under the write lock and two links for one
    address cannot both pass it. The caller commits."""
    now = now or now_utc()
    if not use_up(db, EmailChange, row):
        return None, 0
    if row.purpose == ACCOUNT and address_taken(db, row.new_email, row.user_id):
        raise AddressInUse()
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None, 0
    if row.purpose == DIGEST:
        pref = db.query(NotificationPreference).filter(NotificationPreference.user_id == user.id).first()
        if pref is None or (pref.email_override or "") != row.new_email:
            return None, 0
        pref.email_override_confirmed_at = now
        log_action(db, user.id, user.display_name, "confirm_email", "notification_preference",
                   entity_id=pref.id, details="Digest address confirmed")
        return user, 0
    if row.new_email == user.email:
        # The current address, confirmed: nothing else changes.
        user.email_confirmed_at = now
        log_action(db, user.id, user.display_name, "confirm_email", "user", user.id, user.username,
                   details="Email address confirmed")
        return user, 0
    old = user.email
    user.email = row.new_email
    user.email_confirmed_at = now
    ended = sessions_service.end_sessions(db, user.id, keep_id=keep_session_id)
    trusted_devices.forget(db, user.id)
    # The browser that stays signed in stays only as an ordinary session.
    sessions_service.end_trust(db, keep_session_id)
    email_codes.end_codes(db, user.id)
    # Reset links went to the old address.
    db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete(synchronize_session=False)
    log_action(db, user.id, user.display_name, "confirm_email", "user", user.id, user.username,
               changes={"email": {"old": old, "new": row.new_email}})
    return user, ended
