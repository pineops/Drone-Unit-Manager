"""Input and resource limits (security redesign, phase 2).

Each test here fails when its change is reverted: capped sign-in fields, the
pixel limit on images, fixed error messages, path containment, byte-wise
signature comparison, geocoding cache and throttle, weather bounds, the report
body cap, the SMTP port check and the Skydio client's logging and URL quoting.
"""

import io
import json
import logging
import os
import struct
import sys
import time
import warnings
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import openpyxl
import pytest
from fastapi import HTTPException
from PIL import Image as PILImage
from PIL import ImageFile

import app.main as main
import app.routers.adsb as adsb
import app.routers.backup as backup
import app.routers.export as export
import app.routers.geocode as geocode
import app.routers.import_router as import_router
import app.routers.photos as photos_router
import app.routers.sync as sync_router
from app.config import settings
from app.constants import ROW_NOT_IMPORTED
from app.integrations.base import ProviderCredentials
from app.integrations.skydio import SkydioProvider
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.mission_log import MissionLog
from app.models.mission_log_pilot import MissionLogPilot
from app.models.photo import Photo
from app.models.pilot import Pilot
from app.models.setting import Setting
from app.models.vehicle import Vehicle
from app.routers.backup import _install_token_path, build_backup_archive, verify_install_token
from app.services import backup_jobs, brinc_import, email_digest, excel_import, jobs
from app.services.flight_log_import import parse_airdata_json
from app.services import sync_lock
from app.services.audit_capture import actor_fields
from app.services.file_validation import (
    LOGO_MAX_PIXELS, PHOTO_MAX_PIXELS, enable_decompression_bomb_errors, exceeds_pixel_limit,
)
from tests.conftest import ADMIN_PASSWORD
from tests.age_helpers import restore_upload

LOGIN_URL = "/api/auth/login"
CHANGE_PASSWORD_URL = "/api/auth/change-password"


# 1. Sign-in fields are capped -------------------------------------------------------

def test_overlong_username_is_refused_without_an_audit_row(client, db, admin_user):
    before = db.query(AuditLog).count()
    resp = client.post(LOGIN_URL, json={"username": "a" * 151, "password": ADMIN_PASSWORD})

    assert resp.status_code == 422
    assert db.query(AuditLog).count() == before


def test_overlong_password_is_refused_without_an_audit_row(client, db, admin_user):
    before = db.query(AuditLog).count()
    resp = client.post(LOGIN_URL, json={"username": "admin", "password": "p" * 256})

    assert resp.status_code == 422
    assert db.query(AuditLog).count() == before


def test_longest_allowed_sign_in_fields_still_reach_the_check(client, db, admin_user):
    resp = client.post(LOGIN_URL, json={"username": "a" * 150, "password": "p" * 255})

    assert resp.status_code == 401
    assert db.query(AuditLog).filter(AuditLog.action == "login_failed").count() == 1


def test_overlong_current_password_is_refused_without_an_audit_row(client, db, admin_headers):
    before = db.query(AuditLog).count()
    resp = client.post(CHANGE_PASSWORD_URL, headers=admin_headers,
                       json={"current_password": "p" * 256, "new_password": "NewPassw0rd!42"})

    assert resp.status_code == 422
    assert db.query(AuditLog).count() == before


# 2. Images are checked against the pixel limit before decode ------------------------

def _png_claiming(width: int, height: int) -> bytes:
    """A PNG whose header claims width x height pixels, with almost no pixel data."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"\x00" * 64)) + chunk(b"IEND", b""))


# 121 megapixels: over the 120 megapixel photo limit, under the 240 at which Pillow itself refuses.
HUGE_PNG = _png_claiming(11000, 11000)
# 99 megapixels: a large panorama, within the photo limit and over the 50 megapixel logo limit.
BIG_PNG = _png_claiming(9950, 9950)


def _small_png() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (4, 4), "red").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def photo_dir(tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    photos.mkdir()
    monkeypatch.setattr(photos_router, "UPLOAD_DIR", str(photos))
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return photos


@pytest.fixture
def no_decode(monkeypatch):
    """Fail loudly if any image is decoded."""
    def refuse(self):
        raise AssertionError("image was decoded")
    monkeypatch.setattr(ImageFile.ImageFile, "load", refuse)


@pytest.fixture
def bomb_warning_ignored():
    """Pillow's warning silenced, so only the explicit pixel check stands."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", PILImage.DecompressionBombWarning)
        yield


def test_startup_setup_makes_the_bomb_warning_an_error(monkeypatch):
    monkeypatch.setattr(PILImage, "MAX_IMAGE_PIXELS", 10)

    with warnings.catch_warnings():
        warnings.resetwarnings()  # drop the pytest.ini filter, so only the setup counts
        enable_decompression_bomb_errors()
        with pytest.raises(PILImage.DecompressionBombWarning):
            PILImage.open(io.BytesIO(_small_png()))


def test_photos_and_logos_have_their_own_pixel_limits():
    assert exceeds_pixel_limit(io.BytesIO(BIG_PNG), PHOTO_MAX_PIXELS) is False
    assert exceeds_pixel_limit(io.BytesIO(BIG_PNG), LOGO_MAX_PIXELS) is True
    assert exceeds_pixel_limit(io.BytesIO(HUGE_PNG), PHOTO_MAX_PIXELS) is True


def test_oversized_photo_is_refused_before_decode(client, db, admin_headers, photo_dir, no_decode,
                                                  bomb_warning_ignored):
    resp = client.post("/api/photos/upload", headers=admin_headers,
                       files={"file": ("big.png", HUGE_PNG, "image/png")})

    assert resp.status_code == 400
    assert "megapixels" in resp.json()["detail"]
    assert db.query(Photo).count() == 0
    assert not [p for p in photo_dir.rglob("*") if p.is_file()]


def test_request_time_thumbnail_skips_an_oversized_image(tmp_path, no_decode, bomb_warning_ignored):
    source = tmp_path / "big.png"
    source.write_bytes(HUGE_PNG)

    assert photos_router._render_thumbnail(str(source)) is None


class _Slots:
    """Stands in for the thumbnail semaphore; records whether it is held."""

    def __init__(self, free=True):
        self.free = free
        self.inside = False
        self.timeouts = []

    def acquire(self, timeout=None):
        self.timeouts.append(timeout)
        self.inside = self.free
        return self.free

    def release(self):
        self.inside = False


def test_upload_thumbnail_waits_for_the_shared_decode_slot(client, admin_headers, photo_dir, monkeypatch):
    slots = _Slots()
    held = []
    real_render = photos_router._render_thumbnail

    def render(path):
        held.append(slots.inside)
        return real_render(path)

    monkeypatch.setattr(photos_router, "_thumbnail_builds", slots)
    monkeypatch.setattr(photos_router, "_render_thumbnail", render)

    resp = client.post("/api/photos/upload", headers=admin_headers,
                       files={"file": ("small.png", _small_png(), "image/png")})

    assert resp.status_code == 200, resp.text
    assert held == [True]
    assert slots.timeouts == [photos_router.THUMB_BUILD_WAIT_SECONDS]


def test_upload_saves_without_a_thumbnail_when_no_slot_frees(client, db, admin_headers, photo_dir, monkeypatch):
    monkeypatch.setattr(photos_router, "_thumbnail_builds", _Slots(free=False))

    resp = client.post("/api/photos/upload", headers=admin_headers,
                       files={"file": ("small.png", _small_png(), "image/png")})

    assert resp.status_code == 200, resp.text
    assert db.get(Photo, resp.json()["id"]).thumbnail_path is None


def test_oversized_logo_is_refused(client, admin_headers, tmp_path, monkeypatch, no_decode):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))

    resp = client.post("/api/settings/logo", headers=admin_headers,
                       files={"file": ("logo.png", BIG_PNG, "image/png")})

    assert resp.status_code == 400
    assert not (tmp_path / "org" / "logo.png").exists()


def test_report_logo_over_the_limit_is_not_decoded(tmp_path, no_decode):
    from app.routers.reports import _logo_image
    source = tmp_path / "logo.png"
    source.write_bytes(BIG_PNG)

    with pytest.raises(PILImage.DecompressionBombError):
        _logo_image(str(source), 100)


# 3. Error responses carry fixed messages; the detail goes to the log ----------------

SECRET = "internal-detail-5f2a"


def _raise_secret(*args, **kwargs):
    raise ValueError(SECRET)


def test_adsb_failure_does_not_echo_the_exception(client, admin_headers, mock_httpx, monkeypatch):
    monkeypatch.setattr(adsb, "_cache", {"data": None, "timestamp": 0, "key": ""})

    def handler(request):
        raise httpx.ConnectError(SECRET)

    mock_httpx(handler)
    resp = client.get("/api/adsb/nearby", params={"lat": 38.37, "lon": -98.2}, headers=admin_headers)

    assert resp.status_code == 200
    assert resp.json()["error"] == adsb.ADSB_UNAVAILABLE
    assert SECRET not in resp.text


def test_flights_csv_row_error_is_fixed(client, admin_headers, monkeypatch, caplog):
    monkeypatch.setattr(export, "_parse_csv_flight_row", _raise_secret)

    resp = client.post("/api/export/flights/import", headers=admin_headers,
                       files={"file": ("flights.csv", b"Date,Case Number\n2026-01-02,1\n", "text/csv")})

    assert resp.status_code == 200, resp.text
    assert resp.json()["errors"] == [f"Row 1: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_flight_log_zip_entry_error_is_fixed(db, caplog):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("flight.json", "{}")
    archive.seek(0)

    def telemetry_sessions():
        yield MagicMock()

    results = export._import_zip_flight_logs(archive, db, _raise_secret, telemetry_sessions, user_id=1)

    assert results["errors"] == [f"flight.json: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_skydio_sheet_row_error_is_fixed(db, monkeypatch, caplog):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Skydio"
    ws.append(["Flight ID", "Vehicle", "Pilot"])
    ws.append(["F1", "X10-1", "Sam Field"])
    buf = io.BytesIO()
    wb.save(buf)
    monkeypatch.setattr(excel_import, "_process_skydio_row", _raise_secret)

    errors = excel_import.import_excel(db, buf.getvalue())["errors"]

    assert errors and all(SECRET not in e for e in errors)
    assert errors[-1].endswith(ROW_NOT_IMPORTED)
    assert SECRET in caplog.text


def test_skydio_csv_row_error_is_fixed(db, monkeypatch, caplog):
    monkeypatch.setattr(excel_import, "_process_skydio_row", _raise_secret)

    result = excel_import.import_skydio_csv(db, b"Flight ID,Vehicle,Pilot\nF1,X10-1,Sam Field\n")

    assert result["errors"] == [f"Row 2: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_pilot_info_row_error_is_fixed(db, monkeypatch, caplog):
    monkeypatch.setattr(excel_import, "_find_or_create_pilot", _raise_secret)
    result = excel_import._new_import_result()

    excel_import._import_pilot_row(("Sam Field",), 7, db, {}, result)

    assert result["errors"] == [f"Pilot Info row 7: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_unreadable_install_token_is_a_fixed_error(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    os.makedirs(_install_token_path())  # a folder where the file should be cannot be read

    resp = client.post("/api/backup/import", headers={"X-Install-Token": "any-token"},
                       files={"file": ("backup.zip", b"PK", "application/zip")})

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Could not read the install token"


def test_failed_telemetry_restore_is_a_fixed_error(client, db, admin_headers, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    (tmp_path / "uploads").mkdir()
    spooled, _ = build_backup_archive(db, include_telemetry=True)
    archive = spooled.read()
    monkeypatch.setattr(backup, "_restore_telemetry", _raise_secret)

    resp = client.post("/api/backup/import", headers=admin_headers,
                       **restore_upload(archive, confirm_restore="REPLACE ALL DATA"))

    assert resp.status_code == 500
    assert SECRET not in resp.text


def test_failed_job_reports_a_fixed_error(caplog):
    job_id = jobs.start("demo", _raise_secret)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and jobs.get(job_id)["status"] == "running":
        time.sleep(0.01)

    job = jobs.get(job_id)
    assert job["status"] == "failed"
    assert SECRET not in job["error"]
    assert SECRET in caplog.text


# 4. File containment refuses a sibling folder that shares the prefix ----------------

needs_symlinks = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need Linux")


@pytest.fixture
def sibling(tmp_path, monkeypatch):
    """UPLOAD_DIR at uploads/, and a folder beside it named uploads-evil/."""
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    evil = tmp_path / "uploads-evil"
    evil.mkdir()
    (evil / "profile.png").write_bytes(_small_png())
    (evil / "secret.pdf").write_bytes(b"%PDF-1.4 secret")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(uploads))
    return uploads, evil


def test_spa_refuses_a_sibling_of_the_static_folder(tmp_path, monkeypatch):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html></html>")
    (tmp_path / "static-evil").mkdir()
    (tmp_path / "static-evil" / "secret.txt").write_text("secret")
    monkeypatch.setattr(main, "_static_dir", str(static))

    with pytest.raises(HTTPException) as refused:
        main.serve_spa("../static-evil/secret.txt")

    assert refused.value.status_code == 403


def test_document_in_a_sibling_folder_is_refused(client, db, admin_headers, sibling):
    _, evil = sibling
    doc = Document(entity_type="general", document_type="other", title="T", filename="secret.pdf",
                   file_path=str(evil / "secret.pdf"), mime_type="application/pdf", file_size_bytes=15)
    db.add(doc)
    db.commit()

    resp = client.get(f"/api/documents/{doc.id}/view", headers=admin_headers)

    assert resp.status_code == 403


@needs_symlinks
def test_pilot_photo_linked_to_a_sibling_folder_is_refused(client, db, admin_headers, sibling):
    uploads, evil = sibling
    pilot = Pilot(first_name="Sam", last_name="Field", status="active")
    db.add(pilot)
    db.commit()
    (uploads / "photos" / "pilots").mkdir(parents=True)
    (uploads / "photos" / "pilots" / str(pilot.id)).symlink_to(evil, target_is_directory=True)

    resp = client.get(f"/api/pilots/{pilot.id}/photo/view", headers=admin_headers)

    assert resp.status_code == 403


@needs_symlinks
def test_vehicle_photo_linked_to_a_sibling_folder_is_refused(client, db, admin_headers, sibling):
    uploads, evil = sibling
    vehicle = Vehicle(serial_number="SN-1", manufacturer="Skydio", model="X10", status="active")
    db.add(vehicle)
    db.commit()
    (uploads / "photos" / "vehicles").mkdir(parents=True)
    (uploads / "photos" / "vehicles" / str(vehicle.id)).symlink_to(evil, target_is_directory=True)

    resp = client.get(f"/api/vehicles/{vehicle.id}/photo/view", headers=admin_headers)

    assert resp.status_code == 403


@needs_symlinks
@pytest.mark.parametrize("kind, model", [("pilots", "pilot"), ("vehicles", "vehicle")])
def test_profile_photo_file_linked_outside_the_uploads_is_refused(client, db, admin_headers, sibling, kind, model):
    uploads, evil = sibling
    record = (Pilot(first_name="Sam", last_name="Field", status="active") if model == "pilot"
              else Vehicle(serial_number="SN-2", manufacturer="Skydio", model="X10", status="active"))
    db.add(record)
    db.commit()
    folder = uploads / "photos" / kind / str(record.id)
    folder.mkdir(parents=True)
    (folder / "profile.png").symlink_to(evil / "profile.png")

    resp = client.get(f"/api/{kind}/{record.id}/photo/view", headers=admin_headers)

    assert resp.status_code == 403


# 5. Signature and token comparisons work on bytes -----------------------------------

def test_non_ascii_photo_signature_gets_401(client):
    exp = int(time.time()) + 600

    resp = client.get("/api/photos/1/view", params={"sig": "\u00e9" * 64, "exp": exp})

    assert resp.status_code == 401


@pytest.fixture
def install_token(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    with open(_install_token_path(), "w") as f:
        f.write("plain-install-token")


def test_non_ascii_install_token_is_refused_on_import(client, install_token):
    resp = client.post("/api/backup/import", headers={"X-Install-Token": "t\u00f6ken".encode()},
                       files={"file": ("backup.zip", b"PK", "application/zip")})

    assert resp.status_code == 403


def test_non_ascii_install_token_does_not_verify(install_token):
    assert verify_install_token("t\u00f6ken") is False


# 6. Geocoding is cached and throttled; weather coordinates are bounded --------------

def _counting_nominatim(mock_httpx, body):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=body)

    mock_httpx(handler)
    return calls


def test_reverse_geocode_is_cached_by_rounded_coordinates(client, admin_headers, mock_httpx):
    calls = _counting_nominatim(mock_httpx, {"display_name": "1 Test Way, Anytown"})

    first = client.get("/api/geocode/reverse", params={"lat": 39.833011, "lon": -98.585012}, headers=admin_headers)
    second = client.get("/api/geocode/reverse", params={"lat": 39.833014, "lon": -98.585009}, headers=admin_headers)

    assert first.json()["display_name"] == second.json()["display_name"] == "1 Test Way, Anytown"
    assert len(calls) == 1


def test_forward_geocode_is_cached(client, admin_headers, mock_httpx):
    calls = _counting_nominatim(mock_httpx, [{"lat": "39.8", "lon": "-98.5", "display_name": "Anytown"}])

    for _ in range(2):
        assert client.get("/api/geocode", params={"q": "Anytown"}, headers=admin_headers).status_code == 200

    assert len(calls) == 1


def test_geocode_keeps_to_one_request_a_second(client, admin_headers, mock_httpx, monkeypatch):
    calls = _counting_nominatim(mock_httpx, [{"lat": "39.8", "lon": "-98.5", "display_name": "Anytown"}])
    sleeps = []
    monkeypatch.setattr(geocode, "time", SimpleNamespace(monotonic=lambda: 1000.0, sleep=sleeps.append))

    client.get("/api/geocode", params={"q": "Anytown"}, headers=admin_headers)
    client.get("/api/geocode", params={"q": "Othertown"}, headers=admin_headers)

    assert len(calls) == 2
    assert sleeps == [1.0]


def test_geocode_refuses_a_lookup_queued_past_the_wait_cap(client, admin_headers, mock_httpx, monkeypatch):
    calls = _counting_nominatim(mock_httpx, [{"lat": "39.8", "lon": "-98.5", "display_name": "Anytown"}])
    sleeps = []
    monkeypatch.setattr(geocode, "time", SimpleNamespace(monotonic=lambda: 1000.0, sleep=sleeps.append))

    statuses = [client.get("/api/geocode", params={"q": f"Town {n}"}, headers=admin_headers).status_code
                for n in range(4)]

    assert statuses == [200, 200, 200, 429]
    assert sleeps == [1.0, 2.0]
    assert len(calls) == 3


def test_parallel_lookups_finish_in_bounded_time(mock_httpx):
    _counting_nominatim(mock_httpx, [{"lat": "39.8", "lon": "-98.5", "display_name": "Anytown"}])
    # No switch is stored, so address lookup reads as on without a database.
    no_settings = SimpleNamespace(get=lambda model, key: None)

    def lookup(n):
        try:
            geocode.geocode(f"Town {n}", None, no_settings)
            return 200
        except HTTPException as exc:
            return exc.status_code

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = sorted(pool.map(lookup, range(6)))
    elapsed = time.monotonic() - started

    assert statuses == [200, 200, 200, 429, 429, 429]
    assert elapsed < 4


@pytest.mark.parametrize("lat, lon", [(91, 0), (-91, 0), (0, 181), (0, -181)])
def test_weather_coordinates_are_bounded(client, admin_headers, lat, lon):
    resp = client.get("/api/weather/briefing", params={"lat": lat, "lon": lon}, headers=admin_headers)

    assert resp.status_code == 422


# 8. SMTP port checked on save; Skydio client logging and URL quoting ----------------

@pytest.mark.parametrize("port", ["0", "65536", "abc", " "])
def test_bulk_save_refuses_a_bad_smtp_port(client, db, admin_headers, port):
    resp = client.put("/api/settings/bulk", headers=admin_headers, json=[{"key": "smtp_port", "value": port}])

    assert resp.status_code == 422
    assert db.query(Setting).filter(Setting.key == "smtp_port").count() == 0


def test_single_save_refuses_a_bad_smtp_port(client, admin_headers):
    resp = client.put("/api/settings", headers=admin_headers, json={"key": "smtp_port", "value": "70000"})

    assert resp.status_code == 422


def test_valid_smtp_port_saves(client, db, admin_headers):
    resp = client.put("/api/settings/bulk", headers=admin_headers, json=[{"key": "smtp_port", "value": "465"}])

    assert resp.status_code == 200
    assert db.query(Setting).filter(Setting.key == "smtp_port").one().value == "465"


def test_blank_smtp_port_saves_and_the_sender_uses_587(client, db, admin_headers, monkeypatch):
    ports = []

    class FakeSMTP:
        def __init__(self, host, port, **kwargs):
            ports.append(port)

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(email_digest.smtplib, "SMTP", FakeSMTP)
    resp = client.put("/api/settings/bulk", headers=admin_headers, json=[
        {"key": "smtp_port", "value": ""}, {"key": "smtp_host", "value": "mail.example.test"},
        {"key": "smtp_from_address", "value": "unit@example.test"}, {"key": "smtp_tls", "value": "false"},
    ])

    assert resp.status_code == 200
    db.expire_all()
    assert email_digest.send_email("pilot@example.test", "s", "<p>x</p>", db)
    assert ports == [587]


SKYDIO_CREDS = ProviderCredentials(api_token="t", token_id="id")


def test_skydio_whoami_answer_is_not_logged(mock_httpx, caplog):
    caplog.set_level(logging.INFO, logger="app.integrations.skydio")
    mock_httpx(lambda request: httpx.Response(200, json={"email": "pilot@example.test", "name": "Sam Field"}))

    assert SkydioProvider().validate_credentials(SKYDIO_CREDS) is True
    assert "Skydio credentials valid" in caplog.text
    assert "pilot@example.test" not in caplog.text


def _capturing_skydio(mock_httpx, body):
    paths = []

    def handler(request):
        paths.append(request.url.raw_path)
        return httpx.Response(200, json=body)

    mock_httpx(handler)
    return paths


def test_skydio_flight_id_is_quoted_in_the_detail_url(mock_httpx):
    paths = _capturing_skydio(mock_httpx, {"flight": {"id": "x"}})

    SkydioProvider().get_flight_detail(SKYDIO_CREDS, "../vehicles?x=1")

    assert paths == [b"/api/v0/flight/..%2Fvehicles%3Fx%3D1"]


def test_skydio_flight_id_is_quoted_in_the_telemetry_url(mock_httpx):
    paths = _capturing_skydio(mock_httpx, {"data": []})

    SkydioProvider().get_flight_telemetry(SKYDIO_CREDS, "a/b")

    assert paths == [b"/api/v1/flight/a%2Fb/telemetry"]


def _wait_for_job(job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and jobs.get(job_id)["status"] == "running":
        time.sleep(0.01)
    return jobs.get(job_id)


def _skydio_error(status):
    request = httpx.Request("GET", "https://api.skydio.com/api/v0/flights")
    return httpx.HTTPStatusError(SECRET, request=request, response=httpx.Response(status, request=request))


@pytest.mark.parametrize("error, shown", [
    (_skydio_error(401), sync_router.TOKEN_REJECTED),
    (_skydio_error(403), sync_router.TOKEN_REJECTED),
    (_skydio_error(503), sync_router.SKYDIO_UNREACHABLE),
    (httpx.ConnectError(SECRET), sync_router.SKYDIO_UNREACHABLE),
    (ValueError(SECRET), jobs.JOB_FAILED),
])
def test_failed_sync_job_shows_a_fixed_reason(admin_user, error, shown):
    def work(db):
        raise error

    job = _wait_for_job(sync_router._start_job("sync", work, actor_fields(admin_user))["job_id"])
    assert sync_lock._lock.acquire(timeout=5)  # the job hands the sync lock back
    sync_lock._lock.release()

    assert job["status"] == "failed"
    assert job["error"] == shown


def test_unparseable_import_file_is_a_fixed_error(client, admin_headers, monkeypatch):
    monkeypatch.setattr(import_router, "parse_file", _raise_secret)

    resp = client.post("/api/import/preview", headers=admin_headers,
                       files={"file": ("logs.csv", b"a,b\n1,2\n", "text/csv")})

    assert resp.status_code == 400
    assert "Could not parse file" in resp.json()["detail"]
    assert SECRET not in resp.text


def test_import_log_row_error_is_fixed(db, admin_user, caplog):
    result = import_router._commit_logs(db, [{}], {}, admin_user.id, _raise_secret,
                                        MissionLog, MissionLogPilot, "mission_log_id")

    assert result["errors"] == [f"Row 2: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_import_maintenance_row_error_is_fixed(db, admin_user, monkeypatch, caplog):
    monkeypatch.setattr(import_router, "_maintenance_records_for_row", _raise_secret)

    result = import_router._commit_maintenance(db, [{}], {}, admin_user.id)

    assert result["errors"] == [f"Row 2: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_brinc_row_error_is_fixed(db, monkeypatch, caplog):
    monkeypatch.setattr(brinc_import, "_accept_row", _raise_secret)

    result = brinc_import.import_brinc_csv(db, b"Flight Id,Start Time\nF1,2026-01-02 10:00\n", geocode=False)

    assert result["errors"] == [f"Row 2: {ROW_NOT_IMPORTED}"]
    assert SECRET in caplog.text


def test_failed_scheduled_backup_stores_a_fixed_error(db, tmp_path, monkeypatch, caplog, backup_key):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path / "uploads")
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(backup_jobs, "SessionLocal", lambda: db)
    monkeypatch.setattr(backup_jobs, "write_backup_archive", _raise_secret)

    backup_jobs.run_scheduled_backup()

    stored = json.loads(db.query(Setting).filter(Setting.key == "last_backup_result").one().value)
    assert stored == {"at": stored["at"], "ok": False, "error": backup_jobs.BACKUP_FAILED}
    assert SECRET in caplog.text


def test_invalid_flight_log_json_is_a_fixed_error():
    assert parse_airdata_json("{oops")["error"] == "Invalid JSON"


def test_skydio_flight_sync_does_not_log_record_values(mock_httpx, caplog):
    caplog.set_level(logging.INFO, logger="app.integrations.skydio")
    mock_httpx(lambda request: httpx.Response(200, json=[{"flight_id": "F1", "user_email": "pilot@example.test"}]))

    SkydioProvider().sync_flights(SKYDIO_CREDS)

    assert "user_email" in caplog.text  # the field names are still logged
    assert "pilot@example.test" not in caplog.text
