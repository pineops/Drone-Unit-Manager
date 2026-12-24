"""Email digest builder, renderer, and sender.

Queries actionable items across the system (pending approvals, expiring certs,
overdue maintenance, etc.) and sends formatted HTML digest emails via SMTP.
"""

import json
import logging
import smtplib
import ssl
from html import escape
from datetime import datetime, date, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from sqlalchemy.orm import Session

from app.constants import APP_TITLE
from app.models.pilot import Pilot
from app.models.user import User
from app.models.setting import Setting
from app.models.notification_preference import NotificationPreference
from app.services.permissions import can
from app.services.secrets import read_secret

logger = logging.getLogger(__name__)


def _get_setting(db: Session, key: str, default: str = "") -> str:
    """Read a setting value from the database."""
    s = db.query(Setting).filter(Setting.key == key).first()
    return s.value if s else default


# Left out unless the user's stored categories list them.
OPT_IN_CATEGORIES = {"requirements"}


def _is_category_enabled(enabled_categories: list | None, category: str) -> bool:
    """Check if a digest category is enabled (None or empty means all enabled,
    except an opt-in category, which must be listed)."""
    if category in OPT_IN_CATEGORIES:
        return category in (enabled_categories or [])
    return not enabled_categories or category in enabled_categories


def digest_address(db: Session, user: User, pref: NotificationPreference) -> str | None:
    """Where this user's digest goes: the override, once its link was opened,
    while the role holds digest.redirect; otherwise the account address once it
    is confirmed; otherwise nowhere. The override stays stored."""
    if pref.email_override and pref.email_override_confirmed_at and can(db, user, "digest.redirect"):
        return pref.email_override
    if user.email and user.email_confirmed_at:
        return user.email
    return None


def _build_pending_approvals(db: Session) -> list[dict] | None:
    from app.models.flight_approval import FlightPlan
    from app.services.local_time import display_zone
    pending = db.query(FlightPlan).filter(FlightPlan.status == "pending").all()
    if not pending:
        return None
    zone = display_zone(db)
    return [
        {"id": p.id, "title": p.title or f"Flight Plan #{p.id}", "submitted_by_id": p.submitted_by_id,
         "date": p.date_planned.astimezone(zone).strftime("%Y-%m-%d %H:%M") if p.date_planned else "TBD"}
        for p in pending
    ]


def _build_needs_review(db: Session) -> list[dict] | None:
    from app.models.flight import Flight
    from app.services.flight_scope import live_flight_clause
    needs_review = db.query(Flight).filter(live_flight_clause(), Flight.review_status == "needs_review").count()
    return [{"count": needs_review}] if needs_review > 0 else None


def _build_expiring_certs(db: Session, today: date, thirty_days: date) -> list[dict] | None:
    from app.models.certification import PilotCertification
    expiring = db.query(PilotCertification).filter(
        PilotCertification.expiration_date <= thirty_days,
        PilotCertification.expiration_date >= today,
    ).all()
    if not expiring:
        return None
    return [
        {"id": c.id,
         "pilot_name": (f"{c.pilot.first_name} {c.pilot.last_name}".strip() if c.pilot else "Unknown"),
         "cert_name": (c.certification_type.name if c.certification_type else "Certification"),
         "expires": str(c.expiration_date)}
        for c in expiring
    ]


def _build_expiring_registrations(db: Session, today: date, thirty_days: date) -> list[dict] | None:
    from app.models.vehicle import Vehicle
    from app.models.vehicle_registration import VehicleRegistration
    try:
        # Active fleet only — registrations on retired vehicles don't need renewal.
        exp_regs = db.query(VehicleRegistration).join(
            Vehicle, VehicleRegistration.vehicle_id == Vehicle.id
        ).filter(
            VehicleRegistration.expiry_date <= thirty_days,
            VehicleRegistration.expiry_date >= today,
            VehicleRegistration.is_current == True,
            Vehicle.status == "active",
        ).all()
        if not exp_regs:
            return None
        return [
            {"id": r.id, "registration_number": r.registration_number or "N/A",
             "expires": str(r.expiry_date)}
            for r in exp_regs
        ]
    except Exception:
        return None


def _build_overdue_maintenance(db: Session, today: date) -> list[dict] | None:
    from app.models.maintenance_schedule import MaintenanceSchedule
    overdue = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.is_active == True,
        MaintenanceSchedule.next_due <= today,
    ).all()
    if not overdue:
        return None
    return [
        {"id": m.id, "name": m.name, "entity_type": m.entity_type,
         "due": str(m.next_due)}
        for m in overdue
    ]


def _build_overdue_checkouts(db: Session) -> list[dict] | None:
    from app.models.equipment_checkout import EquipmentCheckout
    try:
        overdue_eq = db.query(EquipmentCheckout).filter(
            EquipmentCheckout.checked_in_at.is_(None),
            EquipmentCheckout.expected_return < datetime.now(),
        ).all()
        if not overdue_eq:
            return None
        return [
            {"id": e.id, "equipment_type": e.entity_type or "Equipment",
             "equipment_name": e.entity_name or "Unknown"}
            for e in overdue_eq
        ]
    except Exception:
        return None


def _build_recent_incidents(db: Session, pref) -> list[dict] | None:
    from app.models.incident import Incident
    freq = pref.frequency if pref else "daily"
    lookback = timedelta(days=1) if freq == "daily" else timedelta(days=7)
    since = datetime.now(timezone.utc) - lookback
    recent = db.query(Incident).filter(Incident.created_at >= since).all()
    if not recent:
        return None
    return [
        {"id": i.id, "title": i.title or f"Incident #{i.id}",
         "severity": i.severity or "unknown",
         "date": i.created_at.isoformat() if i.created_at else ""}
        for i in recent
    ]


# Open periods ending this many days from today or sooner are listed; misses
# saved this many days back are too.
REQUIREMENTS_LOOKAHEAD_DAYS = 7


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _not_met(db: Session, req, period, settings, today: date) -> tuple[str, int, int]:
    """'N of M pilots not met' for a period, N, and the period's unreviewed flight count."""
    from app.services.requirement_eval import EXCUSED, MET, evaluate_period
    progress = evaluate_period(db, req, period, today, settings.grace_days).values()
    behind = sum(p.status not in (MET, EXCUSED) for p in progress)
    return f"{behind} of {len(progress)} pilots not met", behind, sum(p.unreviewed_in_period for p in progress)


def _requirement_items(db: Session, req, settings, today: date) -> list[dict]:
    """A requirement's open period ending soon, and its periods pending review
    with their unreviewed flight count, when some pilot has not met it."""
    from app.services.requirement_periods import period_containing
    from app.services.requirement_results import pending_periods
    items = []
    current = period_containing(req.to_period_spec(settings.fiscal_start_month), today)
    if current and (current[1] - today).days <= REQUIREMENTS_LOOKAHEAD_DAYS:
        text, behind, _ = _not_met(db, req, current, settings, today)
        if behind:
            items.append({"requirement": req.name, "status": f"Period ends {current[1]}: {text}"})
    for period in pending_periods(db, req, settings, today):
        text, behind, unreviewed = _not_met(db, req, period, settings, today)
        if behind:
            items.append({"requirement": req.name,
                          "status": f"Pending review for {period[0]} to {period[1]}: {text}, "
                                    f"{_plural(unreviewed, 'unreviewed flight')}"})
    return items


def _recent_requirement_misses(db: Session) -> list[dict]:
    from app.models.flight_requirement import FlightRequirement, FlightRequirementResult
    from app.services.requirement_eval import MISSED
    since = datetime.now(timezone.utc) - timedelta(days=REQUIREMENTS_LOOKAHEAD_DAYS)
    rows = (
        db.query(FlightRequirementResult, FlightRequirement.name, Pilot)
        .join(FlightRequirement, FlightRequirement.id == FlightRequirementResult.requirement_id)
        .join(Pilot, Pilot.id == FlightRequirementResult.pilot_id)
        .filter(FlightRequirementResult.status == MISSED, FlightRequirementResult.saved_at >= since)
        .order_by(FlightRequirement.name, FlightRequirementResult.period_start, Pilot.id)
        .all()
    )
    return [{"requirement": name, "pilot": pilot.full_name,
             "status": f"Missed {row.period_start} to {row.period_end}"} for row, name, pilot in rows]


def _lapsed_pilots(db: Session) -> list[dict]:
    from app.services.requirement_lapses import open_lapses
    lapses = open_lapses(db)
    names = {pilot.id: pilot.full_name for pilot in db.query(Pilot).filter(
        Pilot.id.in_({row.pilot_id for row, _name in lapses}))}
    return [{"requirement": name, "pilot": names.get(row.pilot_id, ""), "status": f"Lapsed since {row.lapsed_on}"}
            for row, name in sorted(lapses, key=lambda found: (found[1], found[0].lapsed_on))]


def _build_requirements(db: Session) -> list[dict] | None:
    """Flight requirements: open periods ending within a week with pilots not
    met, periods pending review, misses saved in the last week, and the
    pilots lapsed on a rolling requirement now."""
    from app.models.flight_requirement import FlightRequirement
    from app.services.local_time import local_today
    from app.services.requirement_eval import unit_eval_settings
    today = local_today(db)
    settings = unit_eval_settings(db)
    items = []
    for req in (db.query(FlightRequirement).filter(FlightRequirement.is_active.is_(True))
                .order_by(FlightRequirement.name, FlightRequirement.id)):
        items.extend(_requirement_items(db, req, settings, today))
    items.extend(_recent_requirement_misses(db))
    items.extend(_lapsed_pilots(db))
    return items or None


def build_digest(db: Session, user: User) -> dict | None:
    """Build a digest of actionable items, each section following a permission.

    Args:
        db: Database session.
        user: The user to build the digest for.

    Returns:
        Dict of category -> list of item dicts, or None if nothing to report.
    """
    pref = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id
    ).first()
    enabled_categories = None
    if pref and pref.categories:
        try:
            enabled_categories = json.loads(pref.categories)
        except (json.JSONDecodeError, TypeError):
            pass

    today = date.today()
    thirty_days = today + timedelta(days=30)
    sections = {}

    # Define all possible digest sections with their permissions and builders
    section_defs = [
        ("pending_approvals", "flight_plans.approve", lambda: _build_pending_approvals(db)),
        ("needs_review", "flights.review", lambda: _build_needs_review(db)),
        ("expiring_certs", "certifications.view", lambda: _build_expiring_certs(db, today, thirty_days)),
        ("expiring_registrations", "registrations.view", lambda: _build_expiring_registrations(db, today, thirty_days)),
        ("overdue_maintenance", "maintenance.view", lambda: _build_overdue_maintenance(db, today)),
        ("overdue_checkouts", "fleet.view", lambda: _build_overdue_checkouts(db)),
        ("recent_incidents", "incidents.view", lambda: _build_recent_incidents(db, pref)),
        ("requirements", "requirements.view", lambda: _build_requirements(db)),
    ]

    for key, permission, builder in section_defs:
        if can(db, user, permission) and _is_category_enabled(enabled_categories, key):
            items = builder()
            if items:
                sections[key] = items

    return sections if sections else None


def _render_section_items(cat_key: str, items: list, count: int) -> str:
    """Render a single digest section's items as HTML."""
    if cat_key == "needs_review":
        return f'<p style="margin:4px 0;color:#666;">{count} flight(s) awaiting review</p>'
    html = ""
    for item in items:
        detail_parts = [
            escape(f"{k.replace('_', ' ').title()}: {v}") for k, v in item.items() if k != "id"
        ]
        html += f'<p style="margin:4px 0;padding:4px 8px;background:#f5f5f5;border-radius:4px;font-size:13px;">{" | ".join(detail_parts)}</p>'
    return html


def render_digest_html(sections: dict, user: User, org_name: str) -> str:
    """Render digest data as a responsive HTML email.

    Args:
        sections: Dict of category -> list of items from build_digest().
        user: The recipient user.
        org_name: Organization name for the email header.

    Returns:
        HTML string for the email body.
    """
    category_labels = {
        "pending_approvals": "Pending Flight Plan Approvals",
        "needs_review": "Flights Needing Review",
        "expiring_certs": "Expiring Certifications",
        "expiring_registrations": "Expiring FAA Registrations",
        "overdue_maintenance": "Overdue Maintenance",
        "assigned_missions": "Assigned Missions",
        "overdue_checkouts": "Overdue Equipment Checkouts",
        "recent_incidents": "Recent Incidents",
        "requirements": "Flight Requirements",
    }

    sections_html = ""
    for cat_key, items in sections.items():
        label = category_labels.get(cat_key, cat_key.replace("_", " ").title())
        count = items[0].get("count", len(items)) if items else 0
        items_html = _render_section_items(cat_key, items, count)
        display_count = count if cat_key == "needs_review" else len(items)
        sections_html += f"""
        <div style="margin-bottom:20px;">
            <h3 style="margin:0 0 8px;font-size:15px;color:#333;border-bottom:1px solid #eee;padding-bottom:4px;">
                {escape(label)} ({display_count})
            </h3>
            {items_html}
        </div>
        """

    today_str = date.today().strftime("%B %d, %Y")

    html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;padding:20px;color:#333;">
    <div style="background:#1a1a2e;color:white;padding:20px;border-radius:8px 8px 0 0;text-align:center;">
        <h1 style="margin:0;font-size:20px;">{escape(org_name)}</h1>
        <p style="margin:4px 0 0;opacity:0.8;font-size:13px;">Daily Digest — {today_str}</p>
    </div>
    <div style="border:1px solid #e0e0e0;border-top:none;padding:20px;border-radius:0 0 8px 8px;">
        <p style="margin:0 0 16px;">Hi {escape(user.display_name or '')},</p>
        <p style="margin:0 0 20px;color:#666;">Here's your summary of items that need attention:</p>
        {sections_html}
        <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
        <p style="font-size:12px;color:#999;text-align:center;">
            You can manage your notification preferences in Settings.<br>
            Sent by Drone Unit Manager
        </p>
    </div>
</body>
</html>"""
    return html


SMTP_TIMEOUT = 30  # seconds


def send_email(to_address: str, subject: str, html_body: str, db: Session, text_body: str | None = None) -> bool:
    """Send an HTML email via the configured SMTP server.

    Args:
        to_address: Recipient email address.
        subject: Email subject line.
        html_body: HTML content of the email.
        db: Database session for reading SMTP settings.
        text_body: The plain text part; the digest's fallback line when not given.

    Returns:
        True if the email was sent successfully, False otherwise.
    """
    smtp_host = _get_setting(db, "smtp_host")
    smtp_port = int(_get_setting(db, "smtp_port") or "587")
    smtp_user = _get_setting(db, "smtp_username")
    smtp_pass = read_secret(db, "smtp_password")
    smtp_from = _get_setting(db, "smtp_from_address")
    smtp_from_name = _get_setting(db, "smtp_from_name", APP_TITLE)
    smtp_tls = _get_setting(db, "smtp_tls", "true").lower() == "true"

    if not smtp_host or not smtp_from:
        logger.warning("SMTP not configured — cannot send email")
        return False

    encrypted = smtp_port == 465 or smtp_tls
    if smtp_user and smtp_pass and not encrypted:
        # The password would cross the network in the clear. Never fall back.
        logger.warning("SMTP login refused: the connection is not encrypted. Turn on TLS, or use port 465.")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{smtp_from_name} <{smtp_from}>"
    msg["To"] = to_address

    # Plain text fallback
    plain = text_body or "Daily Digest for Drone Unit Manager. View the full digest in the app."
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    # A default context verifies the server's certificate and hostname; the
    # bare calls did neither, so anyone on the path could read the password.
    # The timeout keeps a dead server from hanging the scheduler thread.
    tls = ssl.create_default_context()
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        if smtp_port == 465:
            # Port 465 = implicit SSL (Gmail, Yahoo, etc.)
            server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=SMTP_TIMEOUT, context=tls)
        elif smtp_tls:
            # Port 587 = STARTTLS. A server that does not offer it raises here;
            # the mail is not sent rather than sent in the clear.
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=SMTP_TIMEOUT)
            server.starttls(context=tls)
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=SMTP_TIMEOUT)

        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)

        server.sendmail(smtp_from, to_address, msg.as_string())
        server.quit()
        logger.info("Digest email sent to %s", to_address)
        return True
    except Exception:
        logger.exception("Failed to send email to %s", to_address)
        return False
