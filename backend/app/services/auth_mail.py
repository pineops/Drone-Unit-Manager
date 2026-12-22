"""Sign-in emails: the code, the reset link, and the address change messages.

Sent through the unit's SMTP settings (services.email_digest.send_email). A
code or link is put in the message and nowhere else: never in a log, an error
or the audit log.
"""

from html import escape

from sqlalchemy.orm import Session

from app.config import settings
from app.constants import APP_TITLE
from app.services import email_digest
from app.services.email_codes import CODE_TTL


def _page(title: str, paragraphs: list[str]) -> str:
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#222;">'
        f"<h2>{escape(title)}</h2>{body}"
        f'<p style="color:#666;font-size:12px;">{escape(APP_TITLE)}</p></div>'
    )


def link(path: str, token: str) -> str:
    """A link into the app for a one-time token. The token goes after "#",
    which a browser never sends, so it reaches no access log; the page reads
    it from there."""
    return f"{settings.PUBLIC_ORIGIN}{path}#token={token}"


def send_code(db: Session, to: str, code: str) -> bool:
    minutes = int(CODE_TTL.total_seconds() // 60)
    text = (f"Your {APP_TITLE} sign-in code is {code}.\n\n"
            f"It works for {minutes} minutes, in the browser where you entered your password.\n"
            "If you did not try to sign in, change your password: someone else knows it.")
    html = _page("Your sign-in code", [
        f'Your sign-in code is <strong style="font-size:20px;letter-spacing:2px;">{code}</strong>.',
        f"It works for {minutes} minutes, in the browser where you entered your password.",
        "If you did not try to sign in, change your password: someone else knows it.",
    ])
    return email_digest.send_email(to, f"{APP_TITLE} sign-in code", html, db, text_body=text)


def send_reset_link(db: Session, to: str, token: str, username: str) -> bool:
    """The account is named: one address can belong to more than one account,
    and each gets its own link."""
    url = link("/reset-password", token)
    text = (f"Someone asked to reset the password of your {APP_TITLE} account {username}.\n\n"
            f"To choose a new password, open this link within 1 hour:\n{url}\n\n"
            "The link works once. If you did not ask for it, ignore this email; your password stays as it is.")
    html = _page("Reset your password", [
        f"Someone asked to reset the password of your {escape(APP_TITLE)} account "
        f"<strong>{escape(username)}</strong>.",
        f'<a href="{escape(url)}">Choose a new password</a>. The link works once, within 1 hour.',
        "If you did not ask for it, ignore this email; your password stays as it is.",
    ])
    return email_digest.send_email(to, f"Reset your {APP_TITLE} password", html, db, text_body=text)


def send_confirm_link(db: Session, to: str, token: str, digest: bool = False) -> bool:
    url = link("/confirm-email", token)
    use = "receive your digest at" if digest else "use this address for your account on"
    text = (f"Someone asked to {use} {APP_TITLE}.\n\n"
            f"To confirm, open this link within 24 hours:\n{url}\n\n"
            "The link works once. If you did not ask for it, ignore this email and nothing changes.")
    html = _page("Confirm your email address", [
        f"Someone asked to {escape(use)} {escape(APP_TITLE)}.",
        f'<a href="{escape(url)}">Confirm this address</a>. The link works once, within 24 hours.',
        "If you did not ask for it, ignore this email and nothing changes.",
    ])
    return email_digest.send_email(to, f"Confirm your {APP_TITLE} email address", html, db, text_body=text)


def send_change_notice(db: Session, to: str, new_email: str) -> bool:
    text = (f"A change of the email address on your {APP_TITLE} account to {new_email} was requested.\n\n"
            "It takes effect when the new address opens its confirmation link. If you did not ask for this, "
            "tell an administrator and change your password.")
    html = _page("Email address change requested", [
        f"A change of the email address on your {escape(APP_TITLE)} account to "
        f"<strong>{escape(new_email)}</strong> was requested.",
        "It takes effect when the new address opens its confirmation link. If you did not ask for this, "
        "tell an administrator and change your password.",
    ])
    return email_digest.send_email(to, f"{APP_TITLE} email address change", html, db, text_body=text)


def smtp_configured(db: Session) -> bool:
    """Whether the unit has a mail server and a sender address, the two things a
    sign-in email needs."""
    return bool(email_digest._get_setting(db, "smtp_host")) and bool(email_digest._get_setting(db, "smtp_from_address"))
