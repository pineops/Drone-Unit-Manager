"""Email notification preferences and digest preview/test endpoints."""

import json
import logging
import re
from collections import defaultdict
from time import time
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.constants import APP_TITLE
from app.deps import CurrentUser, DBSession
from app.models.notification_preference import NotificationPreference
from app.models.notification_log import NotificationLog
from app.responses import responses
from app.services import auth_mail, email_change
from app.services.audit import log_action
from app.services.email_digest import OPT_IN_CATEGORIES
from app.services.permissions import can

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

DEFAULT_CATEGORIES = [
    "pending_approvals", "needs_review", "expiring_certs",
    "expiring_registrations", "overdue_maintenance",
    "assigned_missions", "overdue_checkouts", "recent_incidents",
]
# Opt-in categories are valid to save but are not in the default list.
VALID_CATEGORIES = [*DEFAULT_CATEGORIES, *sorted(OPT_IN_CATEGORIES)]

# Single-line address with no whitespace/control chars (header-injection guard).
# Not RFC-complete; just rejects newlines/control chars and obvious non-emails.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+\Z")
DEFAULT_SEND_TIME = "07:00"
# 24-hour HH:MM. A value the scheduler cannot read would silently never send.
SEND_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d\Z")

# A test digest is logged with this status, not "sent", so it never counts as
# the day's scheduled digest.
TEST_SEND_STATUS = "test"

# Test sends allowed per user in the window. The digest carries unit data and
# the override address can be anywhere, so the test button must not become a
# way to mail it out in bulk.
_TEST_SEND_LIMIT = 3
_TEST_SEND_WINDOW = 600  # seconds
_test_sends: dict[int, list[float]] = defaultdict(list)
# SMTP test emails (Integrations) get the same limit, counted on their own.
_smtp_test_sends: dict[int, list[float]] = defaultdict(list)


class NotificationPrefUpdate(BaseModel):
    """Schema for updating notification preferences."""
    enabled: Optional[bool] = None
    frequency: Optional[str] = None  # daily, weekly, off
    send_time: Optional[str] = None  # HH:MM
    send_day: Optional[int] = None  # 0-6 for weekly
    categories: Optional[list[str]] = None
    email_override: Optional[str] = None


class NotificationPrefOut(BaseModel):
    """Schema for notification preference response."""
    enabled: bool
    frequency: str
    send_time: str
    send_day: Optional[int] = None
    categories: list[str]
    email_override: Optional[str] = None

    model_config = {"from_attributes": True}


def _check_test_send_rate(user_id: int, sends: dict[int, list[float]] = _test_sends) -> None:
    """Count a test send for ``user_id`` in ``sends``, refusing it past the limit.

    Raises:
        HTTPException: 429 when the user has used up the window's sends.
    """
    now = time()
    recent = [t for t in sends[user_id] if now - t < _TEST_SEND_WINDOW]
    if len(recent) >= _TEST_SEND_LIMIT:
        raise HTTPException(429, "Too many test emails. Try again in a few minutes.")
    sends[user_id] = recent + [now]


def check_smtp_test_rate(user_id: int) -> None:
    """The test-digest limit, applied to SMTP test emails (429 past it)."""
    _check_test_send_rate(user_id, _smtp_test_sends)


def _check_pref_values(data: NotificationPrefUpdate) -> None:
    """Refuse a send time, send day or category the digest cannot use (400)."""
    if data.send_time is not None and not SEND_TIME_RE.match(data.send_time):
        raise HTTPException(400, "send_time must be a 24-hour time HH:MM, 00:00 to 23:59")
    if data.send_day is not None and not 0 <= data.send_day <= 6:
        raise HTTPException(400, "send_day must be 0 (Monday) to 6 (Sunday)")
    if data.categories is not None:
        unknown = [c for c in data.categories if c not in VALID_CATEGORIES]
        if unknown:
            raise HTTPException(400, f"Unknown digest categories: {', '.join(map(str, unknown))}")


def _get_or_create_pref(db: Session, user_id: int) -> NotificationPreference:
    """Get existing preferences or create defaults for a user."""
    pref = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user_id
    ).first()
    if not pref:
        pref = NotificationPreference(user_id=user_id)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return pref


@router.get("/preferences")
def get_preferences(
    db: DBSession,
    user: CurrentUser,
):
    """Get the current user's email notification preferences."""
    pref = _get_or_create_pref(db, user.id)
    try:
        cats = json.loads(pref.categories) if pref.categories else DEFAULT_CATEGORIES
    except (json.JSONDecodeError, TypeError):
        cats = DEFAULT_CATEGORIES
    return {
        "enabled": pref.enabled,
        "frequency": pref.frequency,
        "send_time": pref.send_time,
        "send_day": pref.send_day,
        "categories": cats,
        "email_override": pref.email_override,
        "email_override_confirmed": pref.email_override_confirmed_at is not None,
    }


@router.put("/preferences", responses=responses(400, 403))
def update_preferences(
    data: NotificationPrefUpdate,
    db: DBSession,
    user: CurrentUser,
):
    """Update the current user's email notification preferences.

    A field left out keeps its value. A field sent as null clears it: send_day
    and email_override become empty, send_time and categories go back to their
    defaults; enabled and frequency cannot be null.
    """
    _check_pref_values(data)
    sent = data.model_fields_set
    for field in ("enabled", "frequency"):
        if field in sent and getattr(data, field) is None:
            raise HTTPException(400, f"{field} cannot be empty")
    pref = _get_or_create_pref(db, user.id)
    if data.enabled is not None:
        pref.enabled = data.enabled
    if data.frequency is not None:
        if data.frequency not in ("daily", "weekly", "off"):
            raise HTTPException(400, "Frequency must be 'daily', 'weekly', or 'off'")
        pref.frequency = data.frequency
    if "send_time" in sent:
        pref.send_time = data.send_time or DEFAULT_SEND_TIME
    if "send_day" in sent:
        pref.send_day = data.send_day
    if "categories" in sent:
        pref.categories = json.dumps(DEFAULT_CATEGORIES if data.categories is None else data.categories)
    confirm_token = None
    if "email_override" in sent:
        override = (data.email_override or "").strip()
        if not override:
            pref.email_override = None
            pref.email_override_confirmed_at = None
        elif not can(db, user, "digest.redirect"):
            raise HTTPException(403, "You do not have permission to send the digest to another address")
        elif _CONTROL_CHARS_RE.search(override) or not EMAIL_RE.match(override):
            raise HTTPException(400, "email_override must be a valid email address")
        elif override != pref.email_override or pref.email_override_confirmed_at is None:
            # A new address is used only once its link is opened, so a typo or
            # someone else's address never receives the digest. Saving an
            # address still waiting for its link sends a fresh one.
            pref.email_override = override
            pref.email_override_confirmed_at = None
            confirm_token = email_change.start(db, user, override, email_change.DIGEST)
        # Where a user's digest goes is worth a trail: it can point off-site.
        log_action(db, user.id, user.display_name, "update", "notification_preference",
                   entity_id=pref.id, details=f"email_override={pref.email_override or '(cleared)'}")
    db.commit()
    # The digest address as stored, so the page shows what the server holds
    # rather than guessing from the message.
    state = {"email_override": pref.email_override,
             "email_override_confirmed": pref.email_override_confirmed_at is not None}
    if confirm_token is not None:
        if not auth_mail.send_confirm_link(db, pref.email_override, confirm_token, digest=True):
            return {"ok": True, "message": "Preferences saved, but the confirmation link for the digest address "
                                           "could not be emailed. Save again to retry.", **state}
        return {"ok": True, "message": "Preferences saved. Open the link sent to the digest address to start "
                                       "using it.", **state}
    return {"ok": True, "message": "Notification preferences updated", **state}


@router.get("/preview")
def preview_digest(
    db: DBSession,
    user: CurrentUser,
):
    """Preview what the next digest email would contain for the current user."""
    from app.services.email_digest import build_digest
    digest = build_digest(db, user)
    if not digest:
        return {"empty": True, "message": "No actionable items to report", "sections": {}}
    return {"empty": False, "sections": digest}


@router.post("/send-test", responses=responses(400, 429))
def send_test_digest(
    db: DBSession,
    user: CurrentUser,
):
    """Send a test digest email to the current user immediately."""
    from app.services.email_digest import build_digest, digest_address, render_digest_html, send_email
    from app.models.setting import Setting

    pref = _get_or_create_pref(db, user.id)
    to_email = digest_address(db, user, pref)
    if not to_email:
        raise HTTPException(400, "No confirmed email address. Add an email to your account and open the link sent to it.")

    digest = build_digest(db, user)
    if not digest:
        return {"ok": False, "message": "No actionable items to include in the digest"}

    org_name_setting = db.query(Setting).filter(Setting.key == "org_name").first()
    org_name = org_name_setting.value if org_name_setting else APP_TITLE

    html = render_digest_html(digest, user, org_name)
    subject = f"{org_name} — Daily Digest"

    _check_test_send_rate(user.id)
    success = send_email(to_email, subject, html, db)
    log_action(db, user.id, user.display_name, "send_test", "notification",
               details=f"to={to_email}, sent={success}")
    db.commit()
    if success:
        # Logged as a test so the scheduler still sends today's digest.
        log = NotificationLog(
            user_id=user.id,
            subject=subject,
            status=TEST_SEND_STATUS,
            categories_included=json.dumps(list(digest.keys())),
            item_count=sum(len(v) if isinstance(v, list) else 0 for v in digest.values()),
        )
        db.add(log)
        db.commit()
        return {"ok": True, "message": f"Test digest sent to {to_email}"}
    else:
        return {"ok": False, "message": "Failed to send email. Check SMTP settings in Integrations."}


@router.get("/log")
def get_notification_log(
    db: DBSession,
    user: CurrentUser,
    limit: int = 50,
    mine: bool = False):
    """Get notification send history: an admin sees every user's unless
    ``mine`` asks for their own only (the preferences card); others see their own."""
    q = db.query(NotificationLog)
    if mine or user.role != "admin":
        q = q.filter(NotificationLog.user_id == user.id)
    logs = q.order_by(NotificationLog.sent_at.desc()).limit(limit).all()
    return [
        {
            "id": log.id,
            "sent_at": log.sent_at.isoformat() if log.sent_at else None,
            "subject": log.subject,
            "status": log.status,
            "error_message": log.error_message,
            "item_count": log.item_count,
        }
        for log in logs
    ]
