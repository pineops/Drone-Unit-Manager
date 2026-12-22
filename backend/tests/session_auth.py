"""Sign test users in the way a browser is signed in: a session row and its cookie.

Uses ``app.database.SessionLocal`` at call time, which the conftest ``_engines``
fixture points at the test database, so call these from a test or a fixture
that depends on it (any user fixture does).
"""

import re
from unittest import mock

from app import database
from app.config import settings
from app.models.setting import Setting
from app.models.user import User
from app.services import email_digest
from app.services.sessions import create_session


def session_cookie(user_or_id) -> str:
    """Start a session for the user and return the raw cookie value."""
    user_id = getattr(user_or_id, "id", user_or_id)
    db = database.SessionLocal()
    try:
        raw = create_session(db, user_id, "pytest")
        db.commit()
        return raw
    finally:
        db.close()


def cookie_headers(raw: str) -> dict:
    """Headers that send ``raw`` as the session cookie from this site."""
    return {"Cookie": f"{settings.session_cookie_name}={raw}", "Origin": settings.PUBLIC_ORIGIN}


def session_headers(user_or_id) -> dict:
    """Headers for a new session of the user, sent from this site."""
    return cookie_headers(session_cookie(user_or_id))


def response_cookie(response) -> str | None:
    """The session cookie value a response set, if it set one."""
    return response.cookies.get(settings.session_cookie_name)


# Signing in through the API, emailed code included --------------------------

LOGIN_URL = "/api/auth/login"
CODE_URL = "/api/auth/login/code"
_CODE_RE = re.compile(r"sign-in code is (\d{6})")


class Mailbox:
    """Captures what the app emails instead of sending it. Use as a context
    manager, or call ``install(monkeypatch)``."""

    def __init__(self):
        self.sent: list[dict] = []
        self._patch = None

    def _send(self, to_address, subject, html_body, db, text_body=None):
        self.sent.append({"to": to_address, "subject": subject, "html": html_body, "text": text_body or ""})
        return True

    def install(self, monkeypatch) -> "Mailbox":
        monkeypatch.setattr(email_digest, "send_email", self._send)
        return self

    def __enter__(self):
        self._patch = mock.patch.object(email_digest, "send_email", self._send)
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self._patch.stop()

    def last_code(self) -> str | None:
        for mail in reversed(self.sent):
            found = _CODE_RE.search(mail["text"])
            if found:
                return found.group(1)
        return None

    def last_token(self) -> str | None:
        for mail in reversed(self.sent):
            found = re.search(r"\?token=([A-Za-z0-9_-]+)", mail["text"])
            if found:
                return found.group(1)
        return None


def ready_for_codes(username: str, email: str | None = None) -> None:
    """Give the user an email address and the unit a mail server, so a sign-in
    code can go out."""
    db = database.SessionLocal()
    try:
        for key, value in (("smtp_host", "mail.example.test"), ("smtp_from_address", "unit@example.test")):
            if db.get(Setting, key) is None:
                db.add(Setting(key=key, value=value))
        user = db.query(User).filter(User.username == username).first()
        if user is not None and not user.email:
            user.email = email or f"{username}@example.test"
        db.commit()
    finally:
        db.close()


def challenge_headers(response, headers: dict | None = None) -> dict:
    """``headers`` with the sign-in challenge cookie ``response`` set added,
    so the code step works even when the caller sends its own Cookie header."""
    out = dict(headers or {})
    challenge = response.cookies.get(settings.sign_in_cookie_name)
    if challenge:
        pair = f"{settings.sign_in_cookie_name}={challenge}"
        out["Cookie"] = f"{out['Cookie']}; {pair}" if out.get("Cookie") else pair
    return out


def sign_in(client, username: str, password: str, headers: dict | None = None, trust_device: bool = False):
    """Sign in through the API the way the sign-in page does: the password,
    then the emailed code when one is asked for. Returns the last response."""
    ready_for_codes(username)
    with Mailbox() as box:
        resp = client.post(LOGIN_URL, headers=headers, json={"username": username, "password": password})
        if resp.status_code != 200 or resp.json().get("status") != "code_sent":
            return resp
        return client.post(CODE_URL, headers=challenge_headers(resp, headers),
                           json={"code": box.last_code(), "trust_device": trust_device})
