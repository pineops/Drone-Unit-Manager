"""Background sync scheduler using APScheduler."""

import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from app.constants import APP_TITLE
from app.database import SessionLocal
from app.models.notification_log import NotificationLog
from app.models.setting import Setting
from app.services.audit_capture import machine_run
from app.services.local_time import local_today
from app.services.sync_lock import SyncBusy, sync_guard
from app.services.sync_manager import SyncManager

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None
SYNC_JOB_ID = "skydio_sync"
DIGEST_JOB_ID = "email_digest"
BACKUP_JOB_ID = "daily_backup"
MAINTENANCE_ALERT_JOB_ID = "maintenance_alerts"
# Local hour the daily overdue-maintenance alerts are raised.
MAINTENANCE_ALERT_HOUR = 6
TELEMETRY_SYNC_JOB_ID = "skydio_telemetry_sync"
REQUIREMENTS_DAILY_JOB_ID = "requirements_daily"
TRACK_FILL_JOB_ID = "track_fill"
SESSION_PRUNE_JOB_ID = "session_prune"
# Misses saved this many days back are emailed if not yet announced, wherever
# they were saved (this job, or a page load or edit that closed the period).
MISS_SWEEP_DAYS = 14


def check_maintenance_schedules(db):
    """Create alerts for overdue maintenance schedules, and dismiss open ones
    whose schedule is no longer overdue (completed, moved, ended or deleted)."""
    from datetime import date as date_type
    from app.models.maintenance_schedule import MaintenanceSchedule
    from app.models.alert import Alert
    from app.services.maintenance_due import schedule_alert_title

    today = date_type.today()
    overdue = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.is_active == True,
        MaintenanceSchedule.next_due <= today,
    ).all()

    with machine_run(db, "alert_check", "alert", details="Overdue maintenance check"):
        overdue_keys = {(schedule_alert_title(s), s.entity_type, s.entity_id) for s in overdue}
        for alert in db.query(Alert).filter(
            Alert.type == "maintenance_due", Alert.is_dismissed == False,
        ).all():
            if (alert.title, alert.entity_type, alert.entity_id) not in overdue_keys:
                alert.is_dismissed = True

        for schedule in overdue:
            # One open alert per schedule. Keyed on the equipment as well as the
            # name: two aircraft each with a "Monthly check" are two alerts.
            existing = db.query(Alert).filter(
                Alert.type == "maintenance_due",
                Alert.title == schedule_alert_title(schedule),
                Alert.entity_type == schedule.entity_type,
                Alert.entity_id == schedule.entity_id,
                Alert.is_dismissed == False,
            ).first()
            if existing:
                continue

            entity_info = f"{schedule.entity_type}"
            if schedule.entity_id:
                entity_info += f" #{schedule.entity_id}"

            if schedule.frequency == "one_time":
                what = "One-time task"
            else:
                freq_label = {"two_years": "2-year", "three_years": "3-year"}.get(
                    schedule.frequency, schedule.frequency
                )
                what = f"Scheduled {freq_label} maintenance"
            alert = Alert(
                type="maintenance_due",
                severity="warning",
                title=schedule_alert_title(schedule),
                message=f"{what} for {entity_info} is overdue (due {schedule.next_due.isoformat()}).",
                entity_type=schedule.entity_type,
                entity_id=schedule.entity_id,
            )
            db.add(alert)

    db.commit()
    logger.info("Maintenance schedule check complete: %d overdue schedules found", len(overdue))


def _run_scheduled_sync():
    """Execute a sync inside a fresh DB session (called by APScheduler)."""
    db = SessionLocal()
    try:
        # Check if sync is configured
        token_setting = db.query(Setting).filter(Setting.key == "skydio_api_token").first()
        if not token_setting or not token_setting.value:
            logger.debug("Scheduled sync skipped: no API token configured")
            return

        logger.info("Starting scheduled Skydio sync")
        with sync_guard():
            result = SyncManager.sync_all("skydio", db)
        logger.info(
            "Scheduled sync complete: %d vehicles, %d new flights, %d errors",
            result.vehicles_synced, result.flights_new, len(result.errors),
        )
        if result.errors:
            for err in result.errors:
                logger.warning("Sync error: %s", err)
    except SyncBusy:
        logger.info("Scheduled sync skipped: another sync is running")
    except Exception:
        logger.exception("Scheduled sync failed")
    finally:
        db.close()


def _run_maintenance_alerts():
    """Raise alerts for overdue maintenance (scheduled daily). Its own job, not
    a step of the sync, so alerts do not depend on a sync being configured."""
    db = SessionLocal()
    try:
        check_maintenance_schedules(db)
    except Exception:
        logger.exception("Maintenance alert check failed")
    finally:
        db.close()


def _requirements_step(name: str, step, default):
    """Run one step of the daily requirements job in its own session; a
    failure is logged and gives ``default``, so the next step still runs."""
    db = SessionLocal()
    try:
        return step(db)
    except Exception:
        logger.exception("Flight requirements daily job: %s failed", name)
        return default
    finally:
        db.close()


def _run_requirements_daily():
    """Save the requirement periods due today, email the misses saved
    recently and not yet announced, record rolling lapses and email the recent
    open ones not yet announced, then send the reminders due (scheduled daily)."""
    from app.models.flight_requirement import FlightRequirementResult
    from app.services import requirement_lapses, requirement_notify, requirement_results
    from app.services.requirement_eval import MISSED

    def close(db):
        return len(requirement_results.close_due_periods(db, local_today(db)))

    def remind(db):
        with requirement_notify.notice_run(db, "Flight requirement reminders"):
            return requirement_notify.send_due_reminders(db, local_today(db))

    def missed(db):
        since = datetime.now(timezone.utc) - timedelta(days=MISS_SWEEP_DAYS)
        rows = db.query(FlightRequirementResult).filter(
            FlightRequirementResult.status == MISSED, FlightRequirementResult.saved_at >= since,
        ).order_by(FlightRequirementResult.id).all()
        if not rows:
            return 0
        with requirement_notify.notice_run(db, "Flight requirement miss emails"):
            return requirement_notify.notify_missed(db, rows)

    def record_lapses(db):
        return len(requirement_lapses.sync_lapses(db, local_today(db))[0])

    def lapsed(db):
        since = local_today(db) - timedelta(days=MISS_SWEEP_DAYS)
        rows = [row for row, _name in requirement_lapses.open_lapses(db) if row.lapsed_on >= since]
        if not rows:
            return 0
        with requirement_notify.notice_run(db, "Flight requirement lapse emails"):
            return requirement_notify.notify_lapsed(db, rows)

    saved = _requirements_step("saving periods", close, 0)
    miss_emails = _requirements_step("miss emails", missed, 0)
    opened = _requirements_step("recording lapses", record_lapses, 0)
    lapse_emails = _requirements_step("lapse emails", lapsed, 0)
    reminders = _requirements_step("reminders", remind, 0)
    logger.info("Flight requirements daily job: %d results saved, %d miss emails, %d lapses opened, "
                "%d lapse emails, %d reminders", saved, miss_emails, opened, lapse_emails, reminders)


def _run_track_fill():
    """Fill distance, landing location and landing time from telemetry for
    flights still missing them (scheduled daily, and once after an upgrade)."""
    from app.services import flight_track
    try:
        result = flight_track.fill_missing()
        if result is not None:
            logger.info("Track fill: %d flights checked, %d filled, %d addresses found",
                        result["checked"], result["filled"], result["geocoded"])
    except Exception:
        logger.exception("Track fill failed")


def run_session_prune():
    """Delete sessions past their end or their idle limit, and sign-in
    bookkeeping that has run out: counted attempts, old address blocks, codes,
    trusted devices and links (scheduled hourly). Resolved per call, so a
    test's engine is used."""
    from app import database
    from app.services import email_codes, ip_blocks, password_reset, rate_limits, trusted_devices
    from app.services.sessions import prune_sessions
    from app.services.sign_in_policy import prune_throttle
    db = database.SessionLocal()
    try:
        ended = prune_sessions(db)
        if ended:
            logger.info("Removed %d ended sessions", ended)
        for prune in (prune_throttle, ip_blocks.prune_blocks, rate_limits.prune, email_codes.prune,
                      trusted_devices.prune, password_reset.prune_links):
            prune(db)
    except Exception:
        logger.exception("Session prune failed")
    finally:
        db.close()


def _track_fill_job_kwargs() -> dict:
    """Daily, and also a few minutes after boot until a full pass has finished
    once, so existing flights are filled without waiting a day."""
    from app.services.flight_track import backfill_done
    try:
        db = SessionLocal()
    except Exception:
        return {}
    try:
        if not backfill_done(db):
            return {"next_run_time": datetime.now() + timedelta(minutes=4)}
    except Exception:
        logger.exception("Could not check whether the track fill has run")
    finally:
        db.close()
    return {}


def _run_scheduled_telemetry_sync():
    """Fetch telemetry for a batch of flights missing it (scheduled).

    Returns before building Skydio credentials when no flight is missing
    telemetry, so a caught-up fleet never triggers an API call.
    """
    db = SessionLocal()
    try:
        token_setting = db.query(Setting).filter(Setting.key == "skydio_api_token").first()
        if not token_setting or not token_setting.value:
            logger.debug("Scheduled telemetry sync skipped: no API token configured")
            return

        from app.models.flight import Flight
        missing = db.query(Flight).filter(
            Flight.telemetry_synced.is_(False),
            Flight.external_id.isnot(None),
        ).count()
        if missing == 0:
            logger.debug("Scheduled telemetry sync: no telemetry missing, skipping")
            return

        with sync_guard():
            synced = SyncManager.batch_sync_telemetry(db, limit=10)
        logger.info("Scheduled telemetry sync: fetched telemetry for %d flights (%d were missing)",
                    synced, missing)
    except SyncBusy:
        logger.info("Scheduled telemetry sync skipped: another sync is running")
    except Exception:
        logger.exception("Scheduled telemetry sync failed")
    finally:
        db.close()


def _is_pref_due_now(pref, now, current_hour, db) -> bool:
    """Check if a notification preference is due to send right now."""
    from datetime import datetime, date as date_type, timezone

    pref_hour = pref.send_time.split(":")[0] if pref.send_time else "07"
    if pref_hour != current_hour:
        return False

    # sent_at is stored in UTC; local midnight has to be too, or a digest sent
    # yesterday evening reads as sent today and today's is skipped.
    today_start = (datetime.combine(date_type.today(), datetime.min.time())
                   .astimezone(timezone.utc).replace(tzinfo=None))
    already_sent = db.query(NotificationLog).filter(
        NotificationLog.user_id == pref.user_id,
        NotificationLog.sent_at >= today_start,
        NotificationLog.status == "sent",
    ).first()
    if already_sent:
        return False

    if pref.frequency == "weekly" and pref.send_day is not None:
        if now.weekday() != pref.send_day:
            return False

    return True


def _send_user_digest(pref, db):
    """Build and send a digest email for a single user preference."""
    import json
    from app.models.user import User
    from app.services.email_digest import build_digest, digest_address, render_digest_html, send_email

    user = db.query(User).filter(User.id == pref.user_id).first()
    if not user:
        return

    to_email = digest_address(db, user, pref)
    if not to_email:
        return

    digest = build_digest(db, user)
    if not digest:
        db.add(NotificationLog(
            user_id=user.id, subject="Daily Digest", status="skipped",
            error_message="No actionable items", item_count=0,
        ))
        db.commit()
        return

    org_setting = db.query(Setting).filter(Setting.key == "org_name").first()
    org_name = org_setting.value if org_setting else APP_TITLE
    html = render_digest_html(digest, user, org_name)
    subject = f"{org_name} — Daily Digest"

    success = send_email(to_email, subject, html, db)
    item_count = sum(len(v) if isinstance(v, list) else 0 for v in digest.values())

    db.add(NotificationLog(
        user_id=user.id, subject=subject,
        status="sent" if success else "failed",
        error_message=None if success else "SMTP send failed",
        categories_included=json.dumps(list(digest.keys())),
        item_count=item_count,
    ))
    db.commit()
    logger.info("Digest %s for user %s (%s)", "sent" if success else "failed", user.display_name, to_email)


def _run_digest_job():
    """Check for users due for a digest email and send them."""
    from datetime import datetime
    from app.models.notification_preference import NotificationPreference
    from app.models.user import User

    db = SessionLocal()
    try:
        smtp_enabled = db.query(Setting).filter(Setting.key == "smtp_enabled").first()
        if not smtp_enabled or smtp_enabled.value != "true":
            return

        now = datetime.now()
        current_hour = now.strftime("%H")

        # Deactivated users keep their preferences but get no digest.
        prefs = db.query(NotificationPreference).join(
            User, User.id == NotificationPreference.user_id
        ).filter(
            User.is_active.is_(True),
            NotificationPreference.enabled == True,
            NotificationPreference.frequency != "off",
        ).all()

        due = [pref for pref in prefs if _is_pref_due_now(pref, now, current_hour, db)]
        if not due:
            return
        with machine_run(db, "digest", "notification_log", details="Scheduled email digests"):
            for pref in due:
                _send_user_digest(pref, db)
        db.commit()

    except Exception:
        logger.exception("Digest job failed")
    finally:
        db.close()


def _get_sync_interval_minutes() -> int | None:
    """Read the sync interval from the database settings."""
    db = SessionLocal()
    try:
        setting = db.query(Setting).filter(Setting.key == "sync_interval").first()
        if setting and setting.value:
            try:
                minutes = int(setting.value)
                if minutes > 0:
                    return minutes
            except ValueError:
                logger.warning("Invalid sync_interval setting: %s", setting.value)
        return None
    except Exception:
        return None
    finally:
        db.close()


def _get_telemetry_sync_interval_minutes() -> int | None:
    """Read the telemetry sync interval from the database settings."""
    db = SessionLocal()
    try:
        setting = db.query(Setting).filter(Setting.key == "telemetry_sync_interval").first()
        if setting and setting.value:
            try:
                minutes = int(setting.value)
                if minutes > 0:
                    return minutes
            except ValueError:
                logger.warning("Invalid telemetry_sync_interval setting: %s", setting.value)
        return None
    except Exception:
        return None
    finally:
        db.close()


def _first_sync_run_time(interval_minutes: int):
    """When the first scheduled sync should fire, from the last sync timestamp.
    Overdue -> 2 minutes out (let the app finish starting); otherwise the due
    time. None if it cannot be determined, so the trigger's default applies."""
    from datetime import datetime, timezone, timedelta
    try:
        db = SessionLocal()
    except Exception:
        return None
    try:
        last_ts = db.query(Setting).filter(Setting.key == "last_sync_timestamp").first()
        if not (last_ts and last_ts.value):
            return None
        last_sync = datetime.fromisoformat(last_ts.value)
        due_at = last_sync + timedelta(minutes=interval_minutes)
        now = datetime.now(timezone.utc)
        if due_at <= now:
            logger.info("Sync is overdue (last: %s), scheduling first run in 2 minutes", last_ts.value)
            return now + timedelta(minutes=2)
        logger.info("Next sync due at %s (%d minutes from now)", due_at.isoformat(), (due_at - now).total_seconds() / 60)
        return due_at
    except Exception:
        return None
    finally:
        db.close()


def start_scheduler():
    """Start the background scheduler if a sync interval is configured."""
    global _scheduler

    if _scheduler is not None:
        logger.debug("Scheduler already running")
        return

    # Import skydio provider to ensure it's registered
    try:
        import app.integrations.skydio  # noqa: F401
    except ImportError:
        logger.warning("Skydio integration not available")

    interval_minutes = _get_sync_interval_minutes()

    _scheduler = BackgroundScheduler()
    _scheduler.start()

    _scheduler.add_job(
        _run_maintenance_alerts,
        trigger=CronTrigger(hour=MAINTENANCE_ALERT_HOUR, minute=0),
        id=MAINTENANCE_ALERT_JOB_ID,
        replace_existing=True,
        max_instances=1,
        # Also shortly after boot, so a restart does not wait until tomorrow.
        next_run_time=datetime.now() + timedelta(minutes=2),
    )

    _scheduler.add_job(
        _run_requirements_daily,
        trigger=CronTrigger(hour=MAINTENANCE_ALERT_HOUR, minute=0),
        id=REQUIREMENTS_DAILY_JOB_ID,
        replace_existing=True,
        max_instances=1,
        # Also shortly after boot; each email goes out once, so a rerun is safe.
        next_run_time=datetime.now() + timedelta(minutes=3),
    )

    _scheduler.add_job(
        _run_track_fill,
        trigger=CronTrigger(hour=MAINTENANCE_ALERT_HOUR - 2, minute=30),
        id=TRACK_FILL_JOB_ID,
        replace_existing=True,
        max_instances=1,
        **_track_fill_job_kwargs(),
    )

    _scheduler.add_job(
        run_session_prune,
        trigger=IntervalTrigger(hours=1),
        id=SESSION_PRUNE_JOB_ID,
        replace_existing=True,
        max_instances=1,
    )

    if interval_minutes:
        next_run = _first_sync_run_time(interval_minutes)
        _scheduler.add_job(
            _run_scheduled_sync,
            trigger=IntervalTrigger(minutes=interval_minutes),
            id=SYNC_JOB_ID,
            replace_existing=True,
            max_instances=1,
            next_run_time=next_run,
        )
        logger.info("Sync scheduler started with %d minute interval", interval_minutes)
    else:
        logger.info("Sync scheduler started (no interval configured, waiting for manual trigger)")

    telemetry_interval = _get_telemetry_sync_interval_minutes()
    if telemetry_interval:
        _scheduler.add_job(
            _run_scheduled_telemetry_sync,
            trigger=IntervalTrigger(minutes=telemetry_interval),
            id=TELEMETRY_SYNC_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Telemetry sync scheduler started with %d minute interval", telemetry_interval)
    else:
        logger.info("Telemetry sync scheduler idle (no interval configured)")

    # Always run digest check every 30 minutes
    _scheduler.add_job(
        _run_digest_job,
        trigger=IntervalTrigger(minutes=10),
        id=DIGEST_JOB_ID,
        replace_existing=True,
        max_instances=1,
    )
    logger.info("Email digest scheduler started (checks every 10 minutes)")

    # Daily full-backup job (DB + uploads), unless explicitly disabled.
    from app.services.backup_jobs import (
        get_backup_enabled, get_backup_hour, run_catch_up_backup, run_scheduled_backup,
    )
    db = SessionLocal()
    try:
        backup_enabled = get_backup_enabled(db)
        backup_hour = get_backup_hour(db)
    finally:
        db.close()

    if backup_enabled:
        _scheduler.add_job(
            run_scheduled_backup,
            trigger=CronTrigger(hour=backup_hour, minute=0),
            id=BACKUP_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Daily backup scheduler started (runs at %02d:00)", backup_hour)
        # A few minutes after boot, not during it: startup stays quick, and a
        # container that was down at backup time still gets its daily backup.
        _scheduler.add_job(
            run_catch_up_backup,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(minutes=5)),
            id="catch_up_backup",
            replace_existing=True,
        )
    else:
        logger.info("Daily backup disabled by setting (backup_enabled=false)")


def scheduler_running() -> bool:
    """Whether the background scheduler is up (for the health check)."""
    return _scheduler is not None and _scheduler.running


def stop_scheduler():
    """Shut down the background scheduler."""
    global _scheduler

    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("Sync scheduler stopped")


def reschedule_sync(interval_minutes: int | None):
    """Update the sync schedule (call after settings change)."""
    global _scheduler

    if _scheduler is None:
        return

    # Remove existing job if present
    try:
        _scheduler.remove_job(SYNC_JOB_ID)
    except Exception:
        pass

    if interval_minutes and interval_minutes > 0:
        _scheduler.add_job(
            _run_scheduled_sync,
            trigger=IntervalTrigger(minutes=interval_minutes),
            id=SYNC_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Sync rescheduled to every %d minutes", interval_minutes)
    else:
        logger.info("Sync schedule removed (no interval)")


def reschedule_telemetry_sync(interval_minutes: int | None):
    """Update the telemetry sync schedule (call after settings change)."""
    global _scheduler

    if _scheduler is None:
        return

    try:
        _scheduler.remove_job(TELEMETRY_SYNC_JOB_ID)
    except Exception:
        pass

    if interval_minutes and interval_minutes > 0:
        _scheduler.add_job(
            _run_scheduled_telemetry_sync,
            trigger=IntervalTrigger(minutes=interval_minutes),
            id=TELEMETRY_SYNC_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Telemetry sync rescheduled to every %d minutes", interval_minutes)
    else:
        logger.info("Telemetry sync schedule removed (no interval)")
