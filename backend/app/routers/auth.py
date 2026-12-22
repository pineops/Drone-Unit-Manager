"""Authentication, authorization, and user management endpoints.

Provides cookie sessions, role-based access control, rate-limited login,
password policy enforcement, and full CRUD for user accounts.
"""

import logging
from collections import defaultdict
from functools import lru_cache
from ipaddress import ip_address, ip_network
from time import time
from typing import Annotated

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import USER_NOT_FOUND
from app.services import api_tokens as api_tokens_service
from app.services import permissions as permissions_service
from app.services import sessions as sessions_service
from app.services.audit_capture import set_actor
from app.database import get_db
from app.models.user import User
from app.schemas.user import LoginRequest, LoginResponse, UserOut, UserCreate, UserUpdate, ProfileUpdate, ChangePasswordRequest, AdminResetPasswordRequest, SetupRequest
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


def start_session(db: Session, response: Response, request: Request, user: User) -> None:
    """Sign ``user`` in on this browser: add a session and set its cookie. The
    caller commits. The cookie is HttpOnly, so page scripts never see it, and
    lasts as long as the browser unless the device is trusted. A session the
    browser's old cookie named ends, since the new cookie replaces it."""
    old = sessions_service.find_session(db, request.cookies.get(settings.session_cookie_name))
    if old is not None:
        db.delete(old)
    raw = sessions_service.create_session(db, user.id, request.headers.get("user-agent"))
    response.set_cookie(
        settings.session_cookie_name, raw, path="/", secure=settings.secure_cookies,
        httponly=True, samesite="lax",
    )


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
    against its read-only flag and area scopes. The session cookie is never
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
        ended, or the user is inactive; 403 if an API token is out of scope.
    """
    if credentials:
        if credentials.credentials.startswith(api_tokens_service.TOKEN_PREFIX):
            return api_tokens_service.authenticate_api_token(
                db, credentials.credentials, request.method, request.scope["path"]
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return user_from_session_cookie(request, db)


def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    """Dependency that restricts access to admin-role users only."""
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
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
    return user_out


# Precomputed bcrypt hash used only to equalize timing on the missing-user login
# path so a failed login costs one bcrypt verify whether or not the user exists
# (mitigates username enumeration via response timing). Not a real credential.
_DUMMY_HASH = "$2b$12$tYed0VZP9TYZnGi8GM9ciui5Mm6TZ61SIzb5EKZewqo5gVGMFz/0"

# In-memory rate limiter for login attempts (per IP, sliding window)
_login_attempts = defaultdict(list)  # ip -> [timestamps]
_RATE_LIMIT = 5  # max attempts per window
_RATE_WINDOW = 60  # window size in seconds
_last_sweep = 0.0  # last time expired buckets were swept (monotonic-ish wall clock)

# Per-account lockout, in two tiers. Failures are counted per username and
# client address, so someone who only knows a username cannot lock the real
# user out from the user's own address. A higher count across all addresses
# still caps a distributed guesser who tries one password per address.
_failed_by_user_ip = defaultdict(list)  # (lowercased username, client ip) -> [failure timestamps]
_failed_by_account = defaultdict(list)  # lowercased username -> [failure timestamps]
_USER_FAIL_LIMIT = 10  # failures from one address before that address is locked out of the account
_ACCOUNT_FAIL_LIMIT = 50  # failures from all addresses before the account locks everywhere
_USER_FAIL_WINDOW = 900  # 15 minutes, both the counting window and the lock
_USER_FAIL_MAX_KEYS = 5000  # prune expired entries past this many keys


_warned_untrusted_proxy = False


@lru_cache(maxsize=4)
def _trusted_networks(spec: str) -> tuple:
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
    return any(addr in net for net in _trusted_networks(settings.TRUSTED_PROXIES))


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
    """Log once when forwarding headers arrive from a peer that is not trusted,
    the sign of a reverse proxy that TRUSTED_PROXIES does not name yet. Until
    it does, every client behind that proxy shares one login rate limit."""
    global _warned_untrusted_proxy
    if _warned_untrusted_proxy:
        return
    if any(request.headers.get(h) for h in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip")):
        _warned_untrusted_proxy = True
        logger.warning(
            "Forwarding headers arrived from %s, which is not in TRUSTED_PROXIES, so they are "
            "ignored and clients behind it share one rate limit. Set TRUSTED_PROXIES to that "
            "proxy's address to use the real client address.", peer)


def _check_rate_limit(request):
    """Enforce per-IP login rate limiting using a sliding time window.

    Args:
        request: The incoming FastAPI Request (used to extract client IP).

    Raises:
        HTTPException: 429 if the IP has exceeded the allowed attempts.
    """
    global _last_sweep
    ip = _client_ip(request)
    now = time()
    # Sweep fully-expired buckets at most once per window to bound dict growth.
    if now - _last_sweep > _RATE_WINDOW:
        for k in [k for k, ts in _login_attempts.items()
                  if not any(now - t < _RATE_WINDOW for t in ts)]:
            del _login_attempts[k]
        _last_sweep = now
    # Prune expired timestamps outside the current window
    _login_attempts[ip] = [t for t in _login_attempts[ip] if now - t < _RATE_WINDOW]
    if len(_login_attempts[ip]) >= _RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
    _login_attempts[ip].append(now)


def _recent_failures(bucket: dict, key, now: float) -> list:
    """Failure timestamps for ``key`` in ``bucket`` still inside the lockout window."""
    return [t for t in bucket.get(key, []) if now - t < _USER_FAIL_WINDOW]


def _check_account_lock(username: str, ip: str) -> None:
    """Refuse the attempt, before any password check, while this address is
    locked out of the account, or the account is locked everywhere.

    Raises:
        HTTPException: 429 while the account is locked.
    """
    name, now = username.strip().lower(), time()
    if (len(_recent_failures(_failed_by_user_ip, (name, ip), now)) >= _USER_FAIL_LIMIT
            or len(_recent_failures(_failed_by_account, name, now)) >= _ACCOUNT_FAIL_LIMIT):
        raise HTTPException(status_code=429, detail="Too many failed attempts for this account. Try again later.")


def _record_failure(username: str, ip: str) -> None:
    """Count a failed login against ``username`` from ``ip`` and against the account."""
    name, now = username.strip().lower(), time()
    for bucket, key in ((_failed_by_user_ip, (name, ip)), (_failed_by_account, name)):
        if len(bucket) > _USER_FAIL_MAX_KEYS:
            for old in [k for k in bucket if not _recent_failures(bucket, k, now)]:
                del bucket[old]
        bucket[key] = _recent_failures(bucket, key, now) + [now]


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

    display_name = data.display_name.strip()
    org_name = data.org_name.strip()

    from app.models.setting import Setting
    from app.models.folder import Folder
    from app.models.flight import FlightPurpose
    from app.models.pilot import Pilot

    email = data.email.strip() if data.email else ""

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
        email=email or None,
    )
    db.add(admin)
    db.flush()
    set_actor(db, admin)

    # Create pilot record for the admin user
    pilot = Pilot(
        first_name=first_name,
        last_name=last_name,
        email=email or None,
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


@router.post("/login", response_model=LoginResponse, responses=responses(400, 401, 403))
def login(req: LoginRequest, request: Request, response: Response, db: DBSession):
    """Authenticate a user with username and password.

    Applies rate limiting, logs success/failure to the audit trail, and on
    success starts a session and sets its cookie.

    Args:
        req: Login credentials (username, password).
        request: FastAPI request (for rate-limit IP extraction).
        response: Carries the session cookie.
        db: Database session.

    Returns:
        LoginResponse with the user profile.
    """
    check_sign_in_origin(request)
    _check_rate_limit(request)
    client_ip = _client_ip(request)
    _check_account_lock(req.username, client_ip)
    from app.services.audit import log_action
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        # On the missing-user path run a bcrypt verify against a dummy hash so
        # both branches cost one bcrypt op (mitigates username enumeration).
        if not user:
            verify_password(req.password, _DUMMY_HASH)
        _record_failure(req.username, client_ip)
        log_action(db, None, req.username, "login_failed", "auth",
                   ip_address=client_ip,
                   details=f"Failed login attempt for '{req.username}'")
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        # Same answer as a wrong password: a distinct message would confirm the
        # password was right. The attempt is still recorded for the audit trail.
        set_actor(db, user)
        log_action(db, user.id, user.display_name, "login_blocked", "auth",
                   ip_address=client_ip, details="Login attempt to a disabled account")
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    _failed_by_user_ip.pop((req.username.strip().lower(), client_ip), None)
    set_actor(db, user)
    start_session(db, response, request, user)
    log_action(db, user.id, user.display_name, "login", "auth",
               ip_address=client_ip, details="Successful login")
    db.commit()
    return LoginResponse(user=_own_user_out(db, user))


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


@router.get("/me", response_model=UserOut)
def get_me(user: Annotated[User, Depends(get_current_user)], db: DBSession):
    """Return the currently authenticated user's profile and resolved permissions."""
    return _own_user_out(db, user)


@router.patch("/me", response_model=UserOut, responses=responses(403))
def update_me(data: ProfileUpdate, request: Request, user: Annotated[User, Depends(get_current_user)],
              db: DBSession):
    """Update the current user's own profile (theme, email). Only an admin may
    change a display name; sending the current one back is accepted. A new
    email address ends the account's other sessions."""
    from app.services.audit import compute_changes, log_action
    if data.display_name is not None and data.display_name != user.display_name and user.role != "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can change a display name")
    updates = {k: v for k, v in (("theme", data.theme), ("display_name", data.display_name),
                                 ("email", data.email)) if v is not None}
    # A blank email and no email are the same: saving the profile unchanged must
    # not end the other sessions or write a change.
    if "email" in updates and (updates["email"] or None) == (user.email or None):
        del updates["email"]
    # Theme is a display preference, not worth a trail entry.
    changes = compute_changes(user, updates, ["display_name", "email"])
    for key, value in updates.items():
        setattr(user, key, value)
    # Layouts are display preferences too; a sent null clears one back to the default.
    for field in ("dashboard_layout", "analytics_layout"):
        if field in data.model_fields_set:
            layout = getattr(data, field)
            setattr(user, field, layout.model_dump() if layout else None)
    if "email" in changes:
        sessions_service.end_sessions(db, user.id, keep_id=current_session_id(request))
    if changes:
        log_action(db, user.id, user.display_name, "update", "user", user.id, user.display_name, changes=changes)
    db.commit()
    db.refresh(user)
    return _own_user_out(db, user)


@router.post("/users", response_model=UserOut, responses=responses(409))
def create_user(data: UserCreate, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Create a new user account. Admin only.

    Args:
        data: New user details (username, password, role, etc.).
        admin: The authenticated admin performing the action.
        db: Database session.

    Returns:
        The newly created user profile.
    """
    from app.services.audit import log_action
    _validate_password(data.password)
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=409, detail="Username already exists")
    # Auto-populate email from linked pilot if not provided
    email = data.email
    if not email and data.pilot_id:
        from app.models.pilot import Pilot
        pilot = db.query(Pilot).filter(Pilot.id == data.pilot_id).first()
        if pilot and pilot.email:
            email = pilot.email

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        display_name=data.display_name,
        role=data.role,
        pilot_id=data.pilot_id,
        email=email,
    )
    db.add(user)
    db.flush()
    log_action(db, admin.id, admin.display_name, "create", "user", user.id, user.display_name, details=f"Created user '{user.username}' with role '{user.role}'")
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/users", response_model=list[UserOut])
def list_users(admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """List all user accounts. Admin only."""
    return [UserOut.model_validate(u) for u in db.query(User).all()]


@router.post("/change-password", responses=responses(400))
def change_password(req: ChangePasswordRequest, request: Request, response: Response,
                    user: Annotated[User, Depends(get_current_user)], db: DBSession):
    """Change the current user's own password after verifying the old one.

    Ends every session of the account, this one included, and signs this
    browser in again on a new session, so a stolen cookie stops working and
    this device carries on.
    """
    from app.services.audit import log_action
    if not verify_password(req.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    _validate_password(req.new_password)
    user.password_hash = hash_password(req.new_password)
    sessions_service.end_sessions(db, user.id)
    start_session(db, response, request, user)
    log_action(db, user.id, user.display_name, "password_change", "user", user.id, user.display_name)
    db.commit()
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


@router.patch("/users/{user_id}", response_model=UserOut, responses=responses(400, 404))
def update_user(user_id: int, data: UserUpdate, request: Request, admin: Annotated[User, Depends(require_admin)],
                db: DBSession):
    """Update a user's profile, role, or active status. Admin only."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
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
    _apply_user_change(target, changes, "email", data.email)
    # A role, active or email change must take effect now, not when the user's
    # sessions run out. An admin changing their own email keeps this session.
    if changes.keys() & {"role", "is_active", "email"}:
        keep = current_session_id(request) if target.id == admin.id else None
        sessions_service.end_sessions(db, target.id, keep_id=keep)
    if changes:
        log_action(db, admin.id, admin.display_name, "update", "user", target.id,
                   target.username, changes=changes)
    db.commit()
    db.refresh(target)
    return UserOut.model_validate(target)


@router.post("/users/{user_id}/reset-password", responses=responses(404))
def admin_reset_password(user_id: int, req: AdminResetPasswordRequest, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Reset another user's password without requiring the old one. Admin only."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    _validate_password(req.new_password)
    target.password_hash = hash_password(req.new_password)
    sessions_service.end_sessions(db, target.id)
    log_action(db, admin.id, admin.display_name, "password_reset", "user", target.id,
               target.username, details=f"Password reset by {admin.username} for {target.username}")
    db.commit()
    return {"ok": True, "message": f"Password reset for {target.username}"}


@router.post("/users/{user_id}/end-sessions", responses=responses(404))
def admin_end_sessions(user_id: int, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Sign a user out of every device. Admin only, audited."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
    ended = sessions_service.end_sessions(db, target.id)
    log_action(db, admin.id, admin.display_name, "sessions_ended", "user", target.id, target.username,
               details=f"Signed out of every device by {admin.username} ({ended} sessions)")
    db.commit()
    return {"ok": True, "sessions_ended": ended}


USER_HAS_HISTORY = "This user has history in the system and cannot be deleted. Deactivate the account instead."


@router.delete("/users/{user_id}", responses=responses(400, 404, 409))
def delete_user(user_id: int, admin: Annotated[User, Depends(require_admin)], db: DBSession):
    """Permanently delete a user account. Admin only. Cannot delete self."""
    from app.services.audit import log_action
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail=USER_NOT_FOUND)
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
