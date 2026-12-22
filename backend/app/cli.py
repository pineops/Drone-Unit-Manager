"""Commands run on the server, inside the container.

    python -m app.cli admin-signin <username>

prints a one-time sign-in link for an active administrator: the way in when
email is not working, so no sign-in code can arrive. The link works once,
within 15 minutes, skips the emailed code and clears a dormant lock. Making it
and using it are both recorded in the audit log. Only someone with access to
the server can run it.
"""

import argparse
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    signin = commands.add_parser("admin-signin", help="Print a one-time sign-in link for an administrator.")
    signin.add_argument("username")
    args = parser.parse_args(argv)
    if args.command == "admin-signin":
        return admin_signin(args.username)
    return 2  # pragma: no cover - argparse refuses unknown commands first


if __name__ == "__main__":
    sys.exit(main())
