"""Server sessions, the session cookie and the cross-site check.

A session is a server row the HttpOnly cookie names. The server ends it after
its absolute lifetime, after the idle limit without a request, on sign out,
and when the account changes. A change made with the cookie must come from
this site.
"""

import logging
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.config import normalized_origin, settings
from app.main import app, check_public_origin
from app.models.audit_log import AuditLog
from app.models.setting import Setting
from app.models.user_session import UserSession
from app.origin_check import REFUSED_DETAIL, cross_site_refused
from app.services import scheduler
from app.services.sessions import device_label, hash_session_token
from tests.conftest import PILOT_PASSWORD
from tests.session_auth import Mailbox, cookie_headers, ready_for_codes, response_cookie, session_cookie

ME = "/api/auth/me"
SESSIONS = "/api/auth/sessions"
END_OTHERS = "/api/auth/sessions/end-others"
CHROME_ON_WINDOWS = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
FIREFOX_ON_ANDROID = "Mozilla/5.0 (Android 14; Mobile; rv:130.0) Gecko/130.0 Firefox/130.0"


def _now():
    return datetime.now(timezone.utc)


def _row(db, raw):
    db.expire_all()
    return db.query(UserSession).filter(UserSession.token_hash == hash_session_token(raw)).first()


def _set(db, raw, **values):
    row = _row(db, raw)
    for key, value in values.items():
        setattr(row, key, value)
    db.commit()


def _sign_in(client, username, password, user_agent=None):
    headers = {"User-Agent": user_agent} if user_agent else {}
    resp = client.post("/api/auth/login", headers=headers, json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    raw = response_cookie(resp)
    client.cookies.clear()
    return raw


@pytest.fixture(autouse=True)
def pilot_code_off(db):
    """These tests are about the session; the pilot signs in with the password
    alone (test_sign_in.py covers the emailed code)."""
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()

@pytest.fixture
def bare(client):
    """A client that sends no Origin of its own, as a request from another site
    or a script would. Shares the test database through ``client``."""
    return TestClient(app, base_url="https://testserver")


# 1. The server ends sessions ----------------------------------------------------

def test_idle_session_is_refused_and_removed(client, db, pilot_user):
    raw = session_cookie(pilot_user)
    _set(db, raw, last_seen_at=_now() - timedelta(minutes=31))

    resp = client.get(ME, headers=cookie_headers(raw))

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Your session has ended. Please sign in again."
    assert _row(db, raw) is None


def test_idle_limit_follows_the_setting(client, db, pilot_user):
    db.add(Setting(key="idle_lock_minutes", value="60"))
    db.commit()
    raw = session_cookie(pilot_user)
    _set(db, raw, last_seen_at=_now() - timedelta(minutes=31))
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 200

    _set(db, raw, last_seen_at=_now() - timedelta(minutes=61))
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401


def test_session_past_its_lifetime_is_refused(client, db, pilot_user):
    raw = session_cookie(pilot_user)
    _set(db, raw, expires_at=_now() - timedelta(seconds=1))

    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401
    assert _row(db, raw) is None


def test_session_lifetime_is_the_configured_minutes(db, pilot_user):
    raw = session_cookie(pilot_user)
    row = _row(db, raw)
    assert row.expires_at - row.created_at == timedelta(minutes=settings.SESSION_EXPIRE_MINUTES)


def test_last_use_is_written_at_most_once_a_minute(client, db, pilot_user):
    raw = session_cookie(pilot_user)
    recent = _now() - timedelta(seconds=30)
    _set(db, raw, last_seen_at=recent)
    client.get(ME, headers=cookie_headers(raw))
    assert _row(db, raw).last_seen_at == recent

    _set(db, raw, last_seen_at=_now() - timedelta(minutes=5))
    client.get(ME, headers=cookie_headers(raw))
    assert _now() - _row(db, raw).last_seen_at < timedelta(seconds=30)


def test_unknown_or_oversized_cookie_is_refused(client, pilot_user):
    assert client.get(ME, headers=cookie_headers("not-a-session")).status_code == 401
    assert client.get(ME, headers=cookie_headers("x" * 5000)).status_code == 401


def test_session_of_a_deactivated_user_is_refused(client, db, pilot_user):
    raw = session_cookie(pilot_user)
    pilot_user.is_active = False
    db.commit()
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401


def test_prune_job_removes_ended_sessions(db, pilot_user):
    live = session_cookie(pilot_user)
    idle = session_cookie(pilot_user)
    expired = session_cookie(pilot_user)
    _set(db, idle, last_seen_at=_now() - timedelta(minutes=45))
    _set(db, expired, expires_at=_now() - timedelta(minutes=1))

    scheduler.run_session_prune()

    assert _row(db, live) is not None
    assert _row(db, idle) is None
    assert _row(db, expired) is None


def test_prune_job_runs_hourly(_engines, monkeypatch):
    monkeypatch.setattr(scheduler, "SessionLocal", _engines[0])
    monkeypatch.setattr(scheduler, "_scheduler", None)
    scheduler.start_scheduler()
    try:
        job = scheduler._scheduler.get_job(scheduler.SESSION_PRUNE_JOB_ID)
        assert job.trigger.interval == timedelta(hours=1)
    finally:
        scheduler.stop_scheduler()


def test_only_the_hash_is_stored(db, pilot_user):
    raw = session_cookie(pilot_user)
    row = _row(db, raw)
    assert row.token_hash == hash_session_token(raw)
    assert raw not in (row.token_hash, row.label)


# 2. The cookie -------------------------------------------------------------------

def test_login_cookie_attributes_on_https(client, pilot_user):
    resp = client.post("/api/auth/login", json={"username": "pilot", "password": PILOT_PASSWORD})

    cookie = resp.headers["set-cookie"]
    assert cookie.startswith("__Host-dum_session=")
    attributes = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "secure", "path=/", "samesite=lax"} <= attributes
    # A browser-session cookie: no lifetime of its own, and no Domain (which
    # the __Host- prefix forbids).
    assert not any(a.startswith(("max-age", "expires", "domain")) for a in attributes)


def test_cookie_on_a_plain_http_origin_drops_secure_and_the_prefix(client, pilot_user, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "http://localhost:5173")
    resp = client.post("/api/auth/login", headers={"Origin": "http://localhost:5173"},
                       json={"username": "pilot", "password": PILOT_PASSWORD})

    cookie = resp.headers["set-cookie"]
    assert cookie.startswith("dum_session_5173=")
    attributes = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "path=/", "samesite=lax"} <= attributes
    assert "secure" not in attributes


def test_login_body_carries_no_credential(client, pilot_user):
    resp = client.post("/api/auth/login", json={"username": "pilot", "password": PILOT_PASSWORD})
    raw = response_cookie(resp)
    assert raw and raw not in resp.text
    assert set(resp.json()) == {"status", "user"}


def test_signing_in_again_ends_the_session_the_old_cookie_named(client, db, pilot_user):
    old = session_cookie(pilot_user)
    resp = client.post("/api/auth/login", headers=cookie_headers(old),
                       json={"username": "pilot", "password": PILOT_PASSWORD})
    assert response_cookie(resp) != old
    assert _row(db, old) is None


def test_logout_clears_the_cookie_and_ends_only_this_session(client, db, pilot_user):
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)

    resp = client.post("/api/auth/logout", headers=cookie_headers(here))

    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"].lower()
    assert cookie.startswith("__host-dum_session=") and ("max-age=0" in cookie or "expires=" in cookie)
    assert _row(db, here) is None
    assert _row(db, elsewhere) is not None
    entry = db.query(AuditLog).filter(AuditLog.action == "logout").one()
    assert entry.user_id == pilot_user.id


def test_logout_of_a_session_the_server_already_ended_is_fine(client, db, pilot_user):
    raw = session_cookie(pilot_user)
    _set(db, raw, last_seen_at=_now() - timedelta(hours=2))
    assert client.post("/api/auth/logout", headers=cookie_headers(raw)).status_code == 200
    assert client.post("/api/auth/logout").status_code == 200


# 3. Account changes end sessions -------------------------------------------------

def test_own_email_change_ends_the_other_sessions_only(client, db, pilot_user, monkeypatch):
    """The change happens when the link is opened; opened here, this session stays."""
    mail = Mailbox().install(monkeypatch)
    ready_for_codes("pilot")
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)

    resp = client.patch(ME, headers=cookie_headers(here),
                        json={"email": "pilot.new@example.com", "current_password": PILOT_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 200
    resp = client.post("/api/auth/email-change/confirm", headers=cookie_headers(here), json={"token": mail.last_token()})

    assert resp.status_code == 200, resp.text
    assert resp.json()["sessions_ended"] == 1
    assert client.get(ME, headers=cookie_headers(here)).status_code == 200
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 401


def test_theme_change_keeps_every_session(client, pilot_user):
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)
    client.patch(ME, headers=cookie_headers(here), json={"theme": "carbon-amber"})
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 200


def test_admin_email_change_ends_the_users_sessions(client, pilot_user, admin_headers):
    raw = session_cookie(pilot_user)
    client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers, json={"email": "kim@example.com"})
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401


def test_admin_editing_their_own_email_keeps_this_session(client, admin_user):
    here = session_cookie(admin_user)
    elsewhere = session_cookie(admin_user)
    resp = client.patch(f"/api/auth/users/{admin_user.id}", headers=cookie_headers(here),
                        json={"email": "admin.new@example.com"})
    assert resp.status_code == 200, resp.text
    assert client.get(ME, headers=cookie_headers(here)).status_code == 200
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 401


def test_admin_can_sign_a_user_out_of_every_device(client, db, pilot_user, admin_user, admin_headers):
    first = session_cookie(pilot_user)
    second = session_cookie(pilot_user)

    resp = client.post(f"/api/auth/users/{pilot_user.id}/end-sessions", headers=admin_headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["sessions_ended"] == 2
    for raw in (first, second):
        assert client.get(ME, headers=cookie_headers(raw)).status_code == 401
    entry = db.query(AuditLog).filter(AuditLog.action == "sessions_ended").one()
    assert (entry.user_id, entry.entity_id) == (admin_user.id, pilot_user.id)


def test_only_an_admin_can_sign_others_out(client, admin_user, pilot_headers):
    resp = client.post(f"/api/auth/users/{admin_user.id}/end-sessions", headers=pilot_headers)
    assert resp.status_code == 403


def test_signing_out_a_missing_user_is_404(client, admin_headers):
    assert client.post("/api/auth/users/9999/end-sessions", headers=admin_headers).status_code == 404


# 4. The user's own list of sign-ins ----------------------------------------------

def test_own_sessions_list_this_one_first_with_a_device_name(client, pilot_user, admin_user):
    older = _sign_in(client, "pilot", PILOT_PASSWORD, FIREFOX_ON_ANDROID)
    here = _sign_in(client, "pilot", PILOT_PASSWORD, CHROME_ON_WINDOWS)
    session_cookie(admin_user)

    listed = client.get(SESSIONS, headers=cookie_headers(here)).json()

    assert [(s["label"], s["current"]) for s in listed] == [
        ("Chrome on Windows", True), ("Firefox on Android", False)]
    assert set(listed[0]) == {"id", "label", "created_at", "last_seen_at", "current"}
    assert older not in str(listed)


def test_ended_sessions_are_not_listed(client, db, pilot_user):
    here = session_cookie(pilot_user)
    idle = session_cookie(pilot_user)
    _set(db, idle, last_seen_at=_now() - timedelta(hours=1))
    assert len(client.get(SESSIONS, headers=cookie_headers(here)).json()) == 1


def test_user_can_end_one_of_their_other_sessions(client, db, pilot_user):
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)
    target = _row(db, elsewhere).id

    resp = client.delete(f"{SESSIONS}/{target}", headers=cookie_headers(here))

    assert resp.status_code == 200
    assert "set-cookie" not in resp.headers
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 401
    assert client.get(ME, headers=cookie_headers(here)).status_code == 200


def test_ending_this_session_by_id_drops_the_cookie(client, db, pilot_user):
    here = session_cookie(pilot_user)
    resp = client.delete(f"{SESSIONS}/{_row(db, here).id}", headers=cookie_headers(here))
    assert resp.status_code == 200
    assert resp.headers["set-cookie"].startswith("__Host-dum_session=")
    assert client.get(ME, headers=cookie_headers(here)).status_code == 401


def test_another_users_session_answers_as_missing(client, db, pilot_user, admin_user):
    here = session_cookie(pilot_user)
    theirs = session_cookie(admin_user)

    resp = client.delete(f"{SESSIONS}/{_row(db, theirs).id}", headers=cookie_headers(here))
    missing = client.delete(f"{SESSIONS}/99999", headers=cookie_headers(here))

    assert resp.status_code == missing.status_code == 404
    assert resp.json() == missing.json()
    assert client.get(ME, headers=cookie_headers(theirs)).status_code == 200


def test_sign_out_other_devices_keeps_this_one(client, db, pilot_user):
    here = session_cookie(pilot_user)
    others = [session_cookie(pilot_user), session_cookie(pilot_user)]

    resp = client.post(END_OTHERS, headers=cookie_headers(here))

    assert resp.status_code == 200
    assert resp.json()["sessions_ended"] == 2
    assert client.get(ME, headers=cookie_headers(here)).status_code == 200
    for raw in others:
        assert client.get(ME, headers=cookie_headers(raw)).status_code == 401
    assert db.query(AuditLog).filter(AuditLog.action == "sign_out_others").count() == 1


def test_session_routes_need_a_session(client):
    assert client.get(SESSIONS).status_code == 401
    assert client.post(END_OTHERS).status_code == 401


@pytest.mark.parametrize("user_agent, label", [
    (CHROME_ON_WINDOWS, "Chrome on Windows"),
    (FIREFOX_ON_ANDROID, "Firefox on Android"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0", "Edge on Windows"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 "
     "Safari/604.1", "Safari on iPhone"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15",
     "Safari on Mac"),
    ("curl/8.0", "Unknown browser on Unknown system"),
    (None, "Unknown browser on Unknown system"),
])
def test_device_label(user_agent, label):
    assert device_label(user_agent) == label


# 5. Changes made with the cookie must come from this site --------------------------

def _cookie_only(raw):
    return {"Cookie": f"{settings.session_cookie_name}={raw}"}


def test_change_without_an_origin_is_refused(bare, pilot_user):
    raw = session_cookie(pilot_user)
    resp = bare.post(END_OTHERS, headers=_cookie_only(raw))
    assert resp.status_code == 403
    assert resp.json()["detail"] == REFUSED_DETAIL


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_change_from_another_site_is_refused(bare, pilot_user, method):
    raw = session_cookie(pilot_user)
    resp = bare.request(method.upper(), ME, headers={**_cookie_only(raw), "Origin": "https://evil.example.com"})
    assert resp.status_code == 403


def test_change_from_this_site_is_allowed(bare, pilot_user):
    raw = session_cookie(pilot_user)
    assert bare.post(END_OTHERS, headers={**_cookie_only(raw), "Origin": "https://testserver"}).status_code == 200
    assert bare.post(END_OTHERS, headers={**_cookie_only(raw), "Origin": "HTTPS://TESTSERVER"}).status_code == 200


def test_same_origin_fetch_metadata_is_allowed(bare, pilot_user):
    raw = session_cookie(pilot_user)
    resp = bare.post(END_OTHERS, headers={**_cookie_only(raw), "Sec-Fetch-Site": "same-origin"})
    assert resp.status_code == 200


def test_cross_site_fetch_metadata_is_refused(bare, pilot_user):
    raw = session_cookie(pilot_user)
    resp = bare.post(END_OTHERS, headers={**_cookie_only(raw), "Sec-Fetch-Site": "cross-site"})
    assert resp.status_code == 403


def test_reads_are_not_checked(bare, pilot_user):
    raw = session_cookie(pilot_user)
    resp = bare.get(ME, headers={**_cookie_only(raw), "Origin": "https://evil.example.com"})
    assert resp.status_code == 200


def test_requests_without_the_cookie_are_not_checked(bare, pilot_user):
    """Sign-in itself, and the install-token restore by script, send no cookie."""
    resp = bare.post("/api/auth/login", json={"username": "pilot", "password": PILOT_PASSWORD})
    assert resp.status_code == 200


def test_api_token_requests_are_not_checked(bare, pilot_user):
    """A bearer request reaches authentication (401 for this unknown token)
    rather than being refused as cross-site, even with a cookie and no Origin."""
    raw = session_cookie(pilot_user)
    resp = bare.post(END_OTHERS, headers={**_cookie_only(raw), "Authorization": "Bearer dum_unknown"})
    assert resp.status_code == 401


def test_cross_site_check_needs_public_origin(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "")
    headers = Headers({"cookie": f"{settings.session_cookie_name}=x", "origin": ""})
    assert cross_site_refused(headers)


# 6. PUBLIC_ORIGIN -------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("https://dum.example.gov", "https://dum.example.gov"),
    ("HTTPS://DUM.Example.GOV/", "https://dum.example.gov"),
    ("https://dum.example.gov:443", "https://dum.example.gov"),
    ("http://dum.example.gov:80", "http://dum.example.gov"),
    ("https://dum.example.gov:8443", "https://dum.example.gov:8443"),
    ("http://localhost:5173", "http://localhost:5173"),
    ("http://192.0.2.10:8000", "http://192.0.2.10:8000"),
    ("http://[::1]:8000", "http://[::1]:8000"),
    (" https://dum.example.gov ", "https://dum.example.gov"),
    # As a browser sends them: IPv6 compressed, a Unicode name in IDNA ASCII.
    ("http://[0:0:0:0:0:0:0:1]:3014", "http://[::1]:3014"),
    ("https://[2001:DB8:0:0:0:0:0:1]", "https://[2001:db8::1]"),
    ("https://[2001:db8::1]:443", "https://[2001:db8::1]"),
    ("https://bücher.example", "https://xn--bcher-kva.example"),
    ("http://BÜCHER.example:3014", "http://xn--bcher-kva.example:3014"),
    ("https://xn--bcher-kva.example", "https://xn--bcher-kva.example"),
])
def test_public_origin_is_normalized(value, expected):
    assert normalized_origin(value) == expected


@pytest.mark.parametrize("value", [
    "dum.example.gov",
    "ftp://dum.example.gov",
    "https://dum.example.gov/app",
    "https://dum.example.gov/?a=1",
    "https://dum.example.gov/#top",
    "https://user:pass@dum.example.gov",
    "https://dum.example.gov:99999",
    "https://",
    "https://" + "a" * 64 + ".example",
])
def test_public_origin_must_be_an_origin(value):
    with pytest.raises(ValueError):
        normalized_origin(value)


def test_startup_refuses_without_public_origin(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "")
    with pytest.raises(RuntimeError, match="PUBLIC_ORIGIN"):
        check_public_origin()


def test_startup_warns_on_plain_http(monkeypatch, caplog):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "http://192.0.2.10:8000")
    with caplog.at_level(logging.WARNING, logger="app.main"):
        check_public_origin()
    assert "not Secure" in caplog.text


def test_startup_is_quiet_on_https(monkeypatch, caplog):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "https://dum.example.gov")
    with caplog.at_level(logging.WARNING, logger="app.main"):
        check_public_origin()
    assert caplog.text == ""


def test_unset_public_origin_still_marks_the_cookie_secure(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "")
    assert settings.secure_cookies
    assert settings.session_cookie_name == "__Host-dum_session"


@pytest.mark.parametrize("origin, suffix", [
    ("http://192.0.2.10:3014", "_3014"),
    ("http://192.0.2.10:3015", "_3015"),
    ("http://dum.example.gov", "_80"),
])
def test_plain_http_cookie_names_carry_the_port(monkeypatch, origin, suffix):
    """Two instances on one host, told apart only by port, must not share a
    cookie: a browser does not keep cookies apart by port."""
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", origin)
    assert settings.session_cookie_name == f"dum_session{suffix}"
    assert settings.sign_in_cookie_name == f"dum_signin{suffix}"
    assert settings.trust_cookie_name == f"dum_trust{suffix}"


def test_https_cookie_names_keep_the_host_prefix(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "https://dum.example.gov:8443")
    assert settings.session_cookie_name == "__Host-dum_session"
    assert settings.sign_in_cookie_name == "__Host-dum_signin"
    assert settings.trust_cookie_name == "__Host-dum_trust"


def test_signing_in_on_one_port_leaves_the_other_instance_signed_in(client, pilot_user, monkeypatch):
    """Production on 3014 and staging on 3015 of one host: a sign-in to one
    sets a cookie the other does not read, so it cannot replace the other's."""
    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "http://192.0.2.10:3014")
    production = client.post("/api/auth/login", headers={"Origin": "http://192.0.2.10:3014"},
                             json={"username": "pilot", "password": PILOT_PASSWORD})
    assert production.headers["set-cookie"].startswith("dum_session_3014=")

    monkeypatch.setattr(settings, "PUBLIC_ORIGIN", "http://192.0.2.10:3015")
    staging = client.post("/api/auth/login", headers={"Origin": "http://192.0.2.10:3015"},
                          json={"username": "pilot", "password": PILOT_PASSWORD})
    assert staging.headers["set-cookie"].startswith("dum_session_3015=")


def test_a_bearer_that_is_not_an_api_token_gets_no_exemption(bare, admin_user):
    """Only "Bearer dum_..." skips the check: a junk Authorization value cannot
    carry a cross-site change made with the cookie past it."""
    raw = session_cookie(admin_user)
    resp = bare.post("/api/backup/import", headers={
        **_cookie_only(raw), "Authorization": "Bearer junk", "Origin": "https://evil.example.com"},
        files={"file": ("b.zip", b"PK\x05\x06" + b"\x00" * 18, "application/zip")})
    assert resp.status_code == 403
    assert resp.json()["detail"] == REFUSED_DETAIL


# 7. Sign-in from the wrong address -------------------------------------------------

def test_sign_in_from_another_address_names_the_right_one(bare, pilot_user, caplog):
    with caplog.at_level(logging.WARNING, logger="app.routers.auth"):
        resp = bare.post("/api/auth/login", headers={"Origin": "http://192.0.2.10:3014"},
                         json={"username": "pilot", "password": PILOT_PASSWORD})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "This app is set up for https://testserver; open it there."
    assert "set-cookie" not in resp.headers
    assert "PUBLIC_ORIGIN" in caplog.text


def test_setup_from_another_address_is_refused(bare, db, tmp_path, monkeypatch):
    from app.routers.backup import _install_token_path
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    with open(_install_token_path(), "w") as f:
        f.write("install-token")
    resp = bare.post("/api/auth/setup", headers={"X-Install-Token": "install-token", "Origin": "http://192.0.2.10"},
                     json={"username": "founder", "password": "FounderPassw0rd!", "display_name": "Founder"})
    assert resp.status_code == 400
    assert "open it there" in resp.json()["detail"]


def test_sign_in_with_the_right_or_no_origin_works(bare, pilot_user):
    for headers in ({"Origin": "https://testserver"}, {}):
        resp = bare.post("/api/auth/login", headers=headers, json={"username": "pilot", "password": PILOT_PASSWORD})
        assert resp.status_code == 200, resp.text
        bare.cookies.clear()


# 8. Profile saves that change nothing -----------------------------------------------

def test_saving_a_profile_with_no_email_unchanged_keeps_other_sessions(client, db, pilot_user):
    """The page sends "" for a user with no email; that is not a change."""
    assert pilot_user.email is None
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)

    resp = client.patch(ME, headers=cookie_headers(here), json={"email": ""})

    assert resp.status_code == 200, resp.text
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 200
    assert db.query(AuditLog).filter(AuditLog.action == "update", AuditLog.entity_type == "user").count() == 0


def test_linking_a_pilot_that_fills_the_email_ends_the_users_sessions(client, db, pilot_user, admin_headers):
    from app.models.pilot import Pilot
    pilot = Pilot(first_name="Kim", last_name="Ray", email="kim@example.com", status="active")
    db.add(pilot)
    db.commit()
    raw = session_cookie(pilot_user)

    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers, json={"pilot_id": pilot.id})

    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "kim@example.com"
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401
