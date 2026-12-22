"""Emailed sign-in codes: 6 digits, stored hashed, 10 minutes, 5 tries, newest only.

When a sign-in needs a code, the browser gets a random challenge in an HttpOnly
cookie and the account's address gets the code. The stored hash covers the
challenge and the code together, so the code works only in the browser that
entered the password, and a copy of the table cannot be searched for codes.
"""

import hmac
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models.sign_in import EmailCode
from app.models.user import User
from app.services.one_time import new_token, token_hash, usable
from app.services.sign_in_policy import _aware, now_utc

CODE_TTL = timedelta(minutes=10)
MAX_TRIES = 5
RIGHT, WRONG, USED_UP = "right", "wrong", "used_up"
_SEPARATORS = re.compile(r"[\s-]")


def _code_hash(challenge: str, code: str) -> str:
    return token_hash(f"{challenge}:{code}")


def normalize(code: str) -> str | None:
    """The six digits typed, without spaces or dashes a paste may carry; None
    when that is not six digits."""
    digits = _SEPARATORS.sub("", code or "")
    return digits if len(digits) == 6 and digits.isascii() and digits.isdigit() else None


def issue(db: Session, user: User, now: datetime | None = None) -> tuple[str, str]:
    """Make a code for the user's current address and return (challenge, code).
    Every older code of the account stops working. The caller commits, then
    sends the code."""
    now = now or now_utc()
    end_codes(db, user.id)
    challenge = new_token()
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(EmailCode(
        user_id=user.id, challenge_hash=token_hash(challenge), code_hash=_code_hash(challenge, code),
        email=user.email or "", attempts=0, created_at=now, expires_at=now + CODE_TTL,
    ))
    return challenge, code


def find(db: Session, challenge: str | None, now: datetime | None = None) -> EmailCode | None:
    """The live code waiting in the browser that holds ``challenge``."""
    if not usable(challenge):
        return None
    row = db.query(EmailCode).filter(EmailCode.challenge_hash == token_hash(challenge)).first()
    if row is None or _aware(row.expires_at) <= (now or now_utc()):
        return None
    return row


def check(db: Session, row: EmailCode, challenge: str, code: str) -> str:
    """Count one try, then compare. RIGHT, WRONG, or USED_UP when this wrong
    try was the last one or none were left (the code is removed), or when a
    resend removed it meanwhile. Commits."""
    # The commit below expires row, and a resend may delete it before it is
    # read again: from here on it is read by id, and a missing row is used up.
    row_id = row.id
    counted = (
        db.query(EmailCode).filter(EmailCode.id == row_id, EmailCode.attempts < MAX_TRIES)
        .update({EmailCode.attempts: EmailCode.attempts + 1}, synchronize_session=False)
    )
    if not counted:
        db.query(EmailCode).filter(EmailCode.id == row_id).delete(synchronize_session=False)
        db.commit()
        return USED_UP
    db.commit()
    stored = db.query(EmailCode.code_hash, EmailCode.attempts).filter(EmailCode.id == row_id).first()
    if stored is None:
        return USED_UP
    digits = normalize(code)
    if digits is not None and hmac.compare_digest(_code_hash(challenge, digits).encode(), stored.code_hash.encode()):
        return RIGHT
    if stored.attempts >= MAX_TRIES:
        db.query(EmailCode).filter(EmailCode.id == row_id).delete(synchronize_session=False)
        db.commit()
        return USED_UP
    return WRONG


def end_codes(db: Session, user_id: int) -> int:
    """End every waiting code of the account. The caller commits."""
    return db.query(EmailCode).filter(EmailCode.user_id == user_id).delete(synchronize_session=False)


def prune(db: Session, now: datetime | None = None) -> int:
    """Remove expired codes. Commits."""
    removed = db.query(EmailCode).filter(EmailCode.expires_at <= (now or now_utc())).delete(synchronize_session=False)
    db.commit()
    return removed
