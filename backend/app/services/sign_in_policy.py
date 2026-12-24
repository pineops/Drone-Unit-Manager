# Ported from pineops/signal90 src/domain/auth/sign-in-policy.ts and src/domain/auth/wait-text.ts at a4c206d.
"""Sign-in limits, who needs the emailed code, and the dormant lock.

Counts live in ``auth_throttle``: one row per counted attempt, by kind and key,
inside a sliding 15-minute window. Every count and check for a key runs under
that key's write lock (services.auth_lock), so parallel requests cannot all
pass a limit.

Kinds, with their limits:

* ``password_ip``: password checks for one username from one address. The
  sixth in the window is refused (429). People who share an address never
  count against each other's accounts.
* ``password``: failed password checks for one username from every address
  together. Counted after the check and never a refusal, so nobody can lock
  the owner out. Reaching the limit marks the account (users.code_forced_at):
  from then on the right password needs the emailed code, whatever the role
  or device, until a sign-in completes or the password is set again. The mark
  does not fade with the window, so waiting out the count gains nothing. A
  completed sign-in clears both password counts.
* ``code_send``: sign-in codes emailed to one account.
* ``reset_send``: reset links emailed to one account. Kept apart from
  ``code_send``, so a stranger asking for resets cannot stop the owner's codes.
* ``code_verify``: code checks for one account, across codes.
* ``ip``: failed password checks from one address, across every account. The
  failure that reaches the limit blocks the address (services.ip_blocks).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.models.setting import Setting
from app.models.sign_in import AuthThrottle
from app.models.user import User
from app.services.auth_lock import key_lock

THROTTLE_WINDOW = timedelta(minutes=15)
IP_FAILURE_LIMIT = 15
THROTTLE_LIMITS = {
    "password_ip": 5, "password": 10, "code_send": 5, "reset_send": 5, "code_verify": 10,
    "ip": IP_FAILURE_LIMIT,
}

# Settings that decide who needs the code and for how long a device is trusted.
CODE_SWITCH_KEYS = {"pilot": "sign_in_code_pilot", "viewer": "sign_in_code_viewer"}
TRUSTED_DEVICE_DAYS_KEY = "trusted_device_days"
DORMANT_DAYS_KEY = "dormant_lock_days"
DEFAULT_TRUSTED_DEVICE_DAYS = 30
DEFAULT_DORMANT_DAYS = 90
MAX_SETTING_DAYS = 3650
INACTIVITY = "inactivity"


@dataclass(frozen=True)
class ThrottleResult:
    ok: bool
    retry_after: timedelta = timedelta(0)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    """Core reads through UTCDateTime come back aware; plain SQL may not."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def username_key(username: str) -> str:
    """The key a username is counted under: case and surrounding space never
    give a guesser a fresh count."""
    return username.strip().lower()


def wait_text(wait: timedelta) -> str:
    """"12 minutes", "1 minute" or "40 seconds": a wait in words, rounded up."""
    ms = wait.total_seconds() * 1000
    if ms < 60_000:
        s = max(1, -(-int(ms) // 1000))
        return f"{s} {'second' if s == 1 else 'seconds'}"
    m = -(-int(ms) // 60_000)
    return f"{m} {'minute' if m == 1 else 'minutes'}"


def _where(kind: str, key: str):
    return (AuthThrottle.kind == kind, AuthThrottle.key == key)


def _count(conn: Connection, kind: str, key: str, now: datetime) -> tuple[int, datetime | None]:
    row = conn.execute(
        select(func.count(), func.min(AuthThrottle.at))
        .where(*_where(kind, key), AuthThrottle.at > now - THROTTLE_WINDOW)
    ).one()
    return row[0], (_aware(row[1]) if row[1] is not None else None)


def take_attempt_in(conn: Connection, kind: str, key: str, now: datetime) -> ThrottleResult:
    """Count one attempt on a connection that already holds the key's lock.
    Refuses it, recording nothing, when the key already has its limit in the
    window, and says how long until the oldest of them leaves it."""
    conn.execute(delete(AuthThrottle).where(*_where(kind, key), AuthThrottle.at <= now - THROTTLE_WINDOW))
    n, oldest = _count(conn, kind, key, now)
    if n >= THROTTLE_LIMITS[kind]:
        return ThrottleResult(False, (oldest or now) + THROTTLE_WINDOW - now)
    conn.execute(insert(AuthThrottle).values(kind=kind, key=key, at=now))
    return ThrottleResult(True)


def take_attempt(kind: str, key: str, now: datetime | None = None) -> ThrottleResult:
    """Count an attempt before it is made, or refuse it (see take_attempt_in).
    The clock is read after the lock is held, so a wait counts."""
    with key_lock(kind, key) as conn:
        return take_attempt_in(conn, kind, key, now or now_utc())


def count_password_failure(username: str, now: datetime | None = None) -> None:
    """Count a failed password check against the account, after the check;
    never refused. The failure that reaches the limit marks the account, so
    its next sign-in needs the emailed code (see the module notes)."""
    key = username_key(username)
    now = now or now_utc()
    with key_lock("password", key) as conn:
        take_attempt_in(conn, "password", key, now)
        n, _ = _count(conn, "password", key, now)
        if n >= THROTTLE_LIMITS["password"]:
            # Matched in Python with username_key: SQLite's lower() folds ASCII
            # only and keeps surrounding space, so "Änne" or " Bob " would be missed.
            ids = [row.id for row in conn.execute(select(User.id, User.username))
                   if username_key(row.username) == key]
            if ids:
                conn.execute(update(User).where(User.id.in_(ids), User.code_forced_at.is_(None))
                             .values(code_forced_at=now))


def clear_attempts(kind: str, key: str) -> None:
    """Forget counted attempts after a success."""
    with key_lock(kind, key) as conn:
        conn.execute(delete(AuthThrottle).where(*_where(kind, key)))


def clear_password_counts(username: str, password_ip_key: str | None = None) -> None:
    """A completed sign-in clears the account's failed-password count and the
    per-address count it signed in from."""
    clear_attempts("password", username_key(username))
    if password_ip_key:
        clear_attempts("password_ip", password_ip_key)


def clear_counts_after_reset(username: str) -> None:
    """A completed password reset proves the mailbox, so failures made with the
    old password stop counting: the account's count and its per-address counts
    from every address are cleared, and the new password is not refused for
    them."""
    key = username_key(username)
    clear_attempts("password", key)
    with key_lock("password_ip", key) as conn:
        conn.execute(delete(AuthThrottle).where(AuthThrottle.kind == "password_ip",
                                                AuthThrottle.key.startswith(f"{key}|", autoescape=True)))


def password_ip_key(username: str, address: str) -> str:
    """The username with the address it is tried from; an IPv6 address counts
    as its /64, so moving inside one connection gains no fresh count."""
    from app.services.ip_blocks import ip_ban_key  # ip_blocks imports this module
    return f"{username_key(username)}|{ip_ban_key(address)}"


def prune_throttle(db: Session, now: datetime | None = None) -> int:
    """Drop every counted attempt older than the window, whatever its key (the
    scheduler; per-key pruning misses keys never tried again). Commits."""
    removed = db.query(AuthThrottle).filter(AuthThrottle.at <= (now or now_utc()) - THROTTLE_WINDOW) \
        .delete(synchronize_session=False)
    db.commit()
    return removed


# Settings ---------------------------------------------------------------------

def _setting(db: Session, key: str) -> str | None:
    row = db.get(Setting, key)
    return row.value if row else None


def _days(db: Session, key: str, default: int) -> int:
    """The stored number of days, read with int() as the settings API checks
    it (so "+0" or " 0 " is 0); the default for anything else."""
    value = _setting(db, key)
    try:
        days = int(value)
    except (TypeError, ValueError):
        return default
    return default if days < 0 else min(days, MAX_SETTING_DAYS)


def trusted_device_days(db: Session) -> int:
    """How long a device stays trusted; 0 turns trust off."""
    return _days(db, TRUSTED_DEVICE_DAYS_KEY, DEFAULT_TRUSTED_DEVICE_DAYS)


def dormant_days(db: Session) -> int:
    """Days without a sign-in before an account locks; 0 turns the lock off."""
    return _days(db, DORMANT_DAYS_KEY, DEFAULT_DORMANT_DAYS)


def role_needs_code(db: Session, role: str) -> bool:
    """Whether this role must enter an emailed code at sign-in. Admins and
    supervisors always must; pilots and viewers by their switch, on unless an
    admin turned it off. Any other role must."""
    key = CODE_SWITCH_KEYS.get(role)
    if key is None:
        return True
    return _setting(db, key) != "false"


# Dormant lock -----------------------------------------------------------------

def inactivity_period_text(days: int) -> str:
    """90 -> "3 months"; periods that are not whole 30-day months read as days."""
    if days % 30 == 0:
        months = days // 30
        return f"{months} {'month' if months == 1 else 'months'}"
    return f"{days} {'day' if days == 1 else 'days'}"


def inactivity_notice(days: int) -> str:
    """The notice shown on the sign-in page."""
    return f"Accounts not signed in within the past {inactivity_period_text(days)} require a password reset."


def is_inactive(last_sign_in_at: datetime | None, created_at: datetime, password_set_at: datetime | None,
                lock_days: int, now: datetime) -> bool:
    """True when the later of the last sign-in (account creation when never
    signed in) and the last password set is more than ``lock_days`` ago. A
    password set counts, so a completed reset unlocks."""
    base = _aware(last_sign_in_at or created_at)
    if password_set_at is not None:
        base = max(base, _aware(password_set_at))
    return now - base > timedelta(days=lock_days)


def _same(column, value):
    return column.is_(None) if value is None else column == value


def check_dormant(db: Session, user: User, now: datetime | None = None) -> bool:
    """Lock the account when it has not been used within the set number of
    days, audited as the system. True when the account is locked (already, or
    now). Commits when it locks.

    ``user`` may have been loaded before a password check, and a reset or
    sign-in may have landed since: the lock is written only while both dates
    are still the ones judged here, and the stored state is returned."""
    if user.locked_at is not None:
        return True
    days = dormant_days(db)
    now = now or now_utc()
    if days == 0 or not is_inactive(user.last_sign_in_at, user.created_at, user.password_set_at, days, now):
        return False
    from app.services.audit import log_action
    locked = (
        db.query(User).filter(User.id == user.id, User.locked_at.is_(None),
                              _same(User.last_sign_in_at, user.last_sign_in_at),
                              _same(User.password_set_at, user.password_set_at))
        .update({User.locked_at: now, User.lock_reason: INACTIVITY}, synchronize_session=False)
    )
    if locked:
        log_action(db, None, "System", "lock", "user", user.id, user.username,
                   details=f"Locked after {inactivity_period_text(days)} without a sign-in")
    db.commit()
    db.refresh(user)
    return user.locked_at is not None


def unlock(db: Session, user: User, reason: str) -> None:
    """Clear an inactivity lock after a password reset, audited as the system.
    The caller commits."""
    if user.locked_at is None:
        return
    from app.services.audit import log_action
    user.locked_at = None
    user.lock_reason = None
    log_action(db, None, "System", "unlock", "user", user.id, user.username, details=reason)
