"""FastAPI application entry point for Drone Unit Manager.

Configures the app, registers routers, seeds default data, and serves
the React SPA in production.
"""

import logging
import math
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from uuid import uuid4

# Route application logs to stderr alongside uvicorn's HTTP access logs so
# operators reading `docker logs` see startup banners, audit traces, sync
# errors, and the fresh-install backup-import token. Must run BEFORE other
# modules import and bind their loggers. basicConfig is a no-op if the root
# logger already has handlers, so calling it here is safe regardless of
# uvicorn's own setup order.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger(__name__)
from fastapi.middleware.cors import CORSMiddleware

from app.body_limit import BodySizeLimitMiddleware
from app.origin_check import OriginCheckMiddleware
from app.constants import APP_TITLE, APP_VERSION
from app.config import settings
from app.deps import AdminUser
from app.responses import responses
from app.database import SessionLocal
import app.models as _models  # noqa: F401 - Import all models to register them with SQLAlchemy
from app.models.telemetry import TelemetryBase
from app.database import telemetry_engine
from app.routers import (
    auth, pilots, vehicles, flights, dashboard, settings as settings_router,
    certifications, documents, sync, telemetry, maintenance, media, alerts,
    equipment, reports, export, mission_logs, training_logs, maintenance_schedules,
    photos, folders, audit, incidents, flight_plans,
    weather, equipment_checkouts, checklists,
    components, adsb, notifications, calendar, geocode,
)
from app.routers import vehicle_registrations, backup, search
from app.routers import operating_authorities
from app.routers import api_tokens as api_tokens_router
from app.routers import permissions as permissions_router
from app.routers import import_router
from app.routers import requirements as requirements_router
from app.routers import sessions as sessions_router
from app.routers import sign_in as sign_in_router
from app.services.scheduler import start_scheduler, stop_scheduler
from app.models.user import User
from app.models.flight import FlightPurpose
from app.models.folder import Folder

# Law-enforcement-specific flight purpose categories seeded on first run
DEFAULT_PURPOSES = [
    "Training", "Demonstration", "Manhunt", "Security", "Other Agency Assist",
    "Search Warrant", "Missing Person", "Photograph Request", "Map Scan",
    "CPTED", "Citizen Assist", "Fire", "Patrol", "Investigation",
    "Search & Rescue", "Surveillance", "Mapping", "Inspection", "Other",
]


def seed_defaults():
    """Populate default folders and flight purposes if the database is empty.

    Skips seeding when no users exist yet (initial setup not completed).
    """
    db = SessionLocal()
    try:
        # Only seed defaults after initial setup (at least one user exists)
        if db.query(User).count() == 0:
            return

        # Seed default folders
        if db.query(Folder).count() == 0:
            for name in ["General", "Certifications", "Insurance", "Maintenance", "Reports"]:
                db.add(Folder(name=name, is_system=True))
            db.commit()

        # Seed default flight purposes
        if db.query(FlightPurpose).count() == 0:
            for i, name in enumerate(DEFAULT_PURPOSES):
                db.add(FlightPurpose(name=name, sort_order=i))
            db.commit()
    finally:
        db.close()


def check_public_origin() -> None:
    """Refuse to start without PUBLIC_ORIGIN, and warn when it is plain http.

    The session cookie's Secure flag and the cross-site check both follow it,
    so there is no safe value to guess.
    """
    if not settings.PUBLIC_ORIGIN:
        raise RuntimeError(
            "PUBLIC_ORIGIN is not set. Set it to the address people use to reach the app, "
            "for example https://dum.example.gov. See docs/upgrading.md.")
    if not settings.secure_cookies:
        logger.warning(
            "PUBLIC_ORIGIN is %s: the session cookie is not Secure, and passwords and sign-in codes "
            "cross the network unencrypted. Use https:// unless this is a closed local network.",
            settings.PUBLIC_ORIGIN)


def check_secrets_key() -> None:
    """Refuse to start without a usable SECRETS_KEY: secret settings are
    encrypted under it, and there is no safe key to make up."""
    try:
        settings.load_secrets_key()
    except ValueError as e:
        raise RuntimeError(str(e)) from None


# Docker's default bridge gateway. Connections from the host, and from other
# containers through a published port, can arrive from it, so trusting it lets
# them set the client address.
DOCKER_BRIDGE_GATEWAY = ip_address((172 << 24) | (17 << 16) | 1)  # 172.17.0.1
# A private range wider than this (IPv4 /24, IPv6 /64) is more than Caddy's
# own edge network needs.
_NARROWEST_WIDE_PREFIX = {4: 24, 6: 64}


# An IPv4 network this size or smaller has no gateway address to warn about.
_NO_GATEWAY_PREFIX = 31


def check_trusted_proxies() -> None:
    """Warn when TRUSTED_PROXIES lets more than Caddy vouch for the client
    address: a range holding Docker's default bridge gateway, a wide private
    range, or a private IPv4 range holding its own gateway (its first address,
    which the host and published ports connect from on a Docker network).
    Sign-in limits and the audit log key on that address."""
    for net in auth.trusted_networks(settings.TRUSTED_PROXIES):
        if DOCKER_BRIDGE_GATEWAY in net:
            logger.warning(
                "TRUSTED_PROXIES includes %s, which holds Docker's default bridge gateway %s: other "
                "containers and the host can set the client address. Set TRUSTED_PROXIES to Caddy's "
                "address alone (CADDY_IP).", net, DOCKER_BRIDGE_GATEWAY)
        elif net.is_private and net.prefixlen < _NARROWEST_WIDE_PREFIX[net.version]:
            logger.warning(
                "TRUSTED_PROXIES includes %s, a wide private range: any machine or container in it can "
                "set the client address. Set TRUSTED_PROXIES to Caddy's address alone (CADDY_IP).", net)
        elif net.version == 4 and net.is_private and net.prefixlen < _NO_GATEWAY_PREFIX:
            logger.warning(
                "TRUSTED_PROXIES includes %s, which holds its gateway %s: on a Docker network the host "
                "and anything reaching a published port connect from it and can set the client address. "
                "Set TRUSTED_PROXIES to Caddy's address alone (CADDY_IP).", net, net.network_address + 1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler: migrate schema, seed data, start scheduler."""
    from app.services.file_validation import enable_decompression_bomb_errors
    enable_decompression_bomb_errors()
    check_public_origin()
    check_secrets_key()
    check_trusted_proxies()
    # Main DB schema via Alembic (migrate -> seed order matters)
    from alembic.config import Config
    from alembic import command
    _ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    cfg = Config(str(_ini))
    cfg.set_main_option("script_location", str(_ini.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
    # Keep Alembic's env.py from reconfiguring logging (see env.py): the app has
    # already set it up, and fileConfig would silence every startup log after the
    # migrations, including the fresh-install backup token.
    cfg.attributes["configure_logging"] = False
    command.upgrade(cfg, "head")
    # Entries a crash left open are sealed before anything else writes.
    from app.database import engine
    from app.services.audit_capture import seal_all
    with engine.begin() as conn:
        sealed = seal_all(conn)
    if sealed:
        logging.getLogger(__name__).info("Sealed %d audit entries left open by an earlier run", sealed)
    # Telemetry DB (unchanged): single table, separate metadata, not under Alembic
    TelemetryBase.metadata.create_all(bind=telemetry_engine)
    seed_defaults()
    # Normalize dash-prefixed battery serials (Skydio API artifact) and fold
    # short-form duplicates (e.g. "-231117-1-00061" vs the full serial) into
    # their canonical records; idempotent, so safe every startup.
    from app.services.battery_dedupe import merge_duplicate_batteries
    _dedupe_db = SessionLocal()
    try:
        merge_duplicate_batteries(_dedupe_db)
    except Exception:
        logging.getLogger(__name__).exception("Battery dedupe failed; continuing startup")
    finally:
        _dedupe_db.close()
    # Generate/load the fresh-install backup-import token; logged for operators
    # to read out of container logs.
    from app.routers.backup import init_install_token
    init_install_token()
    # Export jobs do not outlive the process, so their files from a run that
    # has gone are removed.
    from app.services.backup_export import clear_leftovers
    clear_leftovers()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


# The interactive API docs hand an unauthenticated visitor the entire API
# surface -- every endpoint, parameter and schema -- as a map. Useful in
# development, free reconnaissance in production. Off unless EXPOSE_API_DOCS is
# set, in which case the OpenAPI schema and both doc UIs come back.
_docs_on = settings.EXPOSE_API_DOCS
app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs" if _docs_on else None,
    redoc_url="/redoc" if _docs_on else None,
    openapi_url="/openapi.json" if _docs_on else None,
)

# A wildcard origin combined with credentialed requests is rejected by browsers
# and silently disables CORS; fail loudly at startup rather than ship a footgun.
if "*" in settings.CORS_ORIGINS:
    raise RuntimeError(
        "CORS_ORIGINS may not contain '*' while allow_credentials=True. "
        "List explicit origins instead."
    )

# Added first, so it sits inside CORS and the request-id middleware below: a
# 413 refusal still carries the CORS, request-id and security headers.
app.add_middleware(BodySizeLimitMiddleware)
# Outside the body limit, inside CORS and the request-id middleware, so a
# cross-site refusal is made before the body is read and still carries the
# usual headers.
app.add_middleware(OriginCheckMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


# The app is served by uvicorn directly -- there is no nginx in the container --
# so security headers have to be set here rather than at a proxy. Applied to
# every response, the API and the SPA files the app also hosts. HSTS is included
# because production is reached over HTTPS (Cloudflare); it is inert on plain
# HTTP, so it does no harm to a LAN-only or http deployment.
SECURITY_HEADERS = {
    "X-Frame-Options": "SAMEORIGIN",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=15768000",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https:; connect-src 'self'; font-src 'self' data:; "
        "frame-ancestors 'self'; base-uri 'self'; object-src 'none'; form-action 'self'"
    ),
}


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """Tag every response with a request id for tracing, and the security
    headers. One middleware so both are set on every path, including the static
    SPA the app serves."""
    request_id = str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


def _finite_only(value):
    """The value with every NaN or infinite float written as text, so it can be sent as JSON."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite_only(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite_only(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    """The usual 422, safe when the bad input is a NaN or Infinity literal.

    The reply echoes each error's input; a bare NaN there made writing the
    reply fail, which turned the 422 into a 500.
    """
    return JSONResponse({"detail": _finite_only(jsonable_encoder(exc.errors()))}, status_code=422)


@app.exception_handler(IntegrityError)
async def integrity_conflict(request: Request, exc: IntegrityError):
    """A write the database refused. A missing required value or a reference
    to a record that does not exist is the caller's input, a 422 naming the
    field; anything else (most often deleting a record that other records
    still point at, or a duplicate) is a 409 conflict. Never a 500."""
    from starlette.concurrency import run_in_threadpool
    from app import database
    from app.services.integrity_errors import integrity_reply
    logger.warning("Integrity error on %s %s: %s", request.method, request.url.path, exc.orig)
    status, detail = await run_in_threadpool(integrity_reply, database.engine, database.Base.metadata, exc)
    return JSONResponse({"detail": detail}, status_code=status)


@app.exception_handler(PermissionError)
async def data_folder_not_writable(request: Request, exc: PermissionError):
    """A file the app could not write, almost always a data folder still owned
    by another user (a copy made as root, say). Named in the log and in the
    reply, so it is not mistaken for a bug in the request."""
    logger.error("Permission denied on %s %s: %s", request.method, request.url.path, exc.filename or exc)
    return JSONResponse(
        {"detail": "The server could not save this file: its data folder is not writable. "
                   "An administrator needs to fix the folder's ownership."},
        status_code=500,
    )


# Register routers
app.include_router(auth.router)
app.include_router(sessions_router.router)
app.include_router(sign_in_router.router)
app.include_router(api_tokens_router.router)
app.include_router(pilots.router)
app.include_router(vehicles.router)
app.include_router(flights.router)
app.include_router(dashboard.router)
app.include_router(settings_router.router)
app.include_router(certifications.router)
app.include_router(documents.router)
app.include_router(sync.router)
app.include_router(telemetry.router)
app.include_router(maintenance_schedules.router)
app.include_router(maintenance.router)
app.include_router(media.router)
app.include_router(alerts.router)
app.include_router(equipment.router)
app.include_router(reports.router)
app.include_router(export.router)
app.include_router(mission_logs.router)
app.include_router(training_logs.router)
app.include_router(vehicle_registrations.router)
app.include_router(operating_authorities.router)
app.include_router(photos.router)
app.include_router(folders.router)
app.include_router(audit.router)
app.include_router(incidents.router)
app.include_router(flight_plans.router)
app.include_router(weather.router)
app.include_router(requirements_router.router)
app.include_router(equipment_checkouts.router)
app.include_router(checklists.router)
app.include_router(components.router)
app.include_router(adsb.router)
app.include_router(geocode.router)
app.include_router(notifications.router)
app.include_router(backup.router)
app.include_router(search.router)
app.include_router(import_router.router)
app.include_router(calendar.router)
app.include_router(permissions_router.router)


# How old the last backup or clean sync may be before the health check warns.
STALE_AFTER = timedelta(hours=26)


def _older_than(stamp: str | None, age: timedelta) -> bool:
    """Whether an ISO timestamp setting is missing, unreadable or older than age."""
    try:
        when = datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return True
    if when is None:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when > age


def _unwritable_upload_folders() -> int:
    """How many folders under the upload root the app cannot write into. A
    folder copied in as root leaves every upload into it failing."""
    return sum(1 for folder, _, _ in os.walk(settings.UPLOAD_DIR) if not os.access(folder, os.W_OK))


def _health_warnings(db) -> list[str]:
    """Things an operator should look at that do not make the app unusable."""
    from app.models.setting import Setting
    from app.services.backup_jobs import get_backup_enabled, get_backup_public_key
    from app.services.scheduler import scheduler_running
    from app.routers.auth import untrusted_forwarding_peer
    from app.services.secrets import unreadable_secrets
    values = {row.key: row.value for row in db.query(Setting).filter(
        Setting.key.in_(["last_backup_at", "last_sync_timestamp", "skydio_api_token", "smtp_username",
                         "smtp_password", "smtp_port", "smtp_tls"])).all()}
    warnings = []
    if not scheduler_running():
        warnings.append("The background scheduler is not running")
    if get_backup_enabled(db) and _older_than(values.get("last_backup_at"), STALE_AFTER):
        warnings.append("No backup in the last 26 hours")
    if get_backup_enabled(db) and not get_backup_public_key(db):
        warnings.append("Scheduled backups refuse to run until a backup public key is set "
                        "(Settings, General, Backup & Restore)")
    if values.get("skydio_api_token") and _older_than(values.get("last_sync_timestamp"), STALE_AFTER):
        warnings.append("No successful Skydio sync in the last 26 hours")
    if _smtp_login_refused(values):
        warnings.append("Email cannot sign in: a username and password are set but Use TLS is off and the port "
                        "is not 465, so the app refuses to send them. Turn on Use TLS, or use port 465")
    unreadable = unreadable_secrets(db)
    if unreadable:
        warnings.append(f"SECRETS_KEY does not open these settings; enter them again: {', '.join(unreadable)}")
    unwritable = _unwritable_upload_folders()
    if unwritable:
        warnings.append(f"{unwritable} upload folder(s) are not writable by the app; uploads into them will fail")
    peer = untrusted_forwarding_peer()
    if peer:
        warnings.append(f"Forwarding headers came from {peer}, the address that connected to the app, and "
                        "TRUSTED_PROXIES does not name it, so they were ignored. If that address is your own "
                        "reverse proxy, add it to TRUSTED_PROXIES: until then every visitor behind it shares one "
                        "address for sign-in limits and the audit log. If no proxy is in front of the app, a visitor "
                        "sent them, they are being ignored, and nothing needs changing "
                        "(docs/self-hosting.md, Troubleshooting)")
    return warnings


def _smtp_login_refused(values: dict) -> bool:
    """Whether the mail settings ask for a login over a plain connection, which
    email_digest refuses (so sign-in codes and digests do not go out)."""
    if not (values.get("smtp_username") and values.get("smtp_password")):
        return False
    tls = (values.get("smtp_tls") or "true").lower() == "true"
    return not tls and (values.get("smtp_port") or "587").strip() != "465"


def _safe_health_warnings(db) -> list[str]:
    """The warnings, or one saying they could not be read. Reading them must
    never fail the health check itself: the databases answered, so the app is
    up, whatever its settings table holds."""
    try:
        return _health_warnings(db)
    except Exception:
        logger.warning("Health check could not read the backup and sync status", exc_info=True)
        return ["Could not read the backup and sync status"]


def _health(detailed: bool):
    """Both databases, and for an admin the version and warnings for a stopped
    scheduler, a stale backup or sync, or upload folders the app cannot write into.

    503 only when a database is unreachable: the container's HEALTHCHECK
    restarts on failure, and an old backup is a reason to look, not to
    restart. Warnings keep the status "ok" and are listed instead.
    """
    # Resolved per call, like the backup routes, so a test's engines are used.
    from app import database
    db = database.SessionLocal()
    tdb = database.TelemetrySessionLocal()
    try:
        db.execute(text("SELECT 1"))
        tdb.execute(text("SELECT 1"))
        if not detailed:
            return {"status": "ok"}
        return {"status": "ok", "app": APP_TITLE, "version": APP_VERSION, "database": "connected",
                "telemetry_database": "connected", "warnings": _safe_health_warnings(db),
                # Whether /docs is served, so Settings links to it only when it exists.
                "api_docs": _docs_on}
    except Exception:
        logger.exception("Health check failed")
        return JSONResponse(status_code=503, content={"status": "unhealthy"})
    finally:
        db.close()
        tdb.close()


@app.get("/api/health")
def health_check():
    """Up or down, for the container HEALTHCHECK and uptime monitors. Public,
    so it says nothing else: the services the app uses and whether backups or
    syncs are stale are for admins, at /api/health/details."""
    return _health(detailed=False)


@app.get("/api/health/details", responses=responses(401, 403))
def health_details(_admin: AdminUser):
    """The version, both databases, warnings, and whether the API docs are served."""
    return _health(detailed=True)


# Serve frontend static files in production (Docker)

_static_dir = str(Path(__file__).parent.parent / "static")

# index.html names the current build's scripts, so the browser must check it on
# every visit. Without this it reused a cached copy per page after an update and
# kept loading the previous release's interface until a hard refresh.
INDEX_HEADERS = {"Cache-Control": "no-cache"}

@app.get("/{full_path:path}", include_in_schema=False, responses=responses(403, 404))
def serve_spa(full_path: str):
    """Serve the React SPA and its static assets in production (Docker).

    Serves the requested file if it exists, otherwise falls back to
    index.html for client-side routing. Includes path-traversal prevention.

    Args:
        full_path: The URL path requested by the client.

    Returns:
        The matching static file or index.html.
    """
    # An API path no route matched is a client error, not a page to render.
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(404)
    if not _static_dir or not os.path.isdir(_static_dir):
        raise HTTPException(404)
    file_path = os.path.join(_static_dir, full_path)
    resolved = os.path.realpath(file_path)
    if not Path(resolved).is_relative_to(os.path.realpath(_static_dir)):
        raise HTTPException(403, "Forbidden")
    index = os.path.join(_static_dir, "index.html")
    if os.path.isfile(resolved) and resolved != os.path.realpath(index):
        return FileResponse(resolved)
    if os.path.isfile(index):
        return FileResponse(index, headers=INDEX_HEADERS)
    raise HTTPException(404)
