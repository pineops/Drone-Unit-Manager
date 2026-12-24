"""Full backup export and import for Drone Unit Manager.

Export creates a ZIP with manifest, JSON database dump, and uploaded files,
encrypted with age to the backup public key set in Settings. A backup holds
everything: password hashes, API tokens and secret settings (still encrypted
under SECRETS_KEY) included, so a restored install signs in as before. Import
takes the encrypted file and the age secret key in the same request, writes a
snapshot of the current data first, then replaces it. Onto a fresh install it
takes the install token; onto a live install, an admin and a typed confirmation.
"""

import hashlib
import hmac
import json
import logging
import os
import queue
import secrets
import sqlite3
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile
from sqlalchemy import func, inspect as sa_inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.types import Date, DateTime, Time

from app.config import settings as app_settings
from app.constants import APP_VERSION, SECRET_KEYS
from app import database


def _telemetry_session():
    """The telemetry sessionmaker, resolved when called.

    Imported by name it binds at import time, which the test suite's
    per-test engines cannot rebind -- so the telemetry half of a backup
    could not be exercised by a test at all.
    """
    return database.TelemetrySessionLocal()
from app.deps import DBSession, AdminUser
from app.services import api_tokens, permissions
from app.services import age_crypto
from app.services import local_time, restore_snapshot
from app.services import secrets as secrets_service
from app.services.audit_capture import ACTOR_KEY, set_actor
from app.services.sync_lock import restoring, sync_guard_http
from app.models.user import User, email_key
from app.models.user_session import UserSession
from app.models.sign_in import (
    AuthThrottle, EmailChange, EmailCode, IpBlock, PasswordReset, RateLimit, SignInLink, TrustedAddress,
    TrustedDevice,
)
from app.models.pilot import Pilot
from app.models.vehicle import Vehicle
from app.models.flight import Flight, FlightPurpose
from app.models.battery import Battery
from app.models.battery_reading import BatteryReading
from app.models.controller import Controller
from app.models.other_equipment import OtherEquipment
from app.models.api_token import ApiToken
from app.models.role_permission import RolePermission
from app.models.sensor import SensorPackage
from app.models.attachment import Attachment
from app.models.dock import Dock
from app.models.certification import CertificationType, PilotCertification, PilotEquipmentQual
from app.models.maintenance import MaintenanceRecord
from app.models.maintenance_schedule import MaintenanceSchedule
from app.models.document import Document
from app.models.media import MediaFile
from app.models.alert import Alert
from app.models.report import SavedReport
from app.models.setting import Setting
from app.models.mission_log import MissionLog
from app.models.mission_log_pilot import MissionLogPilot
from app.models.training_log import TrainingLog
from app.models.training_log_pilot import TrainingLogPilot
from app.models.vehicle_registration import VehicleRegistration
from app.models.operating_authority import OperatingAuthority
from app.models.photo import Photo, PhotoPilot, PhotoFlight, PhotoIncident
from app.models.calendar_event import CalendarEvent
from app.models.folder import Folder
from app.models.audit_log import APPEND_ONLY_TRIGGERS, DROP_APPEND_ONLY_TRIGGERS, AuditLog
from app.models.incident import Incident
from app.models.flight_approval import FlightPlan
from app.models.flight_requirement import (
    FlightRequirement, FlightRequirementExcusal, FlightRequirementLapse, FlightRequirementModel,
    FlightRequirementNotice, FlightRequirementPilot, FlightRequirementPurpose, FlightRequirementResult,
    FlightRequirementTemplate,
)
from app.models.equipment_checkout import EquipmentCheckout
from app.models.checklist import ChecklistTemplate, ChecklistCompletion
from app.models.component import Component
from app.models.notification_preference import NotificationPreference
from app.models.notification_log import NotificationLog
from app.models.telemetry import TelemetryPoint
from app.responses import responses

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])

# Component filenames inside a DUM backup ZIP.
MANIFEST_FILE = "manifest.json"
DATABASE_FILE = "database.json"
TELEMETRY_FILE = "telemetry.json"

# Caps on what an imported archive may declare (zip-bomb and resource guards).
# Far above a real backup: a unit's database dump runs to megabytes, and the
# largest telemetry seen in a real backup was 2.5 GB.
MAX_BACKUP_ENTRIES = 500_000
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_DATABASE_BYTES = 1024 * 1024 * 1024
MAX_TELEMETRY_BYTES = 32 * 1024 * 1024 * 1024

# Per-entry decompressed size cap for extracted uploads. Guards against a
# zip-bomb entry whose declared (and actual) uncompressed size is huge.
MAX_UPLOAD_ENTRY_BYTES = 200 * 1024 * 1024  # 200 MB

# Tables a backup leaves out on purpose. A session is a live sign-in, not
# data: a restore ends them all instead. The sign-in bookkeeping (counts,
# blocks, codes, trusted devices, links) is short-lived and partly secret; a
# restore clears it too. Trusted addresses are configuration and are kept.
NOT_EXPORTED = frozenset({
    "sessions", "auth_throttle", "ip_blocks", "email_codes", "trusted_devices", "email_changes",
    "password_resets", "sign_in_links", "rate_limits",
})

# Tables in FK-dependency order (parents before children)
EXPORT_ORDER = [
    # Tier 1: No foreign keys
    ("settings", Setting),
    ("folders", Folder),
    ("flight_purposes", FlightPurpose),
    ("certification_types", CertificationType),
    ("operating_authorities", OperatingAuthority),
    ("role_permissions", RolePermission),
    # Tier 2: Base entities
    ("pilots", Pilot),
    ("users", User),
    ("flight_requirements", FlightRequirement),
    ("flight_requirement_templates", FlightRequirementTemplate),
    ("flight_requirement_models", FlightRequirementModel),
    ("flight_requirement_purposes", FlightRequirementPurpose),
    ("flight_requirement_pilots", FlightRequirementPilot),
    ("flight_requirement_results", FlightRequirementResult),
    ("flight_requirement_notices", FlightRequirementNotice),
    ("flight_requirement_lapses", FlightRequirementLapse),
    ("flight_requirement_excusals", FlightRequirementExcusal),
    ("vehicles", Vehicle),
    ("batteries", Battery),
    ("controllers", Controller),
    ("sensor_packages", SensorPackage),
    ("attachments", Attachment),
    ("docks", Dock),
    ("other_equipment", OtherEquipment),
    # Tier 3: FK to base entities
    ("api_tokens", ApiToken),
    ("trusted_addresses", TrustedAddress),
    ("pilot_certifications", PilotCertification),
    ("pilot_equipment_quals", PilotEquipmentQual),
    ("vehicle_registrations", VehicleRegistration),
    ("components", Component),
    # Tier 4: FK to pilots/vehicles
    ("flights", Flight),
    ("flight_plans", FlightPlan),
    ("mission_logs", MissionLog),
    ("training_logs", TrainingLog),
    ("calendar_events", CalendarEvent),
    # Tier 5: FK to flights/logs
    ("checklist_templates", ChecklistTemplate),
    ("checklist_completions", ChecklistCompletion),
    ("documents", Document),
    ("photos", Photo),
    ("photo_pilots", PhotoPilot),
    ("media_files", MediaFile),
    # Tier 6: FK to entities/flights
    ("maintenance_records", MaintenanceRecord),
    ("maintenance_schedules", MaintenanceSchedule),
    ("incidents", Incident),
    ("alerts", Alert),
    ("equipment_checkouts", EquipmentCheckout),
    ("photo_flights", PhotoFlight),
    ("photo_incidents", PhotoIncident),
    # Tier 7: FK to logs
    ("mission_log_pilots", MissionLogPilot),
    ("training_log_pilots", TrainingLogPilot),
    # Tier 8: FK to users/batteries
    ("notification_preferences", NotificationPreference),
    ("notification_logs", NotificationLog),
    ("audit_logs", AuditLog),
    ("saved_reports", SavedReport),
    ("battery_readings", BatteryReading),
]


def _serialize_database(db: Session) -> tuple[dict, dict]:
    """Serialize every main table to ``{table_name: rows}``.

    Nothing is redacted: user password hashes, API token rows and the secret
    settings (SECRET_KEYS) are written as stored, so a restore brings back
    working logins, tokens and integrations. Returns ``(database, row_counts)``.
    """
    database = {}
    counts = {}
    for table_name, model_class in EXPORT_ORDER:
        rows = _serialize_table(db, model_class)
        database[table_name] = rows
        counts[table_name] = len(rows)
        logger.info("  Exported %s: %d rows", table_name, len(rows))
    return database, counts


def build_backup_archive(db: Session, include_telemetry: bool = False) -> tuple[tempfile.SpooledTemporaryFile, dict]:
    """Build a full, unencrypted backup ZIP into a SpooledTemporaryFile and
    return it seeked to position 0, along with the manifest. For tests and
    tools: every backup the app writes goes through age.
    """
    spooled = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
    manifest = write_backup_archive(db, spooled, include_telemetry)
    spooled.seek(0)
    return spooled, manifest


def write_backup_archive(db: Session, out, include_telemetry: bool = False, progress=None) -> dict:
    """Write a full backup ZIP to the file object ``out`` and return the manifest.

    ``progress``, when given, is called with a dict naming the step
    (database, telemetry, files) and, for the last two, ``done`` of ``total``.

    The ZIP contains manifest.json, database.json, optionally telemetry.json,
    and every uploaded file under 'uploads/...'. ``out`` need not be seekable:
    zipfile then writes each entry's sizes after its data, so the archive can
    be sent while it is being built. This is the reusable core shared by the
    download endpoint and the scheduled backup job.
    """
    report = progress or (lambda _state: None)
    report({"step": "database"})
    database, table_counts = _serialize_database(db)
    manifest = {
        "app_version": APP_VERSION,
        "export_date": datetime.now().isoformat(),
        "include_telemetry": include_telemetry,
        "tables": table_counts,
    }

    # Telemetry is counted here and streamed into the archive below. It is the
    # one table big enough that holding it is the difference between a slow
    # export and an unusable host.
    telemetry_count = 0
    if include_telemetry:
        tel_db = _telemetry_session()
        try:
            telemetry_count = tel_db.query(func.count(TelemetryPoint.id)).scalar() or 0
        finally:
            tel_db.close()
        manifest["tables"]["telemetry_points"] = telemetry_count

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST_FILE, json.dumps(manifest, cls=_BackupEncoder, indent=2))
        zf.writestr(DATABASE_FILE, json.dumps(database, cls=_BackupEncoder))

        if include_telemetry:
            _write_telemetry(zf, telemetry_count, report)

        # Add uploaded files
        upload_dir = str(app_settings.UPLOAD_DIR)
        files = []
        if os.path.exists(upload_dir):
            for dirpath, _, filenames in os.walk(upload_dir):
                files.extend(os.path.join(dirpath, fname) for fname in filenames)
        report({"step": "files", "done": 0, "total": len(files)})
        for done, full_path in enumerate(files, start=1):
            arc_name = "uploads/" + os.path.relpath(full_path, upload_dir).replace("\\", "/")
            zf.write(full_path, arc_name)
            report({"step": "files", "done": done, "total": len(files)})

    return manifest


# Chunks held between the archive builder and the response. Bounded, so a slow
# client slows the build instead of letting the archive pile up in memory.
EXPORT_QUEUE_CHUNKS = 64


class _ExportStopped(Exception):
    """The download went away; the builder stops."""


def _put_unless_stopped(q: queue.Queue, item, stopped: threading.Event) -> None:
    while True:
        if stopped.is_set():
            raise _ExportStopped()
        try:
            q.put(item, timeout=0.5)
            return
        except queue.Full:
            continue


class _QueueWriter:
    """Write end handed to zipfile: every write becomes a chunk on the queue.

    It has no tell() or seek(), so zipfile treats it as a stream.
    """

    def __init__(self, q: queue.Queue, stopped: threading.Event):
        self._q = q
        self._stopped = stopped

    def write(self, data) -> int:
        if data:
            _put_unless_stopped(self._q, bytes(data), self._stopped)
        return len(data)

    def flush(self) -> None:
        pass


def stream_backup_archive(include_telemetry: bool = False):
    """Yield a full backup ZIP chunk by chunk while it is being built.

    The archive is written on a worker thread (with its own session) into a
    bounded queue, and each chunk is yielded as soon as it exists, so the first
    bytes reach the browser at once rather than after minutes of telemetry. If
    the consumer stops early, the worker stops at its next write. A build error
    is raised here, which cuts the download short rather than ending it as if
    it were complete.
    """
    q: queue.Queue = queue.Queue(maxsize=EXPORT_QUEUE_CHUNKS)
    stopped = threading.Event()
    finished = object()

    def build():
        outcome = finished
        db = database.SessionLocal()   # call-time resolution, see import_backup
        try:
            write_backup_archive(db, _QueueWriter(q, stopped), include_telemetry)
            logger.info("Backup export complete")
        except _ExportStopped:
            logger.info("Backup export stopped: the download ended early")
            return
        except Exception as exc:
            logger.exception("Backup export failed")
            outcome = exc
        finally:
            db.close()
        try:
            _put_unless_stopped(q, outcome, stopped)
        except _ExportStopped:
            pass

    threading.Thread(target=build, name="backup-export", daemon=True).start()
    try:
        while True:
            item = q.get()
            if item is finished:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stopped.set()


class _BackupEncoder(json.JSONEncoder):
    """JSON encoder that handles datetime, date and time objects."""

    def default(self, obj):
        if isinstance(obj, (datetime, date, time)):
            return obj.isoformat()
        return super().default(obj)


def _get_columns(model_class):
    """Get column attribute names for a model."""
    return [c.key for c in sa_inspect(model_class).mapper.column_attrs]


# Rows fetched per round trip while streaming. Large enough that the query is
# not the bottleneck, small enough that a batch is nothing to hold.
TELEMETRY_BATCH = 5000


def _write_telemetry(zf: zipfile.ZipFile, expected: int, report=None) -> int:
    """Write telemetry_points into the archive one row at a time.

    This used to load every row into memory as ORM objects, convert them into a
    list of dicts, and then build the whole JSON document as one string before
    handing it to the zip -- three copies of the table at once. On an instance
    with eight million points that is several gigabytes, and a container with no
    memory limit takes the host down with it rather than just failing.

    Streaming keeps it to one batch. The JSON array is assembled by hand because
    json.dump would need the whole list.
    """
    columns = _get_columns(TelemetryPoint)
    written = 0
    report = report or (lambda _state: None)
    report({"step": "telemetry", "done": 0, "total": expected})
    tel_db = _telemetry_session()
    try:
        # force_zip64: writing to a stream means the size is not known when the
        # entry header is written, and zipfile refuses anything past 2 GiB
        # unless told in advance. A real instance passes that: the export this
        # was found on holds 2.47 GB of telemetry. writestr did not need it
        # because it had the finished bytes to measure.
        with zf.open(TELEMETRY_FILE, "w", force_zip64=True) as handle:
            handle.write(b"[")
            query = tel_db.query(TelemetryPoint).execution_options(stream_results=True)
            for row in query.yield_per(TELEMETRY_BATCH):
                if written:
                    handle.write(b",")
                record = {col: getattr(row, col) for col in columns}
                handle.write(json.dumps(record, cls=_BackupEncoder).encode("utf-8"))
                written += 1
                if written % TELEMETRY_BATCH == 0:
                    report({"step": "telemetry", "done": written, "total": expected})
                # Without this the session keeps every row it has seen, which is
                # the leak this function exists to remove.
                tel_db.expunge(row)
            handle.write(b"]")
        report({"step": "telemetry", "done": written, "total": expected})
    finally:
        tel_db.close()
    logger.info("  Exported telemetry_points: %d rows", written)
    if written != expected:
        logger.warning("telemetry row count changed during export: counted %d, wrote %d",
                       expected, written)
    return written


def _serialize_table(db: Session, model_class) -> list[dict]:
    """Serialize all rows of a table to a list of dicts."""
    columns = _get_columns(model_class)
    rows = db.query(model_class).all()
    result = []
    for row in rows:
        row_dict = {}
        for col in columns:
            val = getattr(row, col)
            if isinstance(val, (datetime, date, time)):
                val = val.isoformat()
            row_dict[col] = val
        result.append(row_dict)
    return result


def _get_column_types(model_class) -> dict:
    """Get a mapping of column name -> SQLAlchemy type for datetime parsing."""
    mapper = sa_inspect(model_class)
    types = {}
    for col_attr in mapper.mapper.column_attrs:
        col = col_attr.columns[0]
        # Look through a TypeDecorator (UTCDateTime) to the type it stores as.
        col_type = getattr(col.type, "impl", col.type)
        if isinstance(col_type, DateTime):
            types[col_attr.key] = "datetime"
        elif isinstance(col_type, Date):
            types[col_attr.key] = "date"
        elif isinstance(col_type, Time):
            types[col_attr.key] = "time"
    return types


# Columns renamed since older backups were written: table -> {old: new}.
LEGACY_COLUMN_RENAMES = {
    "batteries": {"purchase_date": "acquired_date"},
}


_PARSERS = {"datetime": datetime.fromisoformat, "date": date.fromisoformat, "time": time.fromisoformat}


def _parse_row(row: dict, col_types: dict, renames: dict) -> dict:
    """Parse one exported row for insert: apply any legacy column renames and
    revive ISO datetime/date/time strings. A malformed temporal value falls back to
    the raw string so one bad cell cannot abort a whole restore.

    Takes col_types and renames precomputed so a streaming caller resolves them
    once per table rather than per row.
    """
    if renames:
        row = {renames.get(k, k): v for k, v in row.items()}
    parsed = {}
    for key, val in row.items():
        kind = col_types.get(key)
        if val is None or kind is None:
            parsed[key] = val
            continue
        try:
            parsed[key] = _PARSERS[kind](val)
        except (ValueError, TypeError):
            parsed[key] = val
    return parsed


def _parse_rows(rows: list[dict], model_class) -> list[dict]:
    """Parse a batch of exported rows for model_class (see _parse_row)."""
    col_types = _get_column_types(model_class)
    renames = LEGACY_COLUMN_RENAMES.get(model_class.__tablename__, {})
    return [_parse_row(row, col_types, renames) for row in rows]


def _install_token_path() -> str:
    """Filesystem path of the install token used to gate backup import on a
    fresh install (when no admin user exists yet). Plain `.txt` extension so
    operators can open it in Notepad / TextEdit / cat without ceremony."""
    return os.path.join(str(app_settings.DATA_DIR), "install_token.txt")


def _legacy_install_token_path() -> str:
    """Pre-existing dot-prefixed name. Migrated to install_token.txt on init."""
    return os.path.join(str(app_settings.DATA_DIR), ".install_token")


def init_install_token() -> str | None:
    """Generate or surface the install token whenever the install has no usable
    login, logging it so an operator can read it from container logs.

    "No usable login" covers a genuine fresh install (no users) and a database
    restored from an older backup (users exist but every password hash is blank,
    since backups once left them out, so nobody can sign in). Both need the
    token: the first to import a backup, the second to reactivate an admin.
    Returns None (and issues nothing) once a real login exists. Called at
    startup and again after an import, since a restore of such a backup
    re-opens the no-usable-login state."""
    from app.routers.auth import _has_usable_login
    db = database.SessionLocal()   # call-time resolution, see import_backup
    try:
        if _has_usable_login(db):
            return None
    finally:
        db.close()

    path = _install_token_path()
    legacy = _legacy_install_token_path()

    # Migrate the old hidden-dot file to install_token.txt so existing installs
    # don't regenerate their token unexpectedly.
    if os.path.exists(legacy) and not os.path.exists(path):
        try:
            os.rename(legacy, path)
            logger.info("Migrated install token file: %s -> %s", legacy, path)
        except OSError as exc:
            logger.warning("Could not migrate legacy install token file: %s", exc)

    if os.path.exists(path):
        try:
            with open(path) as f:
                token = f.read().strip()
            if token:
                # Printed only when generated. Re-printing on every boot would
                # leave a usable admin-creation secret scattered through log
                # history; after the first boot the file is the place to read it.
                logger.info("Install token still pending (no usable login yet). Read it from %s", path)
                return token
        except OSError:
            pass

    token = secrets.token_hex(32)
    try:
        with open(path, "w") as f:
            f.write(token + "\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            # Some filesystems (mounted Windows volumes, certain NFS exports)
            # ignore chmod. The file is still readable to whoever has shell.
            pass
    except OSError as e:
        logger.warning("Could not write install token to %s: %s", path, e)
        return token

    banner = "=" * 72
    logger.info("\n%s\nDrone Unit Manager — install token (fresh install):\n  %s\nFile: %s\nUse the X-Install-Token header (or paste into the setup screen) to\nimport a backup before the first admin user is created.\n%s",
                banner, token, path, banner)
    return token


def verify_install_token(provided: str) -> bool:
    """Constant-time check of a provided install token against the token file.

    False when the file is missing, empty, or the value does not match, so the
    caller can fail closed. Used to gate both backup import and, after a restore
    that left no usable login, admin reactivation on the setup screen."""
    provided = (provided or "").strip()
    if not provided:
        return False
    path = _install_token_path()
    if not os.path.exists(path):
        return False
    try:
        with open(path) as f:
            stored = f.read().strip()
    except OSError:
        return False
    return bool(stored) and secrets.compare_digest(provided.encode(), stored.encode())


def retire_install_token() -> None:
    """Delete the install token file if present (idempotent). Called once a
    usable login exists, so the fresh-install/recovery back door is closed."""
    path = _install_token_path()
    try:
        if os.path.exists(path):
            os.remove(path)
            logger.info("Install token retired")
    except OSError as exc:
        logger.warning("Could not delete install token file: %s", exc)


def _verify_admin_or_install_token(request: Request, db: Session) -> str:
    """Authorize a backup import. Returns an audit-friendly principal string.

    - If any user exists, require an admin signed in with a session (API
      tokens are not accepted).
    - If no users exist (fresh install), require an X-Install-Token header
      matching the token file generated at startup.
    """
    if db.query(User).count() > 0:
        from app.routers.auth import user_from_session_cookie
        if not request.cookies.get(app_settings.session_cookie_name):
            raise HTTPException(401, "Admin authentication required to import a backup")
        user = user_from_session_cookie(request, db)
        if user.role != "admin":
            raise HTTPException(403, "Backup import requires an admin account")
        set_actor(db, user)
        return f"admin:{user.username}"
    # Fresh install path: install-token check
    provided = request.headers.get("X-Install-Token", "").strip()
    if not provided:
        raise HTTPException(401, "Install token required. Check container logs for X-Install-Token.")
    token_path = _install_token_path()
    if not os.path.exists(token_path):
        raise HTTPException(403, "No install token file on disk. Restart the container to regenerate.")
    try:
        with open(token_path) as f:
            stored = f.read().strip()
    except OSError as e:
        logger.warning("Could not read install token: %s", e)
        raise HTTPException(500, "Could not read the install token")
    if not secrets.compare_digest(provided.encode(), stored.encode()):
        raise HTTPException(403, "Invalid install token")
    return "install_token"


def _safe_zip_member_path(upload_dir: str, relative: str) -> str:
    """Compute and validate the destination path for a backup ZIP entry.
    Raises ValueError on any traversal attempt (absolute paths, .., or
    realpath landing outside upload_dir)."""
    parts = relative.replace("\\", "/").split("/")
    if os.path.isabs(relative) or any(p in ("..", "") for p in parts if p != parts[-1] or parts[-1] == ".."):
        raise ValueError(f"unsafe path: {relative!r}")
    dest = os.path.join(upload_dir, relative)
    real_dest = os.path.realpath(dest)
    real_root = os.path.realpath(upload_dir)
    if real_dest != real_root and not real_dest.startswith(real_root + os.sep):
        raise ValueError(f"escapes upload root: {relative!r}")
    return dest


def _restore_uploads(zf: zipfile.ZipFile, upload_dir: str) -> int:
    """Make upload_dir match the backup: extract every 'uploads/...' entry in
    the ZIP, then remove files under upload_dir that the backup does not name.
    Rejects entries that try to escape upload_dir via absolute paths, '..'
    segments, or symlinks. Runs inside _restore_archive, which import_backup
    keeps off the event loop."""
    files_restored = 0
    files_rejected = 0
    in_backup = set()
    upload_prefix = "uploads/"
    for name in zf.namelist():
        if not name.startswith(upload_prefix) or name.endswith("/"):
            continue
        relative = name[len(upload_prefix):]
        try:
            dest = _safe_zip_member_path(upload_dir, relative)
        except ValueError as exc:
            logger.warning("Refused backup entry %s: %s", name, exc)
            files_rejected += 1
            continue
        # Named by the backup, so kept on disk even if refused below.
        in_backup.add(os.path.realpath(dest))
        # Reject entries whose declared decompressed size exceeds the cap before
        # reading them into memory (zip-bomb guard).
        if zf.getinfo(name).file_size > MAX_UPLOAD_ENTRY_BYTES:
            logger.warning("Refused backup entry %s: decompressed size exceeds cap", name)
            files_rejected += 1
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(zf.read(name))
        files_restored += 1
    if files_rejected:
        logger.warning("Skipped %d unsafe backup entries", files_rejected)
    _remove_uploads_not_in(upload_dir, in_backup)
    return files_restored


def _remove_uploads_not_in(upload_dir: str, keep: set[str]) -> None:
    """Delete files under upload_dir whose real path is not in keep.

    Runs after extraction, so a failed restore never loses a file first. Only
    files are removed (a symlink is unlinked, never followed). Skipped entirely
    when upload_dir holds the data folder, where the databases live.
    """
    real_root = os.path.realpath(upload_dir)
    real_data = os.path.realpath(str(app_settings.DATA_DIR))
    if real_data == real_root or real_data.startswith(real_root + os.sep):
        logger.warning("Upload folder %s holds the data folder; stale uploads not removed", upload_dir)
        return
    removed = 0
    for dirpath, _, filenames in os.walk(upload_dir):
        for fname in filenames:
            path = os.path.join(dirpath, fname)
            if os.path.realpath(path) in keep:
                continue
            try:
                os.remove(path)
                removed += 1
            except OSError as exc:
                logger.warning("Could not remove stale upload %s: %s", path, exc)
    if removed:
        logger.info("Removed %d uploads not in the backup", removed)


def _export_recipient(db: Session) -> str:
    """The backup public key an export encrypts to, after checking one is set
    (409) and age is installed (500)."""
    from app.services.backup_jobs import get_backup_public_key
    recipient = get_backup_public_key(db)
    if not recipient:
        raise HTTPException(409, "Set the backup public key in Settings, General, Backup & Restore first. "
                                 "Backups are always encrypted.")
    try:
        age_crypto.age_command()
    except age_crypto.AgeError:
        logger.error("Backup export refused: %s", age_crypto.AGE_MISSING)
        raise HTTPException(500, "Backups cannot be encrypted on this server. Details are in the server log.")
    return recipient


class ExportJobRequest(BaseModel):
    """Options for an export job."""
    include_telemetry: bool = False


@router.post("/export-jobs", responses=responses(409, 500))
def start_export_job(data: ExportJobRequest, db: DBSession, admin: AdminUser):
    """Start a backup export in the background and return its job id at once.
    Poll /export-jobs/{id}, then download from /export-jobs/{id}/download."""
    from app.services import backup_export
    from app.services.audit import log_action
    recipient = _export_recipient(db)
    try:
        job_id = backup_export.start(recipient, data.include_telemetry)
    except backup_export.ExportRunning:
        raise HTTPException(409, "A backup export is already running. Wait for it to finish.")
    except backup_export.RestoreRunning:
        raise HTTPException(409, "A restore is in progress. Export a backup after it finishes.")
    logger.info("Backup export job started by user %s (include_telemetry=%s)",
                admin.display_name, data.include_telemetry)
    log_action(db, admin.id, admin.display_name, "export", "backup",
               details=f"include_telemetry={data.include_telemetry}")
    db.commit()
    return {"job_id": job_id}


@router.get("/export-jobs/current")
def current_export_job(admin: AdminUser):
    """The newest export job, running or finished, so a page opened later or
    refreshed picks it up again. ``job`` is null when there is none."""
    from app.services import backup_export
    return {"job": backup_export.current()}


@router.get("/export-jobs/{job_id}", responses=responses(404))
def get_export_job(job_id: str, admin: AdminUser):
    """An export job's status: running (with progress), done (with the file's
    name and size) or failed."""
    from app.services import backup_export
    job = backup_export.get(job_id)
    if not job:
        raise HTTPException(404, "Export not found")
    return job


@router.get("/export-jobs/{job_id}/download", responses=responses(404, 409, 410))
def download_export_job(job_id: str, admin: AdminUser):
    """The finished, encrypted backup of an export job."""
    from app.services import backup_export
    job = backup_export.get(job_id)
    if not job:
        raise HTTPException(404, "Export not found")
    if job["status"] != "done":
        raise HTTPException(409, "This export has not finished." if job["status"] == "running"
                            else "This export failed. Start a new one.")
    path = backup_export.file_for(job_id)
    if not path:
        raise HTTPException(410, "This export was replaced by a newer one. Download that one, or start another.")
    return FileResponse(path, media_type="application/octet-stream", filename=job["result"]["filename"])


@router.get("/export", responses=responses(409, 500))
def export_backup(
    db: DBSession,
    admin: AdminUser,
    include_telemetry: bool = False,
):
    """Export a full backup, encrypted with age to the backup public key (409
    when none is set), streamed as it is built. The Settings page uses the
    export job below instead; this stays for scripts."""
    from app.services.audit import log_action
    recipient = _export_recipient(db)
    logger.info("Backup export started by user %s (include_telemetry=%s)", admin.display_name, include_telemetry)
    log_action(db, admin.id, admin.display_name, "export", "backup",
               details=f"include_telemetry={include_telemetry}")
    db.commit()

    today = date.today().isoformat()
    filename = f"drone_unit_manager_backup_{today}.zip.age"

    # Streamed as it is built and encrypted: headers and the first bytes go out at once.
    return StreamingResponse(
        age_crypto.encrypt_stream(stream_backup_archive(include_telemetry=include_telemetry), recipient),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/status")
def backup_status(db: DBSession, admin: AdminUser):
    """Return automated-backup configuration and the last run's outcome."""
    from app.services.backup_jobs import (
        backup_dir, get_backup_enabled, get_backup_hour, get_backup_public_key, get_backup_retention,
        BACKUP_FILE_GLOB,
    )
    from app.models.setting import Setting

    last_at = db.query(Setting).filter(Setting.key == "last_backup_at").first()
    last_result_row = db.query(Setting).filter(Setting.key == "last_backup_result").first()
    last_result = None
    if last_result_row and last_result_row.value:
        try:
            last_result = json.loads(last_result_row.value)
        except (ValueError, TypeError):
            last_result = last_result_row.value

    directory = backup_dir()
    count = 0
    if os.path.isdir(directory):
        import glob
        count = len(glob.glob(os.path.join(directory, BACKUP_FILE_GLOB)))

    return {
        "enabled": get_backup_enabled(db),
        "retention": get_backup_retention(db),
        "hour": get_backup_hour(db),
        "last_backup_at": last_at.value if last_at else None,
        "last_backup_result": last_result,
        "count": count,
        "public_key": get_backup_public_key(db),
    }


def _audit_key(row) -> tuple:
    """Identity of an audit entry for spotting the same event twice."""
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k)
    created = get("created_at")
    # Stored rows read back UTC-aware (UTCDateTime); rows parsed from a backup
    # file are naive UTC. Compare them as the same moment.
    if isinstance(created, datetime) and created.tzinfo is not None:
        created = created.astimezone(timezone.utc).replace(tzinfo=None)
    return (created, get("action"), get("entity_type"), get("entity_id"), get("user_name"))


def _plain_secrets(app_version) -> bool:
    """Whether a backup made by ``app_version`` holds the secret settings as
    plain text: every release before 4.0.0, and a backup that does not say.
    Such a value is encrypted on restore even when it happens to start with
    the encrypted mark (an SMTP password can be "v2.anything")."""
    try:
        return int(str(app_version).split(".")[0]) < 4
    except ValueError:
        return True


def _version(app_version) -> tuple[int, int] | None:
    """A manifest's app_version as (major, minor); None when it does not say."""
    try:
        major, minor = str(app_version).split(".")[:2]
        return int(major), int(minor)
    except ValueError:
        return None


def _legacy_plan_zone(app_version, db_tables: dict) -> ZoneInfo | None:
    """The zone a backup from before 4.1.0 wrote its flight plan times in, or
    None for a backup whose plan times are already UTC.

    Before 4.1.0 a plan time was the unit's local wall-clock time with no
    zone. It is converted as migration 0026 converts a live one: in the
    backup's display time zone, else TZ, else Central."""
    version = _version(app_version)
    if version is not None and version >= (4, 1):
        return None
    name = next((r.get("value") for r in db_tables.get("settings", [])
                 if r.get("key") == "display_timezone"), None)
    try:
        return ZoneInfo(name or os.environ.get("TZ", local_time.DEFAULT_TIMEZONE))
    except Exception:
        return ZoneInfo(local_time.DEFAULT_TIMEZONE)


def _shared_emails(db_tables: dict) -> list[list]:
    """Groups of user ids in a backup that share an email address, compared
    as the unique index compares them. A backup from before 4.1.0 can hold
    them; this release keeps one account per address."""
    by_address: dict[str, list] = {}
    for row in db_tables.get("users", []):
        key = email_key(row.get("email"))
        if key:
            by_address.setdefault(key, []).append(row.get("id"))
    return sorted((ids for ids in by_address.values() if len(ids) > 1), key=lambda ids: str(ids[0]))


def _prepare_restore_rows(db: Session, name: str, rows: list[dict], plain_secrets: bool = False,
                          plan_zone: ZoneInfo | None = None) -> list[dict]:
    """Adjust one table's backup rows before they are inserted.

    A restore brings back everything the backup holds, including password
    hashes and API tokens (only an admin or the install-token holder can run
    one, and either already controls the install). What it may not do is let a
    session from before the restore act as someone else, or rewrite history:
    - Sessions are never in a backup, and _restore_main_tables ends every
      session. Users are restored by id, so a sign-in from before the restore
      would otherwise act as whoever holds that id in the restored data.
      Everyone signs in again.
    - Role permissions pass the same checks as the write API: rows with an
      unknown key, an invalid value, the admin role, a locked viewer cell, or a
      change permission without its view key are dropped.
    - Audit entries are appended, not substituted: they lose their ids, and any
      entry this install already holds is skipped rather than duplicated.
    - Every account counts as signed in at the restore, so the dormant lock
      starts counting then.
    - Secret settings from an older backup, stored as plain text there, are
      encrypted under SECRETS_KEY.
      ``plain_secrets`` says the backup is from before 4.0.0 (_plain_secrets).
    - API keys from a backup made before 4.1.0 get permissions in place of
      their read-only switch and areas, as migration 0028 converts a live key.
    - Flight plan times from a backup made before 4.1.0 are local wall-clock
      times; ``plan_zone`` is their zone, and they are stored as UTC
      (_legacy_plan_zone).
    """
    if name == "role_permissions":
        rows, dropped = permissions.restorable_overrides(rows)
        if dropped:
            logger.warning("Dropped %d invalid role permission rows from the backup", dropped)
    elif name == "api_tokens":
        rows = [api_tokens.restorable_row(row) for row in rows]
    elif name == "audit_logs":
        cols = (AuditLog.created_at, AuditLog.action, AuditLog.entity_type,
                AuditLog.entity_id, AuditLog.user_name)
        existing = {_audit_key(a) for a in db.query(*cols).all()}
        rows = [r for r in rows if _audit_key(r) not in existing]
        for r in rows:
            r.pop("id", None)
            # Every column the current schema has, so a backup from before
            # user_username existed inserts like any other; and marked, so the
            # audit page can tell these entries from ones made here.
            r.setdefault("user_username", None)
            r["imported"] = True
            r["sealed"] = True
    elif name == "settings":
        # A backup from before secret settings were encrypted carries them as
        # plain text; they are stored encrypted, as a save would.
        for r in rows:
            if r.get("key") in SECRET_KEYS and r.get("value") and \
                    (plain_secrets or not secrets_service.is_encrypted(r["value"])):
                r["value"] = secrets_service.encrypt(r["value"], r["key"])
    elif name == "flight_plans" and plan_zone is not None:
        for r in rows:
            value = r.get("date_planned")
            if isinstance(value, datetime) and value.tzinfo is None:
                r["date_planned"] = value.replace(tzinfo=plan_zone).astimezone(timezone.utc).replace(tzinfo=None)
    elif name == "users":
        # The dormant lock counts from the restore, as it counts from the
        # upgrade: an old backup, or one from before the column existed,
        # would otherwise lock every account at its first sign-in.
        now = datetime.now(timezone.utc)
        for r in rows:
            last = r.get("last_sign_in_at")
            if not isinstance(last, datetime) or _as_utc(last) < now:
                r["last_sign_in_at"] = now
    return rows


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


CONFIRM_HOLDS_TEXT = "RESTORE HELD ITEMS"
# Typed by the operator to restore onto an install that people can sign in to.
CONFIRM_RESTORE_TEXT = "REPLACE ALL DATA"

# Held tables: the fields that, if the backup disagrees with the live row,
# mean the restore changes the held item.
HELD_TABLES = (
    ("photo", "photos", Photo, ("filename", "sha256", "legal_hold", "deleted_at"),
     ("title", "original_filename", "file_size")),
    ("document", "documents", Document, ("filename", "file_path", "sha256", "legal_hold", "deleted_at"),
     ("title", "file_size_bytes")),
)
# The last element of each entry is descriptive metadata. A backup that does not
# carry such a key at all (an older schema) is not flagged for it, or every old
# restore would prompt; a backup that carries the key must match. The first
# group fails safe: a missing key counts as a difference.


def _held_items_affected(db: Session, db_tables: dict, zf: zipfile.ZipFile | None = None) -> list[dict]:
    """Held photos and documents the restore would remove or change.

    A held item the backup carries unchanged (same fields, same digest) is not
    affected. A held photo's flight and incident links, and its flights'
    telemetry, are held with it (_held_photo_links_changed). Computed before
    anything is deleted.
    """
    affected = []
    for kind, table, model, fields, meta_fields in HELD_TABLES:
        held = db.query(model).filter(model.legal_hold.is_(True)).all()
        if not held:
            continue
        in_backup = {r.get("id"): r for r in _parse_rows(db_tables.get(table, []), model)}
        links_changed = set()
        if kind == "photo":
            links_changed = _held_photo_links_changed(db, db_tables, zf, [h.id for h in held])
        for item in held:
            row = in_backup.get(item.id)
            if row is None or item.id in links_changed \
                    or any(_comparable(row.get(f)) != _comparable(getattr(item, f)) for f in fields) \
                    or any(f in row and _comparable(row[f]) != _comparable(getattr(item, f)) for f in meta_fields):
                affected.append({"type": kind, "id": item.id,
                                 "title": getattr(item, "title", None) or item.filename})
    return affected


def _links_by_photo(pairs) -> dict[int, set[int]]:
    links: dict[int, set[int]] = {}
    for photo_id, other_id in pairs:
        links.setdefault(photo_id, set()).add(other_id)
    return links


def _held_photo_links_changed(db: Session, db_tables: dict, zf: zipfile.ZipFile | None,
                              held_ids: list[int]) -> set[int]:
    """Ids of held photos whose flight or incident links the restore would
    change: links that differ from the backup's, a linked flight or incident
    the backup does not carry, or (when the backup carries telemetry, which
    replaces all of it) a linked flight whose telemetry differs."""
    held = set(held_ids)
    flights_of, changed = _photo_links_changed(db, db_tables, held, PhotoFlight, "photo_flights", "flight_id",
                                               "flights")
    changed |= _photo_links_changed(db, db_tables, held, PhotoIncident, "photo_incidents", "incident_id",
                                    "incidents")[1]
    if zf is not None and TELEMETRY_FILE in zf.namelist():
        unchanged = held - changed
        differ = _flights_with_different_telemetry(
            zf, {f for photo_id in unchanged for f in flights_of.get(photo_id, ())})
        changed |= {p for p in unchanged if flights_of.get(p, set()) & differ}
    return changed


def _photo_links_changed(db: Session, db_tables: dict, held: set[int], model, table: str, column: str,
                         parents: str) -> tuple[dict[int, set[int]], set[int]]:
    """One link table: the held photos' live links, and the held photos whose
    links differ from the backup's or point at a record it does not carry."""
    other = getattr(model, column)
    live = _links_by_photo(db.query(model.photo_id, other).filter(model.photo_id.in_(held)).all())
    backup = _links_by_photo((r.get("photo_id"), r.get(column)) for r in db_tables.get(table, [])
                             if r.get("photo_id") in held)
    in_backup = {r.get("id") for r in db_tables.get(parents, [])}
    changed = {p for p in held
               if live.get(p, set()) != backup.get(p, set()) or not live.get(p, set()) <= in_backup}
    return live, changed


def _telemetry_key(row: dict, columns: list[str]) -> tuple:
    return tuple(_comparable(row.get(c)) for c in columns)


def _point_flight_id(record) -> int:
    """A telemetry record's flight id. Anything but an object with a whole
    number there raises ValueError: SQLite would store "7" as 7, so a point
    the check passed over could still land on a held flight."""
    if not isinstance(record, dict):
        raise ValueError("telemetry record is not an object")
    flight_id = record.get("flight_id")
    if not isinstance(flight_id, int) or isinstance(flight_id, bool):
        raise ValueError("telemetry record has no whole-number flight_id")
    return flight_id


_MULTISET_MODULUS = 1 << 256


class _PointTally:
    """A flight's telemetry points as a count and a keyed multiset hash: the sum
    of each point's HMAC, so the order of points does not matter, a point that
    appears twice counts twice, and memory stays the same however many points
    there are. The key is new for each restore, so no backup can be built to
    match a different set of points."""

    def __init__(self, key: bytes):
        self.key, self.count, self.total = key, 0, 0

    def add(self, point: tuple) -> None:
        # Whole numbers as int, as == compares them (10.0 == 10, True == 1).
        canon = tuple(int(v) if isinstance(v, bool) or (isinstance(v, float) and v.is_integer()) else v
                      for v in point)
        digest = hmac.new(self.key, repr(canon).encode(), hashlib.sha256).digest()
        self.count += 1
        self.total = (self.total + int.from_bytes(digest, "big")) % _MULTISET_MODULUS

    def __eq__(self, other) -> bool:
        return (self.count, self.total) == (other.count, other.total)

    __hash__ = None


def _flights_with_different_telemetry(zf: zipfile.ZipFile, flight_ids: set[int]) -> set[int]:
    """Of flight_ids, those whose telemetry points in the backup differ from the
    live ones (ids aside). Reads the live points in batches and the backup's
    telemetry through once, keeping only a tally per flight, not the points."""
    if not flight_ids:
        return set()
    columns = [c for c in _get_columns(TelemetryPoint) if c != "id"]
    key = secrets.token_bytes(32)
    live = {f: _PointTally(key) for f in flight_ids}
    tel_db = _telemetry_session()
    try:
        points = tel_db.query(TelemetryPoint).filter(TelemetryPoint.flight_id.in_(flight_ids)).yield_per(2000)
        for point in points:
            live[point.flight_id].add(_telemetry_key(vars(point), columns))
    finally:
        tel_db.close()
    backup = {f: _PointTally(key) for f in flight_ids}
    col_types = _get_column_types(TelemetryPoint)
    renames = LEGACY_COLUMN_RENAMES.get(TelemetryPoint.__tablename__, {})
    try:
        with zf.open(TELEMETRY_FILE) as stream:
            for record in _stream_json_array(stream):
                flight_id = _point_flight_id(record)
                if flight_id in backup:
                    backup[flight_id].add(_telemetry_key(_parse_row(record, col_types, renames), columns))
    except ValueError:
        # Checked before anything changes, so a damaged dump changes nothing.
        raise HTTPException(400, f"Invalid backup: {TELEMETRY_FILE} could not be read") from None
    return {f for f in flight_ids if live[f] != backup[f]}


def _comparable(value):
    """A datetime as naive UTC (a naive one is taken as UTC); other values as is.

    Applied to both the live value and the backup's, whichever offset form
    either carries.
    """
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _drop_audit_triggers(db: Session) -> None:
    """Suspend the append-only triggers inside the restore's open transaction,
    so a rollback brings them back. Refuses outside a transaction, where SQLite
    would drop them for good."""
    if not db.connection().connection.dbapi_connection.in_transaction:
        raise RuntimeError("The audit triggers are only suspended inside the restore's transaction")
    for sql in DROP_APPEND_ONLY_TRIGGERS:
        db.execute(text(sql))


def _create_audit_triggers(db: Session) -> None:
    for _name, sql in APPEND_ONLY_TRIGGERS:
        db.execute(text(sql))


def _restore_main_tables(db: Session, db_tables: dict, held_items: list[dict] | None = None,
                         principal: str = "system",
                         backup_date: str = "unknown", snapshot: str = "",
                         plain_secrets: bool = False,
                         plan_zone: ZoneInfo | None = None) -> tuple[int, int, int, AuditLog]:
    """Replace the main-DB tables from the backup, in one atomic transaction.

    A restore makes the database match the backup, so each table is wiped and
    reloaded rather than appended to (appending would collide on the backup's
    explicit ids). The exception is in _prepare_restore_rows: the audit trail
    is appended to.

    PRAGMA defer_foreign_keys holds every FK check until COMMIT
    and, unlike PRAGMA foreign_keys, is honored inside a transaction -- so the
    wipe-and-reload is all-or-nothing, needs no per-row ordering, and never
    leaves a pooled connection with enforcement disabled (the pragma clears
    itself at commit/rollback). Returns (tables_imported, rows_imported,
    audit_rows_imported, summary_entry).
    """
    db.execute(text("PRAGMA defer_foreign_keys=ON"))
    tables_imported = 0
    rows_imported = 0
    audit_imported = 0
    username = (db.info.get(ACTOR_KEY) or {}).get("username")
    try:
        # Every sign-in ends, the restoring admin's included (see _prepare_restore_rows).
        # The first write, so the transaction is open before the triggers go.
        db.execute(UserSession.__table__.delete())
        # The audit log is append-only to everything but this transaction.
        _drop_audit_triggers(db)
        # This install's audit trail survives the restore. Its entries are
        # detached from user ids the restore is about to replace; each keeps the
        # user's name, so who did what is still recorded.
        db.execute(AuditLog.__table__.update().values(user_id=None))
        # So is every waiting code, link and trusted device, and every count.
        for model in (AuthThrottle, IpBlock, EmailCode, TrustedDevice, EmailChange, PasswordReset, SignInLink,
                      RateLimit):
            db.execute(model.__table__.delete())
        # Clear children-first, reload parents-first. Ordering is not required
        # for correctness here (checks are deferred to commit), only tidy.
        for name, model in reversed(EXPORT_ORDER):
            if name != "audit_logs":
                db.execute(model.__table__.delete())
        for name, model in EXPORT_ORDER:
            rows = _prepare_restore_rows(db, name, _parse_rows(db_tables.get(name, []), model), plain_secrets,
                                         plan_zone)
            if not rows:
                continue
            db.execute(model.__table__.insert(), rows)
            tables_imported += 1
            rows_imported += len(rows)
            if name == "audit_logs":
                audit_imported = len(rows)
            logger.info("  Imported %s: %d rows", name, len(rows))
        # One entry per held item the restore removed or changed, in the same
        # transaction: the restore and its record stand or fall together.
        if held_items:
            now = datetime.now(timezone.utc)
            db.execute(AuditLog.__table__.insert(), [
                {"user_name": principal, "user_username": username,
                 "action": "restore_held_item", "entity_type": h["type"],
                 "entity_id": h["id"], "entity_name": h["title"], "created_at": now,
                 "details": "Held item removed or changed by a backup restore", "imported": False}
                for h in held_items
            ])
        # In the same transaction too, so the data cannot change without it.
        summary = AuditLog(
            user_name=principal, user_username=username, action="import", entity_type="backup",
            details=(f"backup_date={backup_date}, audit_rows={audit_imported}, tables={tables_imported}, "
                     f"rows={rows_imported}, snapshot={snapshot or 'none'}"))
        db.add(summary)
        db.flush()
        _create_audit_triggers(db)
        db.commit()  # FK consistency is verified here
    except Exception:
        db.rollback()
        raise
    return tables_imported, rows_imported, audit_imported, summary


def _stream_json_array(stream, read_size: int = 1 << 20):
    """Yield each top-level element of a JSON array from a binary stream without
    holding the whole array in memory.

    The backup writes telemetry.json as one large array (see _write_telemetry),
    the one table big enough that loading it whole is the OOM risk this avoids
    on restore -- the mirror of the streaming export. Assumes a well-formed
    array of objects; tolerant of surrounding whitespace.
    """
    decoder = json.JSONDecoder()
    buf = ""
    eof = False

    def fill():
        nonlocal buf, eof
        chunk = stream.read(read_size)
        buf += chunk.decode("utf-8") if chunk else ""
        eof = eof or not chunk

    # Consume up to and including the opening '['.
    while "[" not in buf and not eof:
        fill()
    _, _, buf = buf.partition("[")

    while True:
        buf = buf.lstrip().lstrip(",").lstrip()
        # End of array, or an empty buffer at end of stream: nothing left.
        if buf.startswith("]") or (not buf and eof):
            return
        try:
            # Also the path for an empty-but-not-yet-EOF buffer: raw_decode("")
            # raises, and we top up below rather than special-casing it.
            obj, end = decoder.raw_decode(buf)
        except json.JSONDecodeError:
            if eof:
                raise
            fill()
            continue
        yield obj
        buf = buf[end:]


def _restore_telemetry(zf: zipfile.ZipFile) -> tuple[bool, int]:
    """Replace telemetry_points from the backup, streamed in chunks.

    telemetry.json is read one record at a time and inserted in batches so a
    multi-GB table never lands in memory at once. Existing telemetry is cleared
    first (replace semantics, matching the main restore). Raises on failure
    rather than swallowing it -- a telemetry restore that half-completes while
    the response says "ok" would silently misreport the flights it belongs to.
    Returns (imported, count).
    """
    if TELEMETRY_FILE not in zf.namelist():
        return False, 0
    col_types = _get_column_types(TelemetryPoint)
    renames = LEGACY_COLUMN_RENAMES.get(TelemetryPoint.__tablename__, {})
    tel_db = _telemetry_session()
    count = 0
    chunk = []
    try:
        tel_db.query(TelemetryPoint).delete()
        with zf.open(TELEMETRY_FILE) as stream:
            for record in _stream_json_array(stream):
                chunk.append(_parse_row(record, col_types, renames))
                if len(chunk) >= TELEMETRY_BATCH:
                    tel_db.execute(TelemetryPoint.__table__.insert(), chunk)
                    count += len(chunk)
                    chunk = []
            if chunk:
                tel_db.execute(TelemetryPoint.__table__.insert(), chunk)
                count += len(chunk)
        tel_db.commit()
    except Exception:
        tel_db.rollback()
        raise
    finally:
        tel_db.close()
    logger.info("  Imported telemetry: %d points", count)
    return count > 0, count


async def _read_backup_upload(request: Request) -> tuple[bytes, str, str, str]:
    """The uploaded backup and the form fields from the multipart body: the
    file, confirm_holds, confirm_restore and backup_secret_key. Read by hand,
    after the caller is authorized: as a declared File() parameter FastAPI
    would spool the whole body (up to the archive cap) before this route could
    refuse the caller."""
    form = await request.form(max_files=1, max_fields=5)
    try:
        file = form.get("file")
        if not isinstance(file, StarletteUploadFile):
            raise HTTPException(400, "No backup file in the request")
        return (await file.read(), str(form.get("confirm_holds") or ""),
                str(form.get("confirm_restore") or ""), str(form.get("backup_secret_key") or "").strip())
    finally:
        await form.close()


def _note_restore_steps(db, summary: AuditLog, outcome: str) -> None:
    """Record how the steps after the main tables went, as an entry of its own:
    the summary is sealed with the main tables and cannot be changed."""
    db.add(AuditLog(user_name=summary.user_name, user_username=summary.user_username,
                    action="import_finish", entity_type="backup", details=outcome))
    db.commit()


RESTORE_KEY_NEEDED = ("This backup is encrypted. Give its backup secret key (AGE-SECRET-KEY-1...) with it; "
                      "it is used for this restore only and never stored.")
RESTORE_PLAIN_REFUSED = ("This backup is not encrypted, so it is refused. A backup from before 4.0.0 "
                         "must be encrypted with age to the backup public key before it can be "
                         "restored (see docs/upgrading.md).")


@contextmanager
def _opened_backup(content: bytes, secret_key: str):
    """The backup as a readable ZIP file. An age file is decrypted with
    secret_key into a temporary file that is gone when this ends. Anything
    else is refused: an unencrypted archive could have been made or changed
    by anyone who could write a file, not only by this install."""
    if not age_crypto.is_age_file(content[:len(age_crypto.AGE_HEADER)]):
        raise HTTPException(400, RESTORE_PLAIN_REFUSED)
    if not secret_key:
        raise HTTPException(400, RESTORE_KEY_NEEDED)
    try:
        age_crypto.age_command()
    except age_crypto.AgeError:
        logger.error("Restore refused: %s", age_crypto.AGE_MISSING)
        raise HTTPException(500, "Encrypted backups cannot be opened on this server. Details are in the server log.")
    with tempfile.TemporaryFile() as plain:
        try:
            age_crypto.decrypt_to(content, secret_key, plain)
        except age_crypto.AgeError as e:
            raise HTTPException(400, str(e)) from None
        plain.seek(0)
        yield plain


def _check_archive_limits(zf: zipfile.ZipFile) -> None:
    """Refuse an archive with too many entries, or a manifest, database dump or
    telemetry dump larger than a real backup could be (400). Upload entries
    have their own cap and are skipped one by one (_restore_uploads)."""
    infos = zf.infolist()
    if len(infos) > MAX_BACKUP_ENTRIES:
        raise HTTPException(400, f"Invalid backup: more than {MAX_BACKUP_ENTRIES} entries")
    sizes = {info.filename: info.file_size for info in infos}
    for name, cap in ((MANIFEST_FILE, MAX_MANIFEST_BYTES), (DATABASE_FILE, MAX_DATABASE_BYTES),
                      (TELEMETRY_FILE, MAX_TELEMETRY_BYTES)):
        if sizes.get(name, 0) > cap:
            raise HTTPException(400, f"Invalid backup: {name} is larger than {cap // (1024 * 1024)} MB")


def _restore_archive(db, content: bytes, principal: str, confirm_holds: str = "",
                     confirm_restore: str = "", secret_key: str = "") -> dict | JSONResponse:
    """Restore a backup: main tables, telemetry, then uploaded files.
    Synchronous and slow (minutes for a large install); the route runs it
    off the event loop so the rest of the app keeps answering meanwhile."""
    with _opened_backup(content, secret_key) as archive:
        try:
            zf = zipfile.ZipFile(archive)
        except zipfile.BadZipFile:
            raise HTTPException(400, "Invalid backup file")
        with zf:
            return _restore_zip(db, zf, principal, confirm_holds, confirm_restore)


def _restore_zip(db, zf: zipfile.ZipFile, principal: str, confirm_holds: str,
                 confirm_restore: str) -> dict | JSONResponse:
    """Check, confirm, snapshot, then replace: main tables, telemetry, uploads."""
    _check_archive_limits(zf)
    if MANIFEST_FILE not in zf.namelist():
        raise HTTPException(400, f"Invalid backup: missing {MANIFEST_FILE}")
    if DATABASE_FILE not in zf.namelist():
        raise HTTPException(400, f"Invalid backup: missing {DATABASE_FILE}")

    manifest = json.loads(zf.read(MANIFEST_FILE))
    logger.info("Importing backup from %s (version %s), principal=%s",
                manifest.get("export_date"), manifest.get("app_version"), principal)

    # A live install (anyone can sign in) is replaced only on the typed
    # confirmation: the restore swaps every table and signs everyone out. A
    # fresh install, or one locked out by an older backup, has nothing to lose.
    from app.routers.auth import _has_usable_login
    if _has_usable_login(db) and confirm_restore != CONFIRM_RESTORE_TEXT:
        return JSONResponse(status_code=409, content={
            "detail": ("This install is in use. Restoring replaces all data, users, API tokens, "
                       "settings and uploaded files with the backup's copy, and signs everyone out. "
                       f"Type {CONFIRM_RESTORE_TEXT} to restore anyway."),
            "confirm_restore_text": CONFIRM_RESTORE_TEXT,
            "backup_date": manifest.get("export_date"),
        })

    db_tables = json.loads(zf.read(DATABASE_FILE))
    shared = _shared_emails(db_tables)
    if shared:
        groups = "; ".join("users " + ", ".join(str(i) for i in ids) for ids in shared)
        raise HTTPException(409, (
            "Some accounts in this backup share an email address, and this release keeps one account "
            f"per address, so nothing was restored. Accounts sharing one: {groups}. To restore it, "
            "restore the backup on the release that made it, give each of these accounts its own "
            "address on the Users page, take a new backup and restore that one here."))
    # Decided before the first delete: a restore that would remove or change a
    # legal hold needs the typed confirmation, and changes nothing without it.
    held_items = _held_items_affected(db, db_tables, zf)
    if held_items and confirm_holds != CONFIRM_HOLDS_TEXT:
        return JSONResponse(status_code=409, content={
            "held_items": held_items, "confirm_text": CONFIRM_HOLDS_TEXT})

    # Nothing is replaced without a snapshot of what is there now.
    try:
        snapshot = restore_snapshot.write_snapshot()
    except (OSError, sqlite3.Error):
        logger.exception("Restore refused: the snapshot of the current data could not be written")
        raise HTTPException(500, "The snapshot of the current data could not be written, so nothing was "
                                 "restored. Details are in the server log.")

    backup_date = str(manifest.get("export_date") or "unknown")[:10]
    tables_imported, rows_imported, _, summary = _restore_main_tables(
        db, db_tables, held_items, principal, backup_date, snapshot,
        plain_secrets=_plain_secrets(manifest.get("app_version")),
        plan_zone=_legacy_plan_zone(manifest.get("app_version"), db_tables))

    # The restored password hashes normally leave a usable login, and then the
    # install token has done its job and is retired. A backup made before hashes
    # were included leaves none: keep the SAME install token available (and
    # logged) so the operator can reactivate an admin on the setup screen;
    # /auth/setup retires it once that succeeds. init_install_token reuses the
    # existing token file untouched -- it never replaces a token -- and only
    # mints one when none is on disk (an admin restoring in-app, where no token
    # existed at boot). This runs before the later steps, so a failure in them
    # still leaves a way back in.
    if init_install_token() is None:
        retire_install_token()

    # Telemetry lives in a separate database, so it cannot share the main
    # transaction. A failure is surfaced rather than swallowed: the operator
    # can sign in and retry, which is safe because the whole restore is
    # idempotent (every table is replaced, not appended).
    try:
        telemetry_imported, telemetry_count = _restore_telemetry(zf)
    except Exception:
        logger.exception("Backup telemetry import failed")
        _note_restore_steps(db, summary, "telemetry=failed, files=not restored")
        raise HTTPException(500, "Backup telemetry import failed. Details are in the server log.")
    rows_imported += telemetry_count

    try:
        files_restored = _restore_uploads(zf, str(app_settings.UPLOAD_DIR))
    except Exception:
        _note_restore_steps(db, summary, f"telemetry_points={telemetry_count}, files=failed")
        raise

    logger.info("Backup import complete: %d tables, %d rows, %d files (principal=%s)",
                tables_imported, rows_imported, files_restored, principal)

    _note_restore_steps(db, summary, f"telemetry_points={telemetry_count}, files={files_restored}")

    return {
        "ok": True,
        "tables_imported": tables_imported,
        "rows_imported": rows_imported,
        "telemetry_imported": telemetry_imported,
        "files_restored": files_restored,
    }


@router.post("/import", responses=responses(400, 401, 403, 409, 413, 500))
async def import_backup(request: Request):
    """Import a full backup from a ZIP file (multipart field ``file``).

    Authorization:
    - Existing install (any user present): requires an admin session. When anyone can
      sign in, the form field ``confirm_restore`` must also be the exact text
      REPLACE ALL DATA; without it the response is 409 with
      ``confirm_restore_text`` and nothing changes.
    - Fresh install (no users): requires X-Install-Token header matching
      the token generated at startup (printed to container logs).
    A restore that would remove or change a held item also needs
    ``confirm_holds`` (409 with ``held_items`` otherwise).
    """
    # Resolved at call time (like _telemetry_session) so the test suite's
    # per-test engines are used; an imported-by-name SessionLocal binds at
    # import and would send the restore to the wrong database under test.
    db = database.SessionLocal()
    try:
        principal = _verify_admin_or_install_token(request, db)

        content, confirm_holds, confirm_restore, secret_key = await _read_backup_upload(request)
        if len(content) > 500 * 1024 * 1024:
            raise HTTPException(413, "Backup file too large (max 500MB)")

        # No sync or scheduled backup may run while tables are being replaced.
        with sync_guard_http(), restoring():
            # An export reading the tables while they are replaced would hold
            # a mix of old and new data.
            from app.services import backup_export
            if backup_export.is_running():
                raise HTTPException(409, "A backup export is running. Restore after it finishes.")
            return await run_in_threadpool(_restore_archive, db, content, principal, confirm_holds,
                                           confirm_restore, secret_key)
    finally:
        db.close()
