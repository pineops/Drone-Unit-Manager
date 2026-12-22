"""End every sign-in in a restored database file.

    python -m app.services.restore_sign_ins <path to drone_unit_manager.db>

scripts/restore.sh (and scripts/revert.sh through it) puts a whole database
file back. That file holds the sessions, trusted devices, one-time links and
emailed codes as they were when the backup was made. This clears them before
the app starts on it, as the in-app restore does, so everyone signs in again.

Plain sqlite3 and no app imports: it runs as root in a one-off container on a
file the app is not using, and must create nothing in the data folder. A table
the file does not have (a backup from an older version) is skipped.
"""

import sqlite3
import sys

# Sessions, trusted devices, reset links, sign-in links, email-change links and
# emailed codes. The in-app restore clears these too (routers/backup.py).
_DELETES = {
    "sessions": "DELETE FROM sessions",
    "trusted_devices": "DELETE FROM trusted_devices",
    "password_resets": "DELETE FROM password_resets",
    "sign_in_links": "DELETE FROM sign_in_links",
    "email_changes": "DELETE FROM email_changes",
    "email_codes": "DELETE FROM email_codes",
}
SIGN_IN_TABLES = tuple(_DELETES)


def end_sign_ins(db_path: str) -> int:
    """Delete every row of SIGN_IN_TABLES in the file; returns the rows removed."""
    conn = sqlite3.connect(db_path)
    try:
        present = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        removed = 0
        with conn:
            for table in SIGN_IN_TABLES:
                if table in present:
                    removed += conn.execute(_DELETES[table]).rowcount
        return removed
    finally:
        conn.close()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.services.restore_sign_ins <database file>", file=sys.stderr)
        return 2
    removed = end_sign_ins(argv[0])
    print(f"Ended every sign-in in the restored data ({removed} sessions, trusted devices, links and codes).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
