"""Scheduled full-backup job and settings helpers.

Writes a full backup ZIP (DB + uploads), encrypted with age to the backup
public key set in Settings, to DATA_DIR/backups/app/ on a daily cron. With no
key set it refuses to run and raises an admin alert: there are no unencrypted
backups. It rotates old files keeping the newest `backup_retention`, and records the
last-run time and result as Settings rows. Exceptions are caught and logged so
a failed backup never crashes the scheduler.
"""

import glob
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from app.config import settings as app_settings
from app.database import SessionLocal
from app.models.setting import Setting
from app.models.alert import Alert
from app.routers.backup import write_backup_archive
from app.services.age_crypto import encrypting_to
from app.services.audit import log_action
from app.services.sync_lock import restore_active

logger = logging.getLogger(__name__)

# Stored for the Settings page when a scheduled backup fails; the detail is logged.
BACKUP_FAILED = "The backup failed. Details are in the server log."

# Defaults applied when the corresponding Settings row is absent.
DEFAULT_BACKUP_ENABLED = "true"
DEFAULT_BACKUP_RETENTION = 7
DEFAULT_BACKUP_HOUR = 3

BACKUP_FILE_PREFIX = "dum-backup-"
BACKUP_FILE_GLOB = BACKUP_FILE_PREFIX + "*.zip.age"

# The age public key backups are encrypted to. The secret key stays off the server.
BACKUP_KEY_SETTING = "backup_public_key"
NO_BACKUP_KEY = ("No backup public key is set, so the backup did not run. "
                 "Set one in Settings, General, Backup & Restore.")
BACKUP_KEY_ALERT = "backup_key_missing"

# A backup older than this at startup means the daily run was missed (the
# container was down at backup time), so one runs shortly after boot.
CATCH_UP_AFTER = timedelta(hours=26)


def backup_dir() -> str:
    """Absolute path to the app-backup directory under DATA_DIR."""
    return os.path.join(str(app_settings.DATA_DIR), "backups", "app")


def _get_setting(db, key: str) -> str | None:
    row = db.query(Setting).filter(Setting.key == key).first()
    return row.value if row else None


def get_backup_enabled(db) -> bool:
    val = _get_setting(db, "backup_enabled")
    if val is None:
        return DEFAULT_BACKUP_ENABLED != "false"
    return val != "false"


def get_backup_retention(db) -> int:
    val = _get_setting(db, "backup_retention")
    if val:
        try:
            n = int(val)
            if n > 0:
                return n
        except ValueError:
            logger.warning("Invalid backup_retention setting: %s", val)
    return DEFAULT_BACKUP_RETENTION


def get_backup_hour(db) -> int:
    val = _get_setting(db, "backup_hour")
    if val is not None and val != "":
        try:
            h = int(val)
            if 0 <= h <= 23:
                return h
        except ValueError:
            logger.warning("Invalid backup_hour setting: %s", val)
    return DEFAULT_BACKUP_HOUR


def get_backup_public_key(db) -> str:
    return (_get_setting(db, BACKUP_KEY_SETTING) or "").strip()


def _raise_key_alert(db) -> None:
    """One open alert while scheduled backups are refused for want of a key."""
    if db.query(Alert).filter(Alert.type == BACKUP_KEY_ALERT, Alert.is_dismissed.is_(False)).first():
        return
    db.add(Alert(type=BACKUP_KEY_ALERT, severity="critical", title="Scheduled backups are not running",
                 message=NO_BACKUP_KEY))


def _clear_key_alert(db) -> None:
    for alert in db.query(Alert).filter(Alert.type == BACKUP_KEY_ALERT, Alert.is_dismissed.is_(False)).all():
        alert.is_dismissed = True


def _set_setting(db, key: str, value: str) -> None:
    row = db.query(Setting).filter(Setting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


def _rotate(directory: str, retention: int) -> None:
    """Keep the newest `retention` backup files, delete older ones."""
    files = sorted(
        glob.glob(os.path.join(directory, BACKUP_FILE_GLOB)),
        key=os.path.getmtime,
        reverse=True,
    )
    for old in files[retention:]:
        try:
            os.remove(old)
            logger.info("Rotated out old backup: %s", os.path.basename(old))
        except OSError as exc:
            logger.warning("Could not delete old backup %s: %s", old, exc)


def _record_result(db, now_iso: str, result: dict, details: str) -> None:
    """Save the outcome. Status settings alone would leave no entry, and a backup
    is worth one whether it worked or not."""
    _set_setting(db, "last_backup_at", now_iso)
    _set_setting(db, "last_backup_result", json.dumps(result))
    log_action(db, None, None, "backup", "system", details=details)
    db.commit()


def run_scheduled_backup() -> None:
    """Build a full backup, write it to disk, rotate, and record the result.

    Any failure is caught and logged, and a failure result is still recorded so
    the scheduler never crashes on a bad backup run.
    """
    if restore_active.is_set():
        logger.warning("Scheduled backup skipped: a restore is in progress")
        return

    db = SessionLocal()
    partial = None
    try:
        recipient = get_backup_public_key(db)
        if not recipient:
            logger.error("Scheduled backup refused: no backup public key is set")
            now_iso = datetime.now(timezone.utc).isoformat()
            _raise_key_alert(db)
            _record_result(db, now_iso, {"at": now_iso, "ok": False, "error": NO_BACKUP_KEY},
                           "Scheduled backup refused: no backup public key")
            return

        directory = backup_dir()
        os.makedirs(directory, exist_ok=True)
        retention = get_backup_retention(db)

        ts = datetime.now()
        filename = f"{BACKUP_FILE_PREFIX}{ts.strftime('%Y%m%d-%H%M%S')}.zip.age"
        path = os.path.join(directory, filename)
        # Written under a name rotation ignores, then renamed: a run cut short
        # leaves a .part file, never a truncated ZIP that counts as a backup
        # and pushes a good one out of the rotation.
        partial = path + ".part"

        # Streamed through age straight to disk, so memory stays flat.
        with open(partial, "wb") as out:
            with encrypting_to(recipient, out) as encrypted:
                write_backup_archive(db, encrypted, include_telemetry=True)
        size = os.path.getsize(partial)
        os.replace(partial, path)
        partial = None

        _rotate(directory, retention)

        _clear_key_alert(db)
        now_iso = datetime.now(timezone.utc).isoformat()
        result = {"at": now_iso, "file": filename, "bytes": size, "ok": True}
        _record_result(db, now_iso, result, f"Scheduled backup {filename}")
        logger.info("Scheduled backup complete: %s (%d bytes)", filename, size)
    except Exception:
        logger.exception("Scheduled backup failed")
        if partial and os.path.exists(partial):
            os.remove(partial)
        try:
            db.rollback()
            now_iso = datetime.now(timezone.utc).isoformat()
            result = {"at": now_iso, "ok": False, "error": BACKUP_FAILED}
            _record_result(db, now_iso, result, "Scheduled backup failed")
        except Exception:
            logger.exception("Could not record backup failure result")
    finally:
        db.close()


def run_catch_up_backup() -> None:
    """Run the backup now if backups are on and the last one is stale, for a
    container that was down when the daily job was due."""
    db = SessionLocal()
    try:
        if not get_backup_enabled(db):
            return
        last = _get_setting(db, "last_backup_at")
    finally:
        db.close()
    try:
        last_at = datetime.fromisoformat(last) if last else None
    except ValueError:
        last_at = None
    if last_at and datetime.now(timezone.utc) - last_at < CATCH_UP_AFTER:
        return
    logger.info("Last backup %s; running a catch-up backup", last or "never")
    run_scheduled_backup()
