"""Authentication, authorization, and user management endpoints.

Provides cookie sessions, role-based access control, sign-in with an emailed
code and its limits, password policy enforcement, and full CRUD for user
accounts.
"""

import logging
from datetime import datetime
from functools import lru_cache
from ipaddress import ip_address, ip_network
from typing import Annotated

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import USER_NOT_FOUND
from app.services import api_tokens as api_tokens_service
from app.services import auth_mail, email_change, email_codes, ip_blocks, rate_limits, trusted_devices
from app.services import password_reset as password_reset_service
from app.services import sign_in_policy as policy
from app.services import permissions as permissions_service
from app.services import sessions as sessions_service
from app.services.audit_capture import set_actor
from app.database import get_db
from app.models.sign_in import EmailChange
from app.models.user import User, email_key
from app.schemas.user import (
    AdminResetPasswordRequest, ChangePasswordRequest, CodeRequest, EmailChangeRequest, LoginRequest, LoginResponse,
    ProfileUpdate, SetupRequest, TokenRequest, UserCreate, UserOut, UserUpdate,
)
from app.responses import responses

logger = logging.getLogger(__name__)

DBSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)

SESSION_ENDED = "Your session has ended. Please sign in again."


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt.

    Args:
        password: The plaintext password to hash.

    Returns:
        The bcrypt hash as a UTF-8 string.
    """
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    """Verify a plaintext password against a bcrypt hash.

    Args:
        password: The plaintext password to check.
        hashed: The stored bcrypt hash.

    Returns:
        True if the password matches the hash.
    """
    # An empty stored hash (e.g. a restore of an older backup) can never match and
    # is not a valid bcrypt salt; bcrypt.checkpw would raise on it. Fail closed.
    if not hashed:
        return False
    return bcrypt.checkpw(password.encode(), hashed.encode())


def start_session(db: Session, response: Response, request: Request, user: User,
                  trusted_until: datetime | None = None) -> None:
    """Sign ``user`` in on this browser: add a session and set its cookie. The
    caller commits. The cookie is HttpOnly, so page scripts never see it, and
    lasts as long as the browser unless the device is trusted; then it lasts
    as long as the trust. A session the browser's old cookie named ends, since
    the new cookie replaces it."""
    old = sessions_service.find_session(db, request.cookies.get(settings.session_cookie_name))
    if old is not None:
        db.delete(old)
    raw = sessions_service.create_session(db, user.id, request.headers.get("user-agent"), trusted_until)
    max_age = None
    if trusted_until is not None:
        max_age = max(0, int((policy._aware(trusted_until) - policy.now_utc()).total_seconds()))
    response.set_cookie(
        settings.session_cookie_name, raw, path="/", secure=settings.secure_cookies,
        httponly=True, samesite="lax", max_age=max_age,
    )


def _set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(name, value, path="/", secure=settings.secure_cookies, httponly=True,
                        samesite="lax", max_age=max_age)


def _drop_cookie(response: Response, name: str) -> None:
    response.delete_cookie(name, path="/", secure=settings.secure_cookies, httponly=True, samesite="lax")


def check_sign_in_origin(request: Request) -> None:
    """Refuse a sign-in from a page on another address than PUBLIC_ORIGIN.

    The cookie would be set for the address the browser used, and every later
    change from there would be refused as cross-site, so say where to go
    instead. A request with no Origin (a script) is not affected.
    """
    origin = request.headers.get("origin")
    if origin and settings.PUBLIC_ORIGIN and origin.lower() != settings.PUBLIC_ORIGIN:
        logger.warning("Sign-in refused from %r: PUBLIC_ORIGIN is %s", origin[:200], settings.PUBLIC_ORIGIN)
        raise HTTPException(400, f"This app is set up for {settings.PUBLIC_ORIGIN}; open it there.")


def clear_session_cookie(response: Response) -> None:
    """Tell the browser to drop the session cookie."""
    response.delete_cookie(
        settings.session_cookie_name, path="/", secure=settings.secure_cookies,
        httponly=True, samesite="lax",
    )


def current_session_id(request: Request) -> int | None:
    """The id of the session this request signed in with, if it used one."""
    return getattr(request.state, "session_id", None)


def user_from_session_cookie(request: Request, db: Session) -> User:
    """Resolve the session cookie to its active user, or raise 401.

    The one place the cookie is checked: a live session (not past its end or
    its idle limit) and an active account. Anything that signs a browser in
    goes through here, so an ended session is refused everywhere.
    """
    row = sessions_service.resolve_session(db, request.cookies.get(settings.session_cookie_name))
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_ENDED)
    user = db.query(User).filter(User.id == row.user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=USER_NOT_FOUND)
    request.state.session_id = row.id
    set_actor(db, user)
    return user


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: DBSession,
    request: Request,
) -> User:
    """FastAPI dependency that extracts and validates the current user.

    A request with a bearer token is signed in by that token alone: it must be
    an API token ("dum_..."), which acts as its owning user and is checked
    against its own permissions. The session cookie is never
    read then, which is what lets the cross-site check exempt such requests.
    Without one, the session cookie signs the browser in.

    Args:
        credentials: The Bearer token from the Authorization header, if any.
        db: Database session.
        request: The current request (cookie, and method/path for token scope checks).

    Returns:
        The authenticated User ORM object.

    Raises:
        HTTPException: 401 if the token or session is missing, invalid or
        ended, or the user is inactive; 403 if an API token's permissions do not
        reach the request.
    """
    if credentials:
        if credentials.credentials.startswith(api_tokens_service.TOKEN_PREFIX):
            user = api_tokens_service.authenticate_api_token(
                db, credentials.credentials, request.method, request.scope["path"]
            )
            request.state.api_token = True
            return user
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = user_from_session_cookie(request, db)
    # A signed-in session holds the role's values: no API key's caps, even on a
    # user object an earlier key request in the same database session loaded.
    user._token_caps = None
    return user


def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    """Dependency that restricts access to admin-role users only."""
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return user


NEEDS_SESSION = "This action needs a signed-in session. API tokens cannot do it."


def refuse_api_token(request: Request) -> None:
    """Refuse a request signed in by an API token: evidence actions (purge,
    legal hold release) need a person at a signed-in browser.

    Raises:
        HTTPException: 403 when the request used an API token.
    """
    if getattr(request.state, "api_token", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NEEDS_SESSION)


KEY_ON_ADMIN_ACCOUNT = ("An API key cannot create, change, sign out or remove an admin account. "
                        "Sign in to do it.")
KEY_RESETS_PASSWORD = "An API key cannot reset a password. Sign in to do it."


def refuse_key_on_admin_account(request: Request, *roles: str | None) -> None:
    """Refuse an API key acting on an admin account (any of ``roles`` is admin).

    Whatever its Users area allows, a key may never make, change or remove an
    admin: whoever held it could then sign in as an admin with no key's limits.
    """
    if getattr(request.state, "api_token", False) and "admin" in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=KEY_ON_ADMIN_ACCOUNT)


def require_session_admin(request: Request, user: Annotated[User, Depends(require_admin)]) -> User:
    """Dependency for admin actions on evidence: an admin, signed in with a
    session rather than an API token."""
    refuse_api_token(request)
    return user


def require_permission(key: str):
    """Build a dependency that allows users whose role holds the permission key.

    An unknown key denies everyone. The returned callable carries the key as
    ``permission_key``, so a route's permission can be read from its dependencies.
    """
    def check(user: Annotated[User, Depends(get_current_user)], db: DBSession) -> User:
        if not permissions_service.can(db, user, key):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to do this")
        return user

    check.permission_key = key
    return check


def _own_user_out(db: Session, user: User) -> UserOut:
    """The signed-in user's profile, with their resolved permissions."""
    user_out = UserOut.model_validate(user)
    user_out.permissions = permissions_service.resolved_for(db, user.role)
    user_out.pending_email = email_change.pending_email(db, user.id)
    return user_out


# Precomputed bcrypt hash used only to equalize timing on the missing-user login
# path so a failed login costs one bcrypt verify whether or not the user exists
# (mitigates username enumeration via response timing). Not a real credential.
_DUMMY_HASH = "$2b$12$tYed0VZP9TYZnGi8GM9ciui5Mm6TZ61SIzb5EKZewqo5gVGMFz/0"

_warned_untrusted_proxy = False
_untrusted_forwarding_peer: str | None = None


@lru_cache(maxsize=4)
def trusted_networks(spec: str) -> tuple:
    """Parse the comma-separated TRUSTED_PROXIES CIDR list (cached per value).

    A malformed entry is skipped with a warning rather than raised, so a typo in
    the setting cannot take down every login. Skipping fails safe: a proxy that
    is not recognized just has its forwarding headers ignored."""
    networks = []
    for part in (p.strip() for p in spec.split(",")):
        if not part:
            continue
        try:
            networks.append(ip_network(part, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXIES entry: %r", part)
    return tuple(networks)


def _is_trusted_proxy(host: str) -> bool:
    """True when ``host`` is an IP inside a TRUSTED_PROXIES network."""
    try:
        addr = ip_address(host)
    except ValueError:
        return False
    return any(addr in net for net in trusted_networks(settings.TRUSTED_PROXIES))


def _client_ip(request) -> str:
    """Resolve the client IP for rate limiting and the audit trail.

    Forwarding headers are believed only when the direct peer is a trusted
    proxy; otherwise anyone could claim any address and reset the login limit.
    Behind a trusted proxy, CF-Connecting-IP wins (Cloudflare's edge overwrites
    it, so a client cannot set it). Failing that, X-Forwarded-For is read from
    the right: each proxy appends the address it saw, so the leftmost entries
    are whatever the client sent and only the rightmost non-proxy hop is real.

    Args:
        request: The incoming FastAPI Request.

    Returns:
        The resolved client IP string, or "unknown" if unavailable.
    """
    peer = request.client.host if request.client else "unknown"
    if not settings.TRUST_PROXY_HEADERS:
        return peer
    if not _is_trusted_proxy(peer):
        _warn_untrusted_forwarding(request, peer)
        return peer
    return _forwarded_ip(request) or peer


def _valid_ip(value: str) -> str | None:
    """The value when it parses as an IP address, otherwise None."""
    try:
        return str(ip_address(value.strip()))
    except ValueError:
        return None


def _forwarded_ip(request) -> str | None:
    """The client address a trusted proxy reported, or None when there is no
    usable one. Header values that are not IP addresses are never returned."""
    cf = (request.headers.get("cf-connecting-ip") or "").strip()
    if cf:
        return _valid_ip(cf)
    hops = [h.strip() for h in (request.headers.get("x-forwarded-for") or "").split(",") if h.strip()]
    for hop in reversed(hops):
        if not _is_trusted_proxy(hop):
            return _valid_ip(hop)
    if hops:
        return _valid_ip(hops[0])  # every hop is on the trusted network
    return _valid_ip(request.headers.get("x-real-ip") or "")


def _warn_untrusted_forwarding(request, peer: str) -> None:
    """Note a peer that sends forwarding headers but is not trusted, the sign of
    a reverse proxy that TRUSTED_PROXIES does not name yet. Until it does, every
    client behind that proxy shares one login rate limit. The newest such peer
    is kept for the health warnings; the log says it once."""
    global _warned_untrusted_proxy, _untrusted_forwarding_peer
    if not any(request.headers.get(h) for h in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip")):
        return
    _untrusted_forwarding_peer = peer
    if _warned_untrusted_proxy:
        return
    _warned_untrusted_proxy = True
    logger.warning(
        "Forwarding headers arrived from %s, which is not in TRUSTED_PROXIES, so they are "
        "ignored and clients behind it share one rate limit. Set TRUSTED_PROXIES to that "
        "proxy's address to use the real client address.", peer)


def untrusted_forwarding_peer() -> str | None:
    """The last peer that sent forwarding headers without being trusted, since
    the app started; None when there has been none."""
    return _untrusted_forwarding_peer


def _validate_password(password: str):
    """Enforce password complexity requirements (min 12 chars, uppercase, digit).

    Args:
        password: The candidate password string.

    Raises:
        HTTPException: 400 if any policy requirement is not met.
    """
    if len(password) < 12:
        raise HTTPException(400, "Password must be at least 12 characters")
    if not any(c.isupper() for c in password):
        raise HTTPException(400, "Password must contain at least one uppercase letter")
    if not any(c.isdigit() for c in password):
        raise HTTPException(400, "Password must contain at least one number")
    # bcrypt reads only the first 72 bytes and silently ignores the rest, so a
    # longer password would be weaker than it looks. Checked when a password is
    # set, never at login, so an existing longer password still signs in.
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(400, "Password must be 72 bytes or fewer")


def _has_usable_login(db) -> bool:
    """True when at least one active user has a real (non-blank) password hash.

    Backups made before password hashes were included carry a blank
    password_hash for every user, so a database restored from one has user rows
    but no way to authenticate. That locked-out state, like a genuinely empty
    install, has no usable login and must be able to reach setup/recovery again.
    """
    return (
        db.query(User)
        .filter(User.is_active.is_(True), User.password_hash != "")
        .count()
        > 0
    )


@router.get("/setup-required")
def check_setup_required(db: DBSession):
    """Report whether initial setup or lockout recovery is needed.

    ``setup_required`` is true when no active user has a usable password: a
    genuine fresh install (no users) or a restore of an older backup with blank
    password hashes. ``recovery`` distinguishes the latter (users exist but none can log
    in) so the setup page can tell the operator to re-claim an existing admin.
    """
    usable = _has_usable_login(db)
    has_users = db.query(User).count() > 0
    return {"setup_required": not usable, "recovery": (not usable) and has_users}


def _reclaim_admin(db, username: str, password: str) -> User:
    """Restore login access to an existing admin after a blank-hash restore.

    The operator supplies the username of an administrator from the restored
    backup; we set its password and reactivate it. Other restored users keep
    their blank hashes until this admin resets them, and no default data is
    seeded because the restore already brought it back.
    """
    admin = db.query(User).filter(User.username == username).first()
    if not admin or admin.role != "admin":
        raise HTTPException(
            400,
            "Enter the username of an administrator account from the restored backup.",
        )
    admin.password_hash = hash_password(password)
    admin.password_set_at = policy.now_utc()
    admin.locked_at = None
    admin.lock_reason = None
    admin.is_active = True
    return admin


def _reactivate_admin(request, response, db, username: str, password: str) -> dict:
    """Recovery path for a locked-out (blank-hash restore) install.

    Gated on the same install token that authorized the restore -- knowing an
    admin username is not enough to take over a locked-out install. Reactivates
    the named admin, ends any sessions it had, retires the token (a usable
    login now exists), and signs the admin in on this browser.
    """
    from app.routers.backup import verify_install_token, retire_install_token
    if not verify_install_token(request.headers.get("X-Install-Token", "")):
        raise HTTPException(401, "Install token required to reactivate an administrator. Read it from the container logs or install_token.txt.")
    admin = _reclaim_admin(db, username, password)
    set_actor(db, admin)
    sessions_service.end_sessions(db, admin.id)
    from app.services.audit import log_action
    log_action(db, admin.id, admin.display_name, "reactivate", "user", admin.id, admin.display_name,
               ip_address=_client_ip(request), details="Administrator reclaimed with the install token after a restore")
    start_session(db, response, request, admin)
    db.commit()
    db.refresh(admin)
    retire_install_token()
    return {
        "user": {"id": admin.id, "username": admin.username,
                 "display_name": admin.display_name, "role": admin.role},
    }


@router.post("/setup", responses=responses(400, 401, 403))
def initial_setup(data: SetupRequest, request: Request, response: Response, db: DBSession):
    """Create the first admin, or re-claim one after a blank-hash restore.

    Allowed only while no active user has a usable password (see
    _has_usable_login). On a genuine fresh install it creates the admin and
    seeds default folders and flight purposes. When users already exist (a
    restore blanked their hashes) it instead reactivates the existing admin
    named by ``username`` and seeds nothing, since the restore already loaded
    that data. Reactivation additionally requires the X-Install-Token (host
    access), so a locked-out install cannot be seized by anyone who merely
    reaches the page and guesses an admin username. The token is retired once a
    usable login exists.
    """
    if _has_usable_login(db):
        raise HTTPException(403, "Setup already completed. Use the login page.")
    check_sign_in_origin(request)

    username = data.username.strip()
    password = data.password
    if not username or len(username) < 3:
        raise HTTPException(400, "Username must be at least 3 characters")
    _validate_password(password)

    # Post-restore recovery: reactivate an existing admin rather than seed a
    # second copy of the default data the restore already loaded.
    if db.query(User).count() > 0:
        return _reactivate_admin(request, response, db, username, password)

    # A fresh install is reachable on the network before its operator finishes
    # setup. The install token (printed to the logs, readable only with host
    # access) proves the caller is that operator and not whoever got there first.
    from app.routers.backup import verify_install_token
    if not verify_install_token(request.headers.get("X-Install-Token", "")):
        raise HTTPException(401, "Install token required to create the first administrator. Read it from the container logs or install_token.txt.")

    # The first sign-in code goes to it, so the admin cannot sign in again without it.
    email = data.email.strip() if data.email else ""
    if not email:
        raise HTTPException(400, EMAIL_REQUIRED)
    display_name = data.display_name.strip()
    org_name = data.org_name.strip()

    from app.models.setting import Setting
    from app.models.folder import Folder
    from app.models.flight import FlightPurpose
    from app.models.pilot import Pilot

    # Split display name into first/last for pilot record
    name_parts = (display_name or username).split(None, 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else ""

    # The administrator goes in first, so everything setup writes names them.
    admin = User(
        username=username,
        password_hash=hash_password(password),
        display_name=display_name or username,
        role="admin",
        email=email,
        password_set_at=policy.now_utc(),
        last_sign_in_at=policy.now_utc(),
    )
    db.add(admin)
    db.flush()
    set_actor(db, admin)

    # Create pilot record for the admin user
    pilot = Pilot(
        first_name=first_name,
        last_name=last_name,
        email=email,
        status="active",
    )
    db.add(pilot)
    db.flush()

    admin.pilot_id = pilot.id

    # Set org name if provided
    if org_name:
        db.add(Setting(key="org_name", value=org_name))

    # Persist the agency display timezone chosen during setup.
    tz = (data.timezone or "America/Chicago").strip()
    db.add(Setting(key="display_timezone", value=tz))

    # Seed default folders
    for name in ["General", "Certifications", "Insurance", "Maintenance", "Reports"]:
        db.add(Folder(name=name, is_system=True))

    # Seed default flight purposes
    DEFAULT_PURPOSES = [
        "Training", "Demonstration", "Manhunt", "Security", "Other Agency Assist",
        "Search Warrant", "Missing Person", "Photograph Request", "Map Scan",
        "CPTED", "Citizen Assist", "Fire", "Patrol", "Investigation",
        "Search & Rescue", "Surveillance", "Mapping", "Inspection", "Other",
    ]
    for i, name in enumerate(DEFAULT_PURPOSES):
        db.add(FlightPurpose(name=name, sort_order=i))

    db.flush()
    from app.services.audit import log_action
    log_action(db, admin.id, admin.display_name, "setup", "user", admin.id, admin.display_name,
               ip_address=_client_ip(request), details=f"Initial setup created administrator '{admin.username}'")
    # Signed in at once, on this browser.
    start_session(db, response, request, admin)
    db.commit()
    db.refresh(admin)
    # A usable login now exists, so the fresh-install token is no longer needed.
    from app.routers.backup import retire_install_token
    retire_install_token()

    return {
        "user": {"id": admin.id, "username": admin.username, "display_name": admin.display_name, "role": admin.role}
    }


INVALID_CREDENTIALS = "Invalid credentials"
ACCOUNT_LOCKED = ("This account is locked because it was not used for a long time. "
                  "Reset your password to unlock it.")
NO_EMAIL = ("A sign-in code is needed, but this account has no email address. "
            "Ask an administrator to add one.")
CODE_NOT_SENT = ("The sign-in code could not be emailed. Try again in a few minutes, "
                 "or tell an administrator that email is not working.")
SIGN_IN_EXPIRED = "This sign-in has expired. Sign in again to get a new code."


def _refuse(wait, message: str):
    raise HTTPException(status_code=429, detail=f"{message} Try again in {policy.wait_text(wait)}.")


def _refuse_locked(db: Session, user: User, client_ip: str) -> None:
    """403 for an account under the dormant lock, after a right password or code."""
    from app.services.audit import log_action
    set_actor(db, user)
    log_action(db, user.id, user.display_name, "login_blocked", "auth",
               ip_address=client_ip, details="Sign-in to an account locked for not being used")
    db.commit()
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ACCOUNT_LOCKED)


def _refuse_if_password_changed(db: Session, user_id: int, verified_hash: str) -> None:
    """401 when the account's password hash is no longer ``verified_hash``.

    Writes the pending session first, so on SQLite this transaction holds the
    database's write lock and reads the latest commit; on PostgreSQL the row
    lock makes a reset in flight finish first. Either way a reset either lands
    before this read and is seen, or waits for this commit and then ends the
    new session with the rest."""
    db.flush()
    current = db.query(User.password_hash).filter(User.id == user_id).with_for_update().scalar()
    if current != verified_hash:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS)


def complete_sign_in(db: Session, request: Request, response: Response, user: User,
                     trusted_until: datetime | None = None, details: str = "Successful login",
                     verified_hash: str | None = None) -> LoginResponse:
    """Start the session once every step is done, record the sign-in, and clear
    the account's failed-password counts.

    ``verified_hash`` is the password hash the sign-in was checked against. A
    password change or reset that lands between that check and this commit
    ends only the sessions that exist when it runs, so the hash is read again
    here, under the write lock the new session takes, and the sign-in is
    refused if it changed."""
    from app.services.audit import log_action
    client_ip = _client_ip(request)
    set_actor(db, user)
    start_session(db, response, request, user, trusted_until)
    if verified_hash is not None:
        _refuse_if_password_changed(db, user.id, verified_hash)
    user.last_sign_in_at = policy.now_utc()
    user.code_forced_at = None
    log_action(db, user.id, user.display_name, "login", "auth", ip_address=client_ip, details=details)
    db.commit()
    # After the commit: these take the write lock on their own connection.
    policy.clear_password_counts(user.username, policy.password_ip_key(user.username, client_ip))
    return LoginResponse(status="signed_in", user=_own_user_out(db, user))


def send_sign_in_code(db: Session, request: Request, response: Response, user: User,
                      verified_hash: str | None = None) -> LoginResponse:
    """Email a new code to the account's address and tie it to this browser.
    With ``verified_hash``, as complete_sign_in: no code for a password that
    changed since it was checked."""
    from app.services.audit import log_action
    if not (user.email or "").strip():
        set_actor(db, user)
        log_action(db, user.id, user.display_name, "login_blocked", "auth", ip_address=_client_ip(request),
                   details="Sign-in needs a code, but the account has no email address")
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NO_EMAIL)
    sent = policy.take_attempt("code_send", str(user.id))
    if not sent.ok:
        _refuse(sent.retry_after, "Too many sign-in codes were sent to this account.")
    challenge, code = email_codes.issue(db, user)
    if verified_hash is not None:
        _refuse_if_password_changed(db, user.id, verified_hash)
    db.commit()
    if not auth_mail.send_code(db, user.email, code):
        raise HTTPException(status_code=503, detail=CODE_NOT_SENT)
    _set_cookie(response, settings.sign_in_cookie_name, challenge, int(email_codes.CODE_TTL.total_seconds()))
    return LoginResponse(status="code_sent")


def _account_named(db: Session, typed: str) -> tuple[str, User | None]:
    """The account the sign-in text names, and the name its limits count under.
    Text with an @ is an email address, matched as the unique index compares
    addresses and never as a username; other text is the username, exactly.
    The limits count under the account's username however it was named, so
    naming it by address gains no extra tries."""
    if "@" in typed:
        user = db.query(User).filter(func.lower(User.email) == email_key(typed)).first()
        return (user.username if user else typed), user
    return typed, db.query(User).filter(User.username == typed).first()


@router.post("/login", response_model=LoginResponse, responses=responses(400, 401, 403, 429, 503),
             dependencies=[Depends(rate_limits.ceiling("sign-in"))])
def login(req: LoginRequest, request: Request, response: Response, db: DBSession):
    """Check a username (or the account's email address) and password, then
    sign in or email a code.

    Answers "signed_in" (the session cookie is set) or "code_sent" (the code
    went to the account's address and the next step is /login/code). Who needs
    a code: admins and supervisors always, pilots and viewers by their
    Settings switch, and any account with many failed passwords. A trusted
    device skips the code, except for an account under that last rule.

    Limits, all kept in the database: an address blocked after many failed
    passwords is refused; five password checks for one username from one
    address in 15 minutes, then 429; a wrong password counts against the
    account and the address. An account not used within the set number of
    days is locked here.
    """
    check_sign_in_origin(request)
    client_ip = _client_ip(request)
    ip_blocks.refuse_if_blocked(db, client_ip)
    name, user = _account_named(db, req.username)
    attempt = policy.take_attempt("password_ip", policy.password_ip_key(name, client_ip))
    if not attempt.ok:
        _refuse(attempt.retry_after, "Too many sign-in attempts for this account from this network.")
    from app.services.audit import log_action
    if not user or not verify_password(req.password, user.password_hash):
        # On the missing-user path run a bcrypt verify against a dummy hash so
        # both branches cost one bcrypt op (mitigates username enumeration).
        if not user:
            verify_password(req.password, _DUMMY_HASH)
        policy.count_password_failure(name)
        ip_blocks.count_ip_failure(client_ip)
        log_action(db, None, req.username, "login_failed", "auth",
                   ip_address=client_ip,
                   details=f"Failed login attempt for '{req.username}'")
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS)
    # What the password was checked against, before anything below commits.
    verified_hash = user.password_hash
    if not user.is_active:
        # Same answer as a wrong password: a distinct message would confirm the
        # password was right. The attempt is still recorded for the audit trail.
        set_actor(db, user)
        log_action(db, user.id, user.display_name, "login_blocked", "auth",
                   ip_address=client_ip, details="Login attempt to a disabled account")
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS)
    if policy.check_dormant(db, user):
        _refuse_locked(db, user, client_ip)
    trust = trusted_devices.find(db, request.cookies.get(settings.trust_cookie_name), user.id)
    # Many failed passwords marked the account: the code, whatever the role or device.
    if user.code_forced_at is not None or (trust is None and policy.role_needs_code(db, user.role)):
        return send_sign_in_code(db, request, response, user, verified_hash)
    return complete_sign_in(db, request, response, user, trust.expires_at if trust else None,
                            verified_hash=verified_hash)


@router.post("/login/code", response_model=LoginResponse, responses=responses(400, 401, 403, 429),
             dependencies=[Depends(rate_limits.ceiling("code"))])
def verify_code(req: CodeRequest, request: Request, response: Response, db: DBSession):
    """Finish a sign-in with the emailed code, in the browser that entered the
    password. Ticking "Trust this device" skips the code here for the days
    set in Settings. Ten code checks per account in 15 minutes, five per code."""
    check_sign_in_origin(request)
    challenge = request.cookies.get(settings.sign_in_cookie_name)
    row = email_codes.find(db, challenge)
    if row is None:
        raise HTTPException(status_code=400, detail=SIGN_IN_EXPIRED)
    user = db.get(User, row.user_id)
    # The password the code follows, before the commits below reload the user.
    verified_hash = user.password_hash
    attempt = policy.take_attempt("code_verify", str(user.id))
    if not attempt.ok:
        _refuse(attempt.retry_after, "Too many code attempts for this account.")
    # Read before the check commits: a resend may remove the row after that.
    code_email = row.email
    result = email_codes.check(db, row, challenge, req.code)
    if result == email_codes.USED_UP:
        raise HTTPException(status_code=400, detail="Too many wrong codes. Sign in again to get a new code.")
    if result == email_codes.WRONG:
        raise HTTPException(status_code=400, detail="That code is not right. Check the newest email and try again.")
    email_codes.end_codes(db, user.id)
    db.commit()
    client_ip = _client_ip(request)
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS)
    if policy.check_dormant(db, user):
        _refuse_locked(db, user, client_ip)
    if user.email_confirmed_at is None and code_email and code_email == user.email \
            and not email_change.address_taken(db, code_email, user.id):
        # The code reached the address, which proves it, unless another
        # account holds it (users.ux_users_email rules that out).
        user.email_confirmed_at = policy.now_utc()
    trusted_until = None
    days = policy.trusted_device_days(db)
    if req.trust_device and days > 0:
        raw, trusted_until = trusted_devices.trust(db, user.id, days)
        _set_cookie(response, settings.trust_cookie_name, raw, days * 86400)
    _drop_cookie(response, settings.sign_in_cookie_name)
    return complete_sign_in(db, request, response, user, trusted_until, "Successful login with an emailed code",
                            verified_hash=verified_hash)


@router.post("/login/resend", response_model=LoginResponse, responses=responses(400, 429, 503),
             dependencies=[Depends(rate_limits.ceiling("code"))])
def resend_code(request: Request, response: Response, db: DBSession):
    """Email a new code for the sign-in waiting in this browser; the old one stops working."""
    check_sign_in_origin(request)
    row = email_codes.find(db, request.cookies.get(settings.sign_in_cookie_name))
    if row is None:
        raise HTTPException(status_code=400, detail=SIGN_IN_EXPIRED)
    user = db.get(User, row.user_id)
    if not user.is_active:
        raise HTTPException(status_code=400, detail=SIGN_IN_EXPIRED)
    return send_sign_in_code(db, request, response, user)


@router.post("/logout")
def logout(request: Request, response: Response, db: DBSession):
    """Sign out of this browser: end the session its cookie names and drop the
    cookie. Other devices stay signed in ("Sign out other devices" ends them).

    Needs no live session, so the idle lock can end one the server has already
    timed out, and always answers 200.
    """
    row = sessions_service.find_session(db, request.cookies.get(settings.session_cookie_name))
    if row is not None:
        from app.services.audit import log_action
        user = db.get(User, row.user_id)
        if user:
            set_actor(db, user)
            log_action(db, user.id, user.display_name, "logout", "auth", details="Signed out of this device")
        db.delete(row)
        db.commit()
    clear_session_cookie(response)
    return {"ok": True}


EMAIL_REQUIRED = "An email address is required: sign-in codes and reset links go to it."
EMAIL_TAKEN = "Another account already uses this email address."
LINK_NOT_SENT = "The confirmation link could not be emailed. Check the address, or try again later."
LINK_USED = "This link has expired or was already used. Ask for a new one."


WRONG_PASSWORD = "Current password is incorrect"


def check_own_password(request: Request, user: User, password: str | None) -> str:
    """Check the signed-in user's own password before a change that needs it,
    under the sign-in limits, so a stolen session cannot guess it. Returns the
    per-address key to clear once the change is made."""
    key = policy.password_ip_key(user.username, _client_ip(request))
    attempt = policy.take_attempt("password_ip", key)
    if not attempt.ok:
        _refuse(attempt.retry_after, "Too many password attempts.")
    if not verify_password(password or "", user.password_hash):
        policy.count_password_failure(user.username)
        raise HTTPException(status_code=400, detail=WRONG_PASSWORD)
    return key


def start_email_change(db: Session, user: User, new_email: str, actor: User | None = None) -> None:
    """Send a confirmation link to the new address and a notice to the old one.
    The address changes only when the link is opened. Commits."""
    from app.services.audit import log_action
    actor = actor or user
    if email_change.address_taken(db, new_email, user.id):
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
    token = email_change.start(db, user, new_email)
    log_action(db, actor.id, actor.display_name, "request_email_change", "user", user.id, user.username,
               details="Confirmation link sent to the new address")
    db.commit()
    if not auth_mail.send_confirm_link(db, new_email, token):
        raise HTTPException(status_code=503, detail=LINK_NOT_SENT)
    old = (user.email or "").strip()
    if old and old.lower() != new_email.lower():
        auth_mail.send_change_notice(db, old, new_email)


@router.get("/me", response_model=UserOut)
def get_me(user: Annotated[User, Depends(get_current_user)], db: DBSession):
    """Return the currently authenticated user's profile and resolved permissions."""
    return _own_user_out(db, user)


@router.patch("/me", response_model=UserOut, responses=responses(400, 403, 409, 503))
def update_me(data: ProfileUpdate, request: Request, user: Annotated[User, Depends(get_current_user)],
              db: DBSession):
    """Update the current user's own profile (theme, email). Only an admin may
    change a display name; sending the current one back is accepted. A new
    email address needs the current password, and is not applied here: a link
    goes to it, and it takes effect when the link is opened (``pending_email``
    shows it meanwhile)."""
    from app.services.audit import compute_changes, log_action
    if data.display_name is not None and data.display_name != user.display_name and user.role != "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can change a display name")
    new_email = (data.email or "").strip() if data.email is not None else None
    if new_email == "" and user.email:
        raise HTTPException(status_code=400, detail=EMAIL_REQUIRED)
    # A blank email and the current one change nothing.
    changing_email = bool(new_email) and new_email != (user.email or "")
    password_key = check_own_password(request, user, data.current_password) if changing_email else None
    updates = {k: v for k, v in (("theme", data.theme), ("display_name", data.display_name)) if v is not None}
    # Theme is a display preference, not worth a trail entry.
    changes = compute_changes(user, updates, ["display_name"])
    for key, value in updates.items():
        setattr(user, key, value)
    # Layouts are display preferences too; a sent null clears one back to the default.
    for field in ("dashboard_layout", "analytics_layout"):
        if field in data.model_fields_set:
            layout = getattr(data, field)
            setattr(user, field, layout.model_dump() if layout else None)
    if changes:
        log_action(db, user.id, user.display_name, "update", "user", user.id, user.display_name, changes=changes)
    db.commit()
    if changing_email:
        start_email_change(db, user, new_email)
        policy.clear_attempts("password_ip", password_key)
    db.refresh(user)
    return _own_user_out(db, user)


@router.post("/email-change", response_model=UserOut, responses=responses(400, 409, 503))
def request_email_change(data: EmailChangeRequest, request: Request,
                         user: Annotated[User, Depends(get_current_user)], db: DBSession):
    """Send a confirmation link for an address: a new one (with the current
    password), or the current one while it is not confirmed yet."""
    new_email = (data.email or "").strip()
    if not new_email:
        raise HTTPException(status_code=400, detail=EMAIL_REQUIRED)
    current = new_email == (user.email or "")
    if current and user.email_confirmed_at is not None:
        raise HTTPException(status_code=400, detail="This address is already confirmed.")
    password_key = None if current else check_own_password(request, user, data.current_password)
    start_email_change(db, user, new_email)
    if password_key:
        policy.clear_attempts("password_ip", password_key)
    db.refresh(user)
    return _own_user_out(db, user)


@router.post("/email-change/confirm", responses=responses(400, 409, 429),
             dependencies=[Depends(rate_limits.ceiling("link"))])
def confirm_email_change(data: TokenRequest, request: Request, db: DBSession):
    """Open a confirmation link: the new address takes effect and counts as
    confirmed. Every other session of the account ends and no device stays
    trusted. Works signed in or not, since the link may be opened anywhere."""
    check_sign_in_origin(request)
    row = email_change.find(db, data.token)
    if row is None:
        raise HTTPException(status_code=400, detail=LINK_USED)
    keep = None
    current = sessions_service.find_session(db, request.cookies.get(settings.session_cookie_name))
    if current is not None and current.user_id == row.user_id:
        keep = current.id
    purpose = row.purpose
    try:
        user, ended = email_change.confirm(db, row, keep)
    except email_change.AddressInUse:
        db.rollback()  # The link stays usable.
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN + " Ask an administrator to change one of them, "
                                                                  "then open this link again.") from None
    db.commit()
    if user is None:
        raise HTTPException(status_code=400, detail=LINK_USED)
    what = "digest address" if purpose == email_change.DIGEST else "email address"
    return {"ok": True, "message": f"Your {what} is confirmed.", "sessions_ended": ended}


@router.post("/users", response_model=UserOut, responses=responses(409))
def create_user(data: UserCreate, request: Request, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Create a new user account. Admin only.

    Args:
        data: New user details (username, password, role, etc.).
        admin: The authenticated admin performing the action.
        db: Database session.

    Returns:
        The newly created user profile.
    """
    from app.services.audit import log_action
    refuse_key_on_admin_account(request, data.role)
    _validate_password(data.password)
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=409, detail="Username already exists")
    if email_change.address_taken(db, data.email, None):
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        display_name=data.display_name,
        role=data.role,
        pilot_id=data.pilot_id,
        email=data.email,
        password_set_at=policy.now_utc(),
    )
    db.add(user)
    db.flush()
    log_action(db, admin.id, admin.display_name, "create", "user", user.id, user.display_name, details=f"Created user '{user.username}' with role '{user.role}'")
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/users", response_model=list[UserOut])
def list_users(admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """List all user accounts, with any address waiting for its link. Admin only."""
    pending = {row.user_id: row.new_email for row in db.query(EmailChange).filter(
        EmailChange.purpose == email_change.ACCOUNT, EmailChange.expires_at > policy.now_utc())}
    return [UserOut.model_validate(u).model_copy(update={"pending_email": pending.get(u.id)})
            for u in db.query(User).all()]


@router.post("/change-password", responses=responses(400, 429))
def change_password(req: ChangePasswordRequest, request: Request, response: Response,
                    user: Annotated[User, Depends(get_current_user)], db: DBSession):
    """Change the current user's own password after verifying the old one.

    Ends every session of the account, this one included, forgets every
    trusted device, and signs this browser in again on a new session, so a
    stolen cookie stops working and this device carries on. The check counts
    under the sign-in limits, so a stolen session cannot guess the password.
    """
    from app.services.audit import log_action
    key = check_own_password(request, user, req.current_password)
    _validate_password(req.new_password)
    user.password_hash = hash_password(req.new_password)
    password_reset_service.after_password_set(db, user)
    start_session(db, response, request, user)
    log_action(db, user.id, user.display_name, "password_change", "user", user.id, user.display_name)
    db.commit()
    policy.clear_attempts("password_ip", key)
    return {"ok": True, "message": "Password changed successfully"}


def _apply_user_change(target, changes: dict, field: str, new) -> None:
    """Record and apply a changed scalar field on a user, in the same audit-log
    shape as the flight/pilot/vehicle edits. No-op when new is None or unchanged."""
    from app.services.audit import _fmt_change
    old = getattr(target, field)
    if new is not None and new != old:
        changes[field] = _fmt_change(old, new)
        setattr(target, field, new)


def _apply_pilot_link(target, changes: dict, data, db) -> None:
    """Update the linked pilot (0 clears it) and auto-fill the user's email from
    the linked pilot when the user has none. Records the pilot_id change and
    any email it fills in."""
    if data.pilot_id is None:
        return
    from app.services.audit import _fmt_change
    new_pid = data.pilot_id if data.pilot_id != 0 else None
    if new_pid != target.pilot_id:
        changes["pilot_id"] = _fmt_change(target.pilot_id, new_pid)
    target.pilot_id = new_pid
    if target.pilot_id and not target.email:
        from app.models.pilot import Pilot
        pilot = db.query(Pilot).filter(Pilot.id == target.pilot_id).first()
        if pilot and pilot.email:
            # Recorded, so the new address ends the user's sessions like any
            # other email change.
            changes["email"] = _fmt_change(target.email, pilot.email)
            target.email = pilot.email


def _removes_last_admin(db, target: User, data: UserUpdate) -> bool:
    """True when this update would demote or deactivate the only remaining
    active admin, leaving no one able to manage users or restore access."""
    if target.role != "admin" or not target.is_active:
        return False
    demoted = data.role is not None and data.role != "admin"
    deactivated = data.is_active is False
    if not (demoted or deactivated):
        return False
    others = (
        db.query(User)
        .filter(User.role == "admin", User.is_active.is_(True), User.id != target.id)
        .count()
    )
    return others == 0


def _admin_email_change(target: User, changes: dict, email: str | None) -> str | None:
    """Apply an admin's new address for a user. A confirmed address stays until
    the new one opens its link: that new address is returned, for the caller
    to send the link once the rest is saved. One never confirmed is replaced
    at once. An address cannot be blanked."""
    if email is None:
        return None
    new_email = email.strip()
    if not new_email:
        if target.email:
            raise HTTPException(status_code=400, detail=EMAIL_REQUIRED)
        return None
    if target.email_confirmed_at is None:
        _apply_user_change(target, changes, "email", new_email)
        return None
    return new_email if new_email != target.email else None


def _end_access_after_change(db: Session, target: User, changes: dict, keep_session_id: int | None) -> None:
    """A role, active or email change takes effect now, not when the user's
    sessions run out; ``keep_session_id`` (an admin editing themselves) stays,
    as an ordinary session when trusted devices are forgotten. Deactivation and
    a new address also forget trusted devices and end waiting codes, so the next
    sign-in needs a code at the current address. A new address set here also
    ends every confirmation link still waiting for the account: an older one
    would otherwise put back the address it was sent to."""
    if changes.keys() & {"role", "is_active", "email"}:
        sessions_service.end_sessions(db, target.id, keep_id=keep_session_id)
    if "email" in changes or ("is_active" in changes and not target.is_active):
        trusted_devices.forget(db, target.id)
        sessions_service.end_trust(db, keep_session_id)
        email_codes.end_codes(db, target.id)
    if "email" in changes:
        email_change.end_pending(db, target.id)


def _revoke_tokens_after_change(db: Session, target: User, changes: dict, admin: User) -> None:
    """A token works only for an active admin, so deactivating or demoting its
    owner revokes it for good, in the same transaction as the change."""
    if "is_active" in changes and not target.is_active:
        api_tokens_service.revoke_owner_tokens(db, target, admin, "owner deactivated")
    elif "role" in changes and target.role != "admin":
        api_tokens_service.revoke_owner_tokens(db, target, admin, "owner is no longer an admin")


@router.patch("/users/{user_id}", response_model=UserOut, responses=responses(400, 404, 409, 503))
def update_user(user_id: int, data: UserUpdate, request: Request, admin: Annotated[User, Depends(require_admin)],
                db: DBSession):
    """Update a user's profile, role, or active status. Admin only.

    An account whose address is confirmed keeps it until the new one opens its
    confirmation link (``pending_email`` shows it meanwhile). An address that
    was never confirmed is replaced at once and confirmed by the next sign-in
    code sent to it.
    """
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    refuse_key_on_admin_account(request, target.role, data.role)
    # The Users page does not offer it either: an admin demoting or disabling
    # themselves locks themselves out mid-session.
    if target.id == admin.id and (
        (data.role is not None and data.role != target.role)
        or (data.is_active is not None and data.is_active != target.is_active)
    ):
        raise HTTPException(status_code=400, detail="You cannot change your own role or active status")
    if _removes_last_admin(db, target, data):
        raise HTTPException(status_code=400, detail="Cannot demote or deactivate the last active administrator")
    # Field-level changes recorded as a dict so the audit log renders consistently.
    # Order matters: the pilot link may auto-fill email before an explicit email
    # value (if any) overrides it, matching the original sequence.
    changes: dict = {}
    _apply_user_change(target, changes, "display_name", data.display_name)
    _apply_user_change(target, changes, "role", data.role)
    _apply_user_change(target, changes, "is_active", data.is_active)
    _apply_pilot_link(target, changes, data, db)
    confirmed_change = _admin_email_change(target, changes, data.email)
    for address in (target.email if "email" in changes else None, confirmed_change):
        if address and email_change.address_taken(db, address, target.id):
            raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
    _end_access_after_change(db, target, changes, current_session_id(request) if target.id == admin.id else None)
    if changes:
        log_action(db, admin.id, admin.display_name, "update", "user", target.id,
                   target.username, changes=changes)
    _revoke_tokens_after_change(db, target, changes, admin)
    db.commit()
    if confirmed_change:
        start_email_change(db, target, confirmed_change, actor=admin)
    db.refresh(target)
    out = UserOut.model_validate(target)
    out.pending_email = email_change.pending_email(db, target.id)
    return out


@router.post("/users/{user_id}/reset-password", responses=responses(404))
def admin_reset_password(user_id: int, req: AdminResetPasswordRequest, request: Request,
                         admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Reset another user's password without requiring the old one. Admin only,
    signed in: an API key never sets a password someone could then sign in with."""
    from app.services.audit import log_action
    if getattr(request.state, "api_token", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=KEY_RESETS_PASSWORD)
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    _validate_password(req.new_password)
    target.password_hash = hash_password(req.new_password)
    # Every session ends, no device stays trusted, and a dormant lock clears.
    password_reset_service.after_password_set(db, target)
    # The old password may be known to someone else; its API keys go too.
    api_tokens_service.revoke_owner_tokens(db, target, admin, "password reset")
    log_action(db, admin.id, admin.display_name, "password_reset", "user", target.id,
               target.username, details=f"Password reset by {admin.username} for {target.username}")
    db.commit()
    return {"ok": True, "message": f"Password reset for {target.username}"}


@router.post("/users/{user_id}/end-sessions", responses=responses(404))
def admin_end_sessions(user_id: int, request: Request, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Sign a user out of every device and forget its trusted devices. Admin only, audited."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    refuse_key_on_admin_account(request, target.role)
    ended = sessions_service.end_sessions(db, target.id)
    # A device that stayed trusted would skip the code at the next sign-in.
    trusted_devices.forget(db, target.id)
    log_action(db, admin.id, admin.display_name, "sessions_ended", "user", target.id, target.username,
               details=f"Signed out of every device by {admin.username} ({ended} sessions)")
    db.commit()
    return {"ok": True, "sessions_ended": ended}


@router.post("/users/{user_id}/confirm-link", response_model=UserOut, responses=responses(400, 404, 503))
def send_confirm_link(user_id: int, request: Request, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Email a confirmation link to a user's address that is not confirmed
    yet. Admin only, audited. Opening it confirms the address; nothing else
    changes."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    refuse_key_on_admin_account(request, target.role)
    if not (target.email or "").strip():
        raise HTTPException(status_code=400, detail="This user has no email address. Add one first.")
    if target.email_confirmed_at is not None:
        raise HTTPException(status_code=400, detail="This address is already confirmed.")
    start_email_change(db, target, target.email, actor=admin)
    db.refresh(target)
    return UserOut.model_validate(target).model_copy(update={"pending_email": email_change.pending_email(db, target.id)})


USER_HAS_HISTORY = "This user has history in the system and cannot be deleted. Deactivate the account instead."


@router.delete("/users/{user_id}", responses=responses(400, 404, 409))
def delete_user(user_id: int, request: Request, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Permanently delete a user account. Admin only. Cannot delete self."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    refuse_key_on_admin_account(request, target.role)
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    target_name = target.display_name
    target_username = target.username
    try:
        db.delete(target)
        log_action(db, admin.id, admin.display_name, "delete", "user", user_id, target_name, details=f"Deleted user '{target_username}'")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=USER_HAS_HISTORY)
    return {"ok": True}
