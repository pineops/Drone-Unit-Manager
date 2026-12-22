"""The snapshot a restore writes before it replaces anything.

One tar file per restore, under DATA_DIR/backups/restore-snapshots/, holding
an online copy of both SQLite databases and the upload folder as they were.
The newest three are kept. Taking one back is a manual step with the app
stopped; docs/upgrading.md and ROLLBACK.md say how.

The snapshot is not encrypted. It holds what the data folder beside it
already holds, with the same owner-only permissions, and stays on this
server. Secret settings inside it are still encrypted under SECRETS_KEY.
"""

import glob
import logging
import os
import sqlite3
import tarfile
from datetime import datetime

from app import database
from app.config import settings

logger = logging.getLogger(__name__)

SNAPSHOT_PREFIX = "restore-snapshot-"
SNAPSHOTS_KEPT = 3
MAIN_DB_NAME = "drone_unit_manager.db"
TELEMETRY_DB_NAME = "telemetry.db"


def snapshot_dir() -> str:
    return os.path.join(str(settings.DATA_DIR), "backups", "restore-snapshots")


def _copy_sqlite(source_path: str, target_path: str) -> None:
    """An online copy: consistent while the app keeps running."""
    source = sqlite3.connect(source_path)
    try:
        target = sqlite3.connect(target_path)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _skipping(directory: str):
    """A tar filter that leaves out the snapshot folder, for an upload folder
    set to hold the data folder."""
    relative = os.path.relpath(directory, settings.UPLOAD_DIR).replace(os.sep, "/")
    if relative.startswith(".."):
        return None
    skipped = f"uploads/{relative}"
    return lambda info: None if info.name == skipped or info.name.startswith(skipped + "/") else info


def _prune(directory: str) -> None:
    snapshots = sorted(glob.glob(os.path.join(directory, SNAPSHOT_PREFIX + "*.tar")), reverse=True)
    for old in snapshots[SNAPSHOTS_KEPT:]:
        try:
            os.remove(old)
        except OSError as exc:
            logger.warning("Could not remove old restore snapshot %s: %s", old, exc)


def write_snapshot() -> str:
    """Write a snapshot of both databases and the upload folder, keep the
    newest three, and return the file's name. Raises OSError (or
    sqlite3.Error) when it cannot, and then leaves no partial file behind."""
    directory = snapshot_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    name = f"{SNAPSHOT_PREFIX}{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.tar"
    path = os.path.join(directory, name)
    partial = path + ".part"
    copies = [(database.engine.url.database, MAIN_DB_NAME, partial + ".main"),
              (database.telemetry_engine.url.database, TELEMETRY_DB_NAME, partial + ".telemetry")]
    try:
        # Owner-only from the moment it exists, like the data it copies.
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out, tarfile.open(fileobj=out, mode="w") as tar:
            for source, arcname, copy in copies:
                _copy_sqlite(source, copy)
                tar.add(copy, arcname=arcname)
                os.remove(copy)
            if os.path.isdir(settings.UPLOAD_DIR):
                tar.add(str(settings.UPLOAD_DIR), arcname="uploads", filter=_skipping(directory))
        os.replace(partial, path)
    finally:
        for leftover in [partial] + [copy for _, _, copy in copies]:
            if os.path.exists(leftover):
                os.remove(leftover)
    _prune(directory)
    logger.info("Restore snapshot written: %s", path)
    return name
