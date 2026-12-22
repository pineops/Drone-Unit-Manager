"""Commands run on the server, inside the container.

    python -m app.cli admin-signin <username>

prints a one-time sign-in link for an active administrator: the way in when
email is not working, so no sign-in code can arrive. The link works once,
within 15 minutes, skips the emailed code and clears a dormant lock. Making it
and using it are both recorded in the audit log. Only someone with access to
the server can run it.

    python -m app.cli rotate-secrets-key

moves every secret setting from the key in SECRETS_KEY_OLD to the key in
SECRETS_KEY (both base64 of 32 bytes). Run it once with the app stopped, in a
throwaway container on the same data folder (docker run --rm --env-file ...
--entrypoint python <image> -m app.cli rotate-secrets-key; see
docs/upgrading.md), then start the app with SECRETS_KEY set to the new key.
Safe to run again: values already under the new key are left as they are. If
any value opens with neither key, nothing is saved and its setting is named.

    python -m app.cli backup [--recipient <age public key>] > backup.tar.age

writes to standard output an age-encrypted tar of both databases (copied
online, so the app keeps running) and the upload folder, the layout of a
restore snapshot. It is encrypted to the backup public key set in Settings,
or to the one given; with neither it writes nothing and fails.
scripts/backup.sh runs it with docker compose exec.
"""

import argparse
import base64
import binascii
import os
import sqlite3
import sys

from app import database
from app.config import settings
from app.services import password_reset
from app.services.auth_mail import link


def admin_signin(username: str) -> int:
    if not settings.PUBLIC_ORIGIN:
        print("PUBLIC_ORIGIN is not set, so no link can be made. Set it first.", file=sys.stderr)
        return 1
    db = database.SessionLocal()
    try:
        token = password_reset.issue_sign_in_link(db, username)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        db.close()
    print("Open this link within 15 minutes. It works once and signs you in without a code:")
    print(link("/sign-in-link", token))
    return 0


def _old_key() -> bytes:
    try:
        key = base64.b64decode(os.environ.get("SECRETS_KEY_OLD", "").strip(), validate=True)
    except (ValueError, binascii.Error):
        key = b""
    if len(key) != 32:
        raise ValueError("SECRETS_KEY_OLD must be set to base64 of exactly 32 bytes (the key being replaced).")
    return key


def rotate_secrets_key() -> int:
    from app.services import secrets
    try:
        old_key, new_key = _old_key(), settings.load_secrets_key()
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    if old_key == new_key:
        print("SECRETS_KEY_OLD and SECRETS_KEY are the same key.", file=sys.stderr)
        return 1
    db = database.SessionLocal()
    try:
        moved, already, failed = secrets.rotate(db, old_key, new_key)
    finally:
        db.close()
    if failed:
        print(f"rotate-secrets-key: nothing saved. These settings open with neither key: {', '.join(failed)}. "
              "Enter them again in Settings, or clear them, then run this again.", file=sys.stderr)
        return 1
    print(f"rotate-secrets-key: {moved} moved to the new key, {already} already on it.")
    return 0


def write_backup(out, recipient: str) -> None:
    """Write the encrypted backup to ``out``, a real file or pipe."""
    from app.services import age_crypto, restore_snapshot
    with age_crypto.encrypting_to(recipient, out) as encrypted:
        restore_snapshot.write_data_tar(encrypted, str(settings.DATA_DIR))


def backup(recipient: str) -> int:
    from app.services import age_crypto, backup_jobs
    if not recipient:
        db = database.SessionLocal()
        try:
            recipient = backup_jobs.get_backup_public_key(db)
        finally:
            db.close()
    if not recipient:
        print("backup: no backup public key is set, so nothing was written. Set one in Settings, General, "
              "Backup & Restore, or give one with --recipient.", file=sys.stderr)
        return 1
    if not age_crypto.valid_recipient(recipient):
        print("backup: the backup public key is not an age public key (age1...), so nothing was written.",
              file=sys.stderr)
        return 1
    if sys.stdout.isatty():
        print("backup: the backup is binary; send it to a file (> backup.tar.age).", file=sys.stderr)
        return 1
    sys.stdout.flush()
    try:
        write_backup(sys.stdout.buffer, recipient)
    except (age_crypto.AgeError, OSError, sqlite3.Error) as e:
        print(f"backup: the backup failed: {e}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    signin = commands.add_parser("admin-signin", help="Print a one-time sign-in link for an administrator.")
    signin.add_argument("username")
    commands.add_parser("rotate-secrets-key", help="Move secret settings from SECRETS_KEY_OLD to SECRETS_KEY.")
    take = commands.add_parser("backup", help="Write an encrypted backup of the databases and uploads to stdout.")
    take.add_argument("--recipient", default="", help="The age public key to encrypt to (default: the one in Settings).")
    args = parser.parse_args(argv)
    if args.command == "admin-signin":
        return admin_signin(args.username)
    if args.command == "rotate-secrets-key":
        return rotate_secrets_key()
    if args.command == "backup":
        return backup(args.recipient)
    return 2  # pragma: no cover - argparse refuses unknown commands first


if __name__ == "__main__":
    sys.exit(main())
