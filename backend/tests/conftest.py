"""Shared pytest fixtures for the backend test suite.

Each test runs against a fresh pair of temporary SQLite *file* databases (one
primary, one telemetry) created under pytest's ``tmp_path``. Temp files are used
rather than ``:memory:`` because TestClient runs requests on a separate thread
and a file-backed SQLite DB is shared across connections cleanly.

The harness handles both ways application code obtains a session:

* via the FastAPI dependencies ``get_db`` / ``get_telemetry_db`` — overridden
  through ``app.dependency_overrides``;
* via ``app.database.SessionLocal()`` called directly (e.g. ``main.seed_defaults``
  and the health check) — the module-level engine/sessionmaker objects are
  monkeypatched to point at the temp engines.

The app's real ``lifespan`` (which runs Alembic migrations and starts the
background scheduler) is intentionally NOT triggered: ``TestClient(app)`` is used
without entering it as a context manager, and the schema is built here with
``create_all``. Schema parity (create_all == alembic head) is verified elsewhere.
"""

import base64
import os
import re
import shutil
import subprocess

# Before any app import: the settings object reads it once. An https origin,
# as in production, so the session cookie is the Secure __Host- one and the
# test client (below) runs on https to send it.
os.environ.setdefault("PUBLIC_ORIGIN", "https://testserver")
# A fresh secrets key for each run, so no key lives in the repository.
os.environ.setdefault("SECRETS_KEY", base64.b64encode(os.urandom(32)).decode())

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.database as database
from app.database import Base, get_db, get_telemetry_db
import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.models.telemetry import TelemetryBase
from app.models.pilot import Pilot
from app.models.user import User
from app.main import app
from app.routers.auth import hash_password
from tests.session_auth import session_headers
from app.services import audit_capture, restore_snapshot


def _make_engine(path):
    """Create a SQLite file engine with the same pragmas the app uses."""
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False},
        echo=False,
    )

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    return engine


@pytest.fixture
def _engines(tmp_path, monkeypatch):
    """Build temp main + telemetry engines, create schema, and rebind the app.

    Yields ``(SessionLocal, TelemetrySessionLocal)`` bound to the temp engines.
    Monkeypatches the module-level engine/sessionmaker objects so direct
    ``SessionLocal()`` use inside the app also targets the temp DBs.
    """
    main_engine = _make_engine(tmp_path / "test_main.db")
    telemetry_engine = _make_engine(tmp_path / "test_telemetry.db")

    Base.metadata.create_all(bind=main_engine)
    TelemetryBase.metadata.create_all(bind=telemetry_engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=main_engine)
    TestingTelemetrySessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=telemetry_engine)
    audit_capture.install(TestingSessionLocal)

    # Rebind module-level objects for any code path that calls SessionLocal()
    # directly instead of going through the FastAPI dependency.
    monkeypatch.setattr(database, "engine", main_engine)
    monkeypatch.setattr(database, "telemetry_engine", telemetry_engine)
    monkeypatch.setattr(database, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(database, "TelemetrySessionLocal", TestingTelemetrySessionLocal)

    yield TestingSessionLocal, TestingTelemetrySessionLocal

    main_engine.dispose()
    telemetry_engine.dispose()


@pytest.fixture
def db(_engines):
    """A Session bound to the temp main engine, for seeding and assertions.

    Built without audit capture, so a test's seed rows don't appear in the
    audit log. Everything the app itself opens has capture installed.
    """
    TestingSessionLocal, _ = _engines
    session = sessionmaker(autocommit=False, autoflush=False, bind=TestingSessionLocal.kw["bind"])()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def telemetry_db(_engines):
    """A Session bound to the temp telemetry engine, for seeding and assertions.

    Telemetry rows live in a SEPARATE engine from the main DB; mirrors the
    ``db`` fixture but bound to the telemetry sessionmaker.
    """
    _, TestingTelemetrySessionLocal = _engines
    session = TestingTelemetrySessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(_engines):
    """TestClient with get_db / get_telemetry_db overridden to the temp DBs."""
    TestingSessionLocal, TestingTelemetrySessionLocal = _engines

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    def override_get_telemetry_db():
        session = TestingTelemetrySessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_telemetry_db] = override_get_telemetry_db
    # Instantiate WITHOUT the context-manager form so the app lifespan (Alembic
    # migrations + background scheduler) does not run; schema is built via
    # create_all in the _engines fixture instead.
    # Same-origin by default, as the app's own pages are; the cross-site tests
    # build a client without it.
    test_client = TestClient(app, base_url="https://testserver", headers={"Origin": "https://testserver"})
    yield test_client
    app.dependency_overrides.clear()


def _seed_user(session, *, username, role, password):
    """Insert a User with a properly hashed password and return it."""
    user = User(
        username=username,
        password_hash=hash_password(password),
        display_name=username.title(),
        role=role,
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


# Plaintext passwords satisfy the app's policy (>=12 chars, upper, digit) so the
# same credentials can be reused for live login tests.
ADMIN_PASSWORD = "AdminPassw0rd!"
PILOT_PASSWORD = "PilotPassw0rd!"
SUPERVISOR_PASSWORD = "SupervisorPassw0rd!"
VIEWER_PASSWORD = "ViewerPassw0rd!"


@pytest.fixture
def admin_user(db):
    return _seed_user(db, username="admin", role="admin", password=ADMIN_PASSWORD)


@pytest.fixture
def pilot_user(db):
    return _seed_user(db, username="pilot", role="pilot", password=PILOT_PASSWORD)


@pytest.fixture
def supervisor_user(db):
    return _seed_user(db, username="supervisor", role="supervisor", password=SUPERVISOR_PASSWORD)


@pytest.fixture
def viewer_user(db):
    return _seed_user(db, username="viewer", role="viewer", password=VIEWER_PASSWORD)


@pytest.fixture
def linked_pilot(db, pilot_user):
    """A Pilot row linked to pilot_user through user.pilot_id."""
    pilot = Pilot(first_name="Linked", last_name="Pilot")
    db.add(pilot)
    db.commit()
    pilot_user.pilot_id = pilot.id
    db.commit()
    db.refresh(pilot)
    return pilot


# Each signs its user in the way a browser is: a session row, its cookie, and
# the Origin header the cross-site check wants on a change.
@pytest.fixture
def admin_headers(admin_user):
    return session_headers(admin_user)


@pytest.fixture
def pilot_headers(pilot_user):
    return session_headers(pilot_user)


@pytest.fixture
def supervisor_headers(supervisor_user):
    return session_headers(supervisor_user)


@pytest.fixture
def viewer_headers(viewer_user):
    return session_headers(viewer_user)


@pytest.fixture(autouse=True)
def _reset_test_send_limits():
    """Clear the in-memory test-email limits before each test. The sign-in
    limits live in the database, which every test gets fresh."""
    from app.routers import notifications

    notifications._test_sends.clear()
    notifications._smtp_test_sends.clear()


@pytest.fixture(autouse=True)
def _reset_geocode_cache():
    """Clear the geocode router's answer cache and throttle clock, so a test
    neither sees another test's answers nor waits out its request."""
    from app.routers import geocode

    geocode._cache.clear()
    geocode._next_free = 0.0


@pytest.fixture
def mock_httpx(monkeypatch):
    """Intercept outbound httpx calls so app code never hits the network.

    Covers BOTH ways the app makes HTTP requests:

    * module-level ``httpx.get`` / ``httpx.post`` (geocode router,
      sync_manager);
    * ``httpx.Client(...).get(...)`` / ``.post(...)`` and the context-manager
      form ``with httpx.Client(...) as c:`` (weather and adsb routers,
      skydio integration).

    Both paths are routed through a single ``httpx.MockTransport`` driven by a
    handler you supply. The handler takes an ``httpx.Request`` and returns an
    ``httpx.Response``.

    Usage in a test::

        def test_x(mock_httpx):
            def handler(request):
                assert "nominatim" in str(request.url)
                return httpx.Response(200, json=[{"lat": "1.0", "lon": "2.0"}])
            mock_httpx(handler)
    """
    import httpx

    real_client_cls = httpx.Client

    def install(handler):
        transport = httpx.MockTransport(handler)

        class _MockClient(real_client_cls):
            def __init__(self, *args, **kwargs):
                kwargs["transport"] = transport
                super().__init__(*args, **kwargs)

        def _request(method, url, **kwargs):
            with _MockClient() as c:
                return c.request(method, url, **kwargs)

        monkeypatch.setattr(httpx, "Client", _MockClient)
        monkeypatch.setattr(httpx, "get", lambda url, **kw: _request("GET", url, **kw))
        monkeypatch.setattr(httpx, "post", lambda url, **kw: _request("POST", url, **kw))
        return transport

    return install


@pytest.fixture
def patch_httpx_get(monkeypatch):
    """Patch module-level ``httpx.get`` only (geocode router, sync_manager).

    Does NOT cover ``httpx.Client(...).get(...)`` (weather/adsb/skydio); use
    the ``mock_httpx`` fixture for those or for full coverage of both paths.

    Usage in a test::

        def test_x(patch_httpx_get):
            patch_httpx_get(lambda *a, **k: FakeResponse(...))
    """
    import httpx

    def install(fake_get):
        monkeypatch.setattr(httpx, "get", fake_get)

    return install


@pytest.fixture(autouse=True)
def _restore_snapshots_in_tmp(tmp_path, monkeypatch):
    """Snapshots a restore writes go to the test's own folder."""
    monkeypatch.setattr(restore_snapshot, "snapshot_dir", lambda: str(tmp_path / "restore-snapshots"))


@pytest.fixture(scope="session")
def age_keys():
    """A fresh age key pair, (public, secret), made with age-keygen."""
    keygen = shutil.which("age-keygen")
    assert keygen, "age-keygen is not installed; the backup tests need it (apt-get install age)"
    out = subprocess.run([keygen], capture_output=True, text=True, check=True).stdout
    public = re.search(r"^# public key: (age1\S+)$", out, re.M).group(1)
    secret = re.search(r"^(AGE-SECRET-KEY-1\S+)$", out, re.M).group(1)
    return public, secret


@pytest.fixture
def backup_key(db, age_keys):
    """Set the backup public key; returns the (public, secret) pair."""
    from app.models.setting import Setting
    db.add(Setting(key="backup_public_key", value=age_keys[0]))
    db.commit()
    return age_keys
