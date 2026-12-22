"""Sign test users in the way a browser is signed in: a session row and its cookie.

Uses ``app.database.SessionLocal`` at call time, which the conftest ``_engines``
fixture points at the test database, so call these from a test or a fixture
that depends on it (any user fixture does).
"""

from app import database
from app.config import settings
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
