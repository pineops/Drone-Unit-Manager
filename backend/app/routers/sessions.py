# Ported from pineops/signal90 src/domain/users/own-sessions.ts at a4c206d.
"""The signed-in user's own sessions: list them, end one, end the others.

API tokens never reach these routes (/api/auth is outside every token scope),
so the caller always signed in with a session cookie.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.deps import CurrentUser, DBSession
from app.models.user_session import UserSession
from app.responses import responses
from app.routers.auth import clear_session_cookie, current_session_id
from app.config import settings
from app.services import sessions as sessions_service
from app.services import trusted_devices
from app.services.audit import log_action

router = APIRouter(prefix="/api/auth/sessions", tags=["auth"])

SESSION_NOT_FOUND = "Session not found"


class SessionOut(BaseModel):
    """One open sign-in, as the user's own list shows it. No address."""
    id: int
    label: str
    created_at: datetime
    last_seen_at: datetime
    current: bool


@router.get("", response_model=list[SessionOut])
def list_own_sessions(request: Request, user: CurrentUser, db: DBSession):
    """The user's open sign-ins, this one first, then newest first."""
    current = current_session_id(request)
    return [
        SessionOut(id=s.id, label=s.label, created_at=s.created_at, last_seen_at=s.last_seen_at,
                   current=s.id == current)
        for s in sessions_service.live_sessions(db, user.id, current)
    ]


@router.delete("/{session_id}", responses=responses(404))
def end_own_session(session_id: int, request: Request, response: Response, user: CurrentUser, db: DBSession):
    """End one of the user's own sign-ins. Another user's session answers the
    same as a missing one. Ending this one also drops its cookie."""
    row = db.query(UserSession).filter(UserSession.id == session_id, UserSession.user_id == user.id).first()
    if row is None:
        raise HTTPException(404, SESSION_NOT_FOUND)
    current = row.id == current_session_id(request)
    log_action(db, user.id, user.display_name, "logout", "auth",
               details="Signed out of this device" if current else f"Signed out of {row.label}")
    db.delete(row)
    db.commit()
    if current:
        clear_session_cookie(response)
    return {"ok": True}


@router.post("/end-others")
def end_other_sessions(request: Request, response: Response, user: CurrentUser, db: DBSession):
    """End every sign-in of the user but this one, and forget every trusted
    device, this one included, so a lost device needs the emailed code again;
    this session, if trusted, lasts only the normal time. Audited."""
    ended = sessions_service.end_sessions(db, user.id, keep_id=current_session_id(request))
    trusted_devices.forget(db, user.id)
    # This browser was trusted too: its session now lasts only the normal time.
    sessions_service.end_trust(db, current_session_id(request))
    response.delete_cookie(settings.trust_cookie_name, path="/", secure=settings.secure_cookies, httponly=True,
                           samesite="lax")
    log_action(db, user.id, user.display_name, "sign_out_others", "auth",
               details=f"Signed out of {ended} other devices")
    db.commit()
    return {"ok": True, "sessions_ended": ended}
