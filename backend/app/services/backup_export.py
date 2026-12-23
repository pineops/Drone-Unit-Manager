"""Manual backup export as a background job.

A full export with telemetry held one request for minutes (7.5 on a test copy
of a real install), so a page refresh or a proxy timeout lost it. The Settings
page now starts a job, which writes the encrypted backup to
DATA_DIR/backups/exports and reports its progress, then downloads the finished
file. Jobs live in memory (app/services/jobs.py) and do not outlive the
process, so one file is kept, the newest export's: starting another export, or
restarting the app, removes it. One export runs at a time.
"""

import logging
import os
import shutil
import threading
import uuid
from datetime import date
from pathlib import Path

from app import database
from app.config import settings as app_settings
from app.routers.backup import write_backup_archive
from app.services import jobs
from app.services.age_crypto import encrypting_to
from app.services.sync_lock import restore_active

logger = logging.getLogger(__name__)

KIND = "backup_export"

_running = threading.Lock()
# Held while a new export is recorded in _latest. A job's on_finish takes it
# before releasing _running, so a job that ends at once cannot let the next
# export start before its own id is recorded.
_recording = threading.Lock()
# The newest export: its job id and file. Read by the download route.
_latest: dict = {"job_id": None, "path": None}


class ExportRunning(Exception):
    """Another export has not finished."""


class RestoreRunning(Exception):
    """A restore is replacing the data; an export now would mix old and new."""


def is_running() -> bool:
    """True while an export job runs (a restore refuses to start meanwhile)."""
    return _running.locked()


def _finish() -> None:
    with _recording:
        pass
    _running.release()


def export_dir() -> Path:
    """Where export jobs write their file, under DATA_DIR."""
    return Path(app_settings.DATA_DIR) / "backups" / "exports"


def clear_leftovers() -> None:
    """Remove every file in the export folder. At startup no job is running,
    so whatever is there belongs to a process that is gone."""
    folder = export_dir()
    if not folder.exists():
        return
    for entry in folder.iterdir():
        try:
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as exc:
            logger.warning("Could not remove old export %s: %s", entry, exc)


def start(recipient: str, include_telemetry: bool) -> str:
    """Start an export to ``recipient`` and return its job id.

    Raises:
        ExportRunning: another export has not finished.
        RestoreRunning: a restore is in progress.
    """
    if not _running.acquire(blocking=False):
        raise ExportRunning()
    handed_off = False
    try:
        # Checked with the lock held; a restore checks is_running() after
        # setting restore_active, so one of the two always sees the other.
        if restore_active.is_set():
            raise RestoreRunning()
        clear_leftovers()
        export_dir().mkdir(parents=True, exist_ok=True)
        path = export_dir() / f"{uuid.uuid4().hex}.zip.age"
        filename = f"drone_unit_manager_backup_{date.today().isoformat()}.zip.age"

        def work(report) -> dict:
            partial = path.with_name(path.name + ".part")
            db = database.SessionLocal()
            try:
                with open(partial, "wb") as out, encrypting_to(recipient, out) as encrypted:
                    write_backup_archive(db, encrypted, include_telemetry, progress=report)
                os.replace(partial, path)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
            finally:
                db.close()
            size = path.stat().st_size
            logger.info("Backup export complete (%d bytes)", size)
            return {"filename": filename, "bytes": size}

        with _recording:
            # Kept, so other jobs (a sync) never prune the newest export while
            # its file can still be downloaded; the one it replaces is let go.
            job_id = jobs.start(KIND, work, on_finish=_finish, with_progress=True, kept=True)
            handed_off = True
            if _latest["job_id"]:
                jobs.release(_latest["job_id"])
            _latest["job_id"], _latest["path"] = job_id, path
        return job_id
    finally:
        if not handed_off:
            _running.release()


def get(job_id: str) -> dict | None:
    """The export job's state, or None for an unknown id or another kind of job."""
    job = jobs.get(job_id)
    return job if job and job["kind"] == KIND else None


def current() -> dict | None:
    """The newest export job, running or finished, while it is still kept."""
    return get(_latest["job_id"]) if _latest["job_id"] else None


def file_for(job_id: str) -> Path | None:
    """The finished file of export ``job_id``, or None once a newer export or a
    restart has removed it."""
    path = _latest["path"]
    if _latest["job_id"] != job_id or path is None or not path.exists():
        return None
    return path


def wait_for_idle(timeout: float) -> bool:
    """Wait until no export runs (for tests). True when idle."""
    if _running.acquire(timeout=timeout):
        _running.release()
        return True
    return False
