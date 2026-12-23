"""Backup restore coverage: _parse_rows and the /api/backup/import round trip.

The export side is covered by test_backup.py and test_backup_memory.py; the
restore side had none, which is why this file exists before that code is
refactored. It pins:

* _parse_rows: ISO datetime/date revival, None and non-temporal passthrough, a
  malformed value falling back to the raw string, and the legacy column rename.
* A full round trip via the install-token (fresh-install) auth path: build an
  archive from a seeded database, wipe every table, import the archive, and
  confirm the main tables, an uploaded file, and telemetry all come back, the
  install token is retired, and the response counts are right.

The round trip is the faithful test for the restore: it drives the real
endpoint (auth, ZIP parsing, FK-off bulk insert, telemetry chunk insert, upload
extraction, token retirement) rather than any one piece in isolation.
"""

import io
import json
import zipfile
from datetime import date, datetime, time, timezone

from sqlalchemy import text

from app.config import settings as app_settings
from app.routers.backup import build_backup_archive, EXPORT_ORDER, _install_token_path
from app.models.pilot import Pilot
from app.models.vehicle import Vehicle
from app.models.flight import Flight
from app.models.setting import Setting
from app.models.telemetry import TelemetryPoint
from app.models.flight_requirement import (
    FlightRequirement, FlightRequirementModel, FlightRequirementNotice, FlightRequirementPilot,
    FlightRequirementPurpose, FlightRequirementResult, FlightRequirementTemplate,
)

from app.constants import SECRET_KEYS
from app.services.secrets import is_encrypted, read_secret
from tests.audit_helpers import clear_audit_log
from tests.session_auth import cookie_headers, response_cookie, sign_in
from tests.age_helpers import restore_upload

IMPORT_URL = "/api/backup/import"


# --- _parse_rows ------------------------------------------------------------

def test_parse_rows_revives_iso_datetime_and_date():
    from app.routers.backup import _parse_rows
    rows = [{"id": 1, "date": "2025-06-01", "takeoff_time": "2025-06-01T13:30:00", "purpose": "Patrol"}]

    parsed = _parse_rows(rows, Flight)

    assert parsed[0]["date"] == date(2025, 6, 1)
    assert parsed[0]["takeoff_time"] == datetime(2025, 6, 1, 13, 30)
    assert parsed[0]["purpose"] == "Patrol"      # non-temporal column untouched


def test_parse_rows_keeps_none_values():
    from app.routers.backup import _parse_rows
    parsed = _parse_rows([{"id": 1, "date": None, "takeoff_time": None}], Flight)
    assert parsed[0]["date"] is None
    assert parsed[0]["takeoff_time"] is None


def test_parse_rows_tolerates_a_malformed_temporal_value():
    """A bad date string falls back to the raw value rather than raising, so one
    corrupt cell cannot abort a whole restore."""
    from app.routers.backup import _parse_rows
    parsed = _parse_rows([{"id": 1, "date": "not-a-date"}], Flight)
    assert parsed[0]["date"] == "not-a-date"


def test_parse_rows_applies_legacy_column_rename():
    from app.routers.backup import _parse_rows
    from app.models.battery import Battery
    parsed = _parse_rows([{"serial_number": "B-1", "purchase_date": "2024-01-01"}], Battery)
    assert "purchase_date" not in parsed[0]
    assert parsed[0]["acquired_date"] == date(2024, 1, 1)   # renamed AND parsed


def test_parse_rows_revives_iso_time():
    from app.routers.backup import _parse_rows
    parsed = _parse_rows([{"id": 1, "window_start_time": "22:30:00", "window_end_time": None}],
                         FlightRequirement)
    assert parsed[0]["window_start_time"] == time(22, 30)
    assert parsed[0]["window_end_time"] is None


# --- full round trip --------------------------------------------------------

def _clear_all(db, telemetry_db):
    """Empty every backed-up table so the restore has a clean target (the
    restore inserts with explicit ids and would otherwise hit PK conflicts)."""
    clear_audit_log(db)  # sealed entries need the triggers lifted
    db.execute(text("PRAGMA foreign_keys=OFF"))
    for name, model in EXPORT_ORDER:
        if name != "audit_logs":
            db.execute(model.__table__.delete())
    db.commit()
    db.execute(text("PRAGMA foreign_keys=ON"))
    telemetry_db.query(TelemetryPoint).delete()
    telemetry_db.commit()


def test_backup_import_round_trip(client, db, telemetry_db, tmp_path, monkeypatch):
    # Isolate the upload and data directories to tmp so the archive walk and the
    # install-token file never touch the real filesystem.
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    (upload_dir / "documents").mkdir()
    (upload_dir / "documents" / "evidence.txt").write_text("body-camera notes")
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)

    # Seed representative data across tiers, plus one telemetry point.
    p = Pilot(first_name="Ana", last_name="Alvarez", status="active")
    v = Vehicle(serial_number="SN-1", manufacturer="Skydio", model="X10", status="active")
    db.add_all([p, v]); db.commit(); db.refresh(p); db.refresh(v)
    db.add(Flight(date=date(2025, 6, 1), pilot_id=p.id, vehicle_id=v.id,
                  duration_seconds=600, external_id="F-1", purpose="Patrol"))
    db.add(Setting(key="org_name", value="Drone Squad"))
    db.commit()
    telemetry_db.add(TelemetryPoint(flight_id=1, timestamp_ms=0, lat=28.5, lon=-81.4,
                                    altitude_m=30.0, source="test"))
    telemetry_db.commit()

    # Build the archive from the seeded database.
    spooled, manifest = build_backup_archive(db, include_telemetry=True)
    archive = spooled.read()
    assert manifest["tables"]["flights"] == 1

    # Wipe everything, so this is a fresh-install target (no users -> the import
    # takes the install-token auth path).
    _clear_all(db, telemetry_db)
    assert db.query(Flight).count() == 0

    # Write the install token the endpoint will check.
    token = "round-trip-install-token"
    with open(_install_token_path(), "w") as f:
        f.write(token)

    resp = client.post(
        IMPORT_URL,
        headers={"X-Install-Token": token},
        **restore_upload(archive),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["telemetry_imported"] is True
    assert body["files_restored"] == 1
    assert body["rows_imported"] >= 3     # pilot + vehicle + flight + setting

    # The rows are actually back (query fresh; the import committed on its own session).
    db.expire_all()
    assert db.query(Pilot).filter_by(last_name="Alvarez").count() == 1
    flight = db.query(Flight).filter_by(external_id="F-1").one()
    assert flight.date == date(2025, 6, 1)          # date revived, not a string
    assert flight.duration_seconds == 600
    assert db.query(Setting).filter_by(key="org_name").one().value == "Drone Squad"

    telemetry_db.expire_all()
    assert telemetry_db.query(TelemetryPoint).count() == 1

    # The uploaded file was extracted back to disk.
    assert (upload_dir / "documents" / "evidence.txt").read_text() == "body-camera notes"

    # A restore blanks every password hash, so the install is left with no usable
    # login. The same install token is kept in place (not retired, not replaced)
    # so the operator can reactivate an admin on the setup screen; it is retired
    # only once that succeeds.
    token_file = tmp_path / "install_token.txt"
    assert token_file.exists()
    assert token_file.read_text().strip() == token   # unchanged, not a new token


def test_restore_round_trips_logins_api_tokens_and_secrets(
        client, db, telemetry_db, admin_user, tmp_path, monkeypatch):
    """A backup restores everything: password hashes, API tokens and secret
    settings come back, so the restored install has working logins and tokens
    and needs no install-token reclaim."""
    from app.models.api_token import ApiToken
    from app.models.user import User
    from app.services.api_tokens import generate_token, hash_token
    from tests.conftest import ADMIN_PASSWORD

    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)

    raw = generate_token()
    expires = datetime(2030, 1, 1, 12, 0)
    db.add(ApiToken(name="integration", token_hash=hash_token(raw), token_prefix=raw[:12],
                    user_id=admin_user.id, permissions='{"flights.view": "yes"}', sensitive="{}",
                    expires_at=expires, last_used_at=datetime(2026, 1, 2, 3, 4)))
    db.add(ApiToken(name="old", token_hash=hash_token("dum_revoked"), token_prefix="dum_revoked",
                    user_id=admin_user.id, revoked_at=datetime(2026, 2, 1)))
    db.add_all([Setting(key="smtp_password", value="smtp-secret"),
                Setting(key="skydio_api_token", value="skydio-secret"),
                Setting(key="skydio_token_id", value="skydio-id")])
    db.commit()
    admin_hash = admin_user.password_hash

    archive = build_backup_archive(db, include_telemetry=False)[0].read()
    _clear_all(db, telemetry_db)

    token = "logins-install-token"
    with open(_install_token_path(), "w") as f:
        f.write(token)
    resp = client.post(IMPORT_URL, headers={"X-Install-Token": token},
                       **restore_upload(archive))
    assert resp.status_code == 200, resp.text

    db.expire_all()
    assert db.query(User).filter_by(username="admin").one().password_hash == admin_hash
    restored = {t.name: t for t in db.query(ApiToken).all()}
    assert restored["integration"].token_hash == hash_token(raw)
    assert restored["integration"].permissions == '{"flights.view": "yes"}'
    assert restored["integration"].sensitive == "{}"
    assert restored["integration"].expires_at.replace(tzinfo=None) == expires
    assert restored["integration"].last_used_at is not None
    assert restored["integration"].user_id == admin_user.id
    assert restored["old"].revoked_at is not None
    # Restored, and encrypted under this install's SECRETS_KEY on the way in.
    assert read_secret(db, "smtp_password") == "smtp-secret"
    assert read_secret(db, "skydio_api_token") == "skydio-secret"
    assert read_secret(db, "skydio_token_id") == "skydio-id"
    assert all(is_encrypted(s.value) for s in db.query(Setting).filter(Setting.key.in_(SECRET_KEYS)))

    # A usable login exists again, so no recovery and no install token.
    assert client.get("/api/auth/setup-required").json() == {"setup_required": False, "recovery": False}
    assert not (tmp_path / "install_token.txt").exists()

    login = sign_in(client, "admin", ADMIN_PASSWORD)
    assert login.status_code == 200, login.text
    assert client.get("/api/auth/me", headers=cookie_headers(response_cookie(login))).status_code == 200

    # The restored API token authenticates; the revoked one still does not.
    assert client.get("/api/flights", headers={"Authorization": f"Bearer {raw}"}).status_code == 200
    assert client.get("/api/flights", headers={"Authorization": "Bearer dum_revoked"}).status_code == 401


def _seed_requirement_tables(db):
    """One row in each flight requirement table, using every column type they add:
    Time, Date, UTCDateTime and JSON."""
    pilot = Pilot(first_name="Ana", last_name="Alvarez", status="active")
    db.add(pilot)
    db.commit()
    stamp = datetime(2026, 10, 2, 3, 4, tzinfo=timezone.utc)
    req = FlightRequirement(
        name="Evening hour", period_type="calendar_month", start_date=date(2026, 9, 1),
        end_date=date(2027, 8, 31), recurring=True, model_mode="combined", time_mode="clock",
        window_start_time=time(22, 30), window_end_time=time(5, 15), target_minutes=60,
        active_changed_at=stamp, closed_through=date(2026, 9, 30))
    db.add(req)
    db.commit()
    db.add_all([
        FlightRequirementModel(requirement_id=req.id, model="X10"),
        FlightRequirementPurpose(requirement_id=req.id, purpose="Training"),
        FlightRequirementPilot(requirement_id=req.id, pilot_id=pilot.id, added_at=stamp),
        FlightRequirementResult(requirement_id=req.id, pilot_id=pilot.id, period_start=date(2026, 9, 1),
                                period_end=date(2026, 9, 30), status="met",
                                totals={"X10": {"minutes": 61, "flights": 2}},
                                target_snapshot={"window_start_time": "22:30"}, excused=False, saved_at=stamp),
        FlightRequirementNotice(requirement_id=req.id, pilot_id=pilot.id, period_start=date(2026, 9, 1),
                                kind="assigned", sent_at=stamp),
        FlightRequirementTemplate(name="Evening", settings={"time_mode": "clock", "window_start_time": "22:30"}),
    ])
    db.commit()
    return stamp


def test_restore_round_trips_the_flight_requirement_tables(client, db, telemetry_db, tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    stamp = _seed_requirement_tables(db)

    spooled, manifest = build_backup_archive(db, include_telemetry=False)
    archive = spooled.read()
    assert manifest["tables"]["flight_requirements"] == 1
    _clear_all(db, telemetry_db)

    token = "requirements-install-token"
    with open(_install_token_path(), "w") as f:
        f.write(token)
    resp = client.post(IMPORT_URL, headers={"X-Install-Token": token},
                       **restore_upload(archive))
    assert resp.status_code == 200, resp.text

    db.expire_all()
    req = db.query(FlightRequirement).one()
    assert (req.window_start_time, req.window_end_time) == (time(22, 30), time(5, 15))
    assert (req.start_date, req.end_date, req.closed_through) == (
        date(2026, 9, 1), date(2027, 8, 31), date(2026, 9, 30))
    assert req.active_changed_at == stamp
    assert [row.model for row in req.models] == ["X10"]
    assert [row.purpose for row in req.purposes] == ["Training"]
    assert req.pilots[0].added_at == stamp
    result = db.query(FlightRequirementResult).one()
    assert result.totals == {"X10": {"minutes": 61, "flights": 2}}
    assert result.target_snapshot == {"window_start_time": "22:30"}
    assert (result.period_start, result.saved_at, result.excused) == (date(2026, 9, 1), stamp, False)
    notice = db.query(FlightRequirementNotice).one()
    assert (notice.period_start, notice.kind, notice.sent_at) == (date(2026, 9, 1), "assigned", stamp)
    assert db.query(FlightRequirementTemplate).one().settings == {
        "time_mode": "clock", "window_start_time": "22:30"}


def test_backup_import_rejects_a_non_zip(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    # No users -> install-token path; write a matching token.
    clear_audit_log(db)  # sealed entries need the triggers lifted
    db.execute(text("PRAGMA foreign_keys=OFF"))
    for name, model in EXPORT_ORDER:
        if name != "audit_logs":
            db.execute(model.__table__.delete())
    db.commit()
    token = "tok"
    with open(_install_token_path(), "w") as f:
        f.write(token)

    resp = client.post(
        IMPORT_URL,
        headers={"X-Install-Token": token},
        files={"file": ("not.zip", b"this is not a zip", "application/zip")},
    )
    assert resp.status_code == 400


def test_backup_import_requires_auth(client, db, tmp_path, monkeypatch):
    """With users present, a missing bearer token is rejected before any work."""
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    from app.models.user import User
    from app.routers.auth import hash_password
    db.add(User(username="admin2", password_hash=hash_password("AdminPassw0rd!"),
                display_name="Admin Two", role="admin", is_active=True))
    db.commit()

    resp = client.post(IMPORT_URL, files={"file": ("b.zip", b"PK", "application/zip")})
    assert resp.status_code == 401


# --- replace semantics, streaming, and surfaced telemetry failure -----------

def test_backup_import_replaces_existing_rows(client, db, admin_user, admin_headers, tmp_path, monkeypatch):
    """A restore makes the database match the backup: rows present at import
    time but absent from the backup are gone afterward (replace, not merge)."""
    upload_dir = tmp_path / "uploads"; upload_dir.mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)

    db.add(Pilot(first_name="Keep", last_name="Me", status="active"))
    db.commit()
    archive = build_backup_archive(db, include_telemetry=False)[0].read()

    # Added after the snapshot -> must not survive the restore.
    db.add(Pilot(first_name="Gone", last_name="After", status="active"))
    db.add(Setting(key="added_later", value="x"))
    db.commit()

    resp = client.post(IMPORT_URL, headers=admin_headers, **restore_upload(archive, confirm_restore="REPLACE ALL DATA"))
    assert resp.status_code == 200, resp.text

    db.expire_all()
    last_names = {p.last_name for p in db.query(Pilot).all()}
    assert "Me" in last_names
    assert "After" not in last_names
    assert db.query(Setting).filter_by(key="added_later").count() == 0


def test_stream_json_array_handles_chunk_splits():
    """Objects that straddle read boundaries must still parse whole."""
    from app.routers.backup import _stream_json_array
    records = [{"i": n, "s": "x" * 40} for n in range(20)]
    blob = json.dumps(records).encode()
    # A tiny read size forces most objects to span several reads.
    assert list(_stream_json_array(io.BytesIO(blob), read_size=8)) == records


def test_stream_json_array_empty_array():
    from app.routers.backup import _stream_json_array
    assert list(_stream_json_array(io.BytesIO(b"[]"), read_size=4)) == []


def test_backup_import_surfaces_telemetry_failure(client, db, telemetry_db, tmp_path, monkeypatch):
    """A malformed telemetry.json must fail the import (500), not be swallowed
    behind an ok:true response as the old code did."""
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    _clear_all(db, telemetry_db)   # no users -> install-token path

    token = "tok-tel"
    with open(_install_token_path(), "w") as f:
        f.write(token)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"app_version": "x", "tables": {}}))
        zf.writestr("database.json", json.dumps({}))
        zf.writestr("telemetry.json", '[{"flight_id": 1, "timestamp_ms":')  # truncated

    resp = client.post(IMPORT_URL, headers={"X-Install-Token": token},
                       **restore_upload(buf.getvalue()))
    assert resp.status_code == 500
    assert "telemetry" in resp.text.lower()


# --- uploads folder matches the archive ----------------------------------------

def _uploads_zip(entries: dict) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def test_restore_uploads_removes_files_not_in_the_backup(tmp_path, monkeypatch):
    """A restore onto an existing data folder must not keep uploads added after
    the backup: the folder ends up matching the archive. Nothing outside the
    upload folder is touched."""
    from app.routers.backup import _restore_uploads
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    upload_dir = tmp_path / "uploads"
    (upload_dir / "documents").mkdir(parents=True)
    (upload_dir / "photos").mkdir()
    (upload_dir / "documents" / "kept.txt").write_text("old copy")
    (upload_dir / "documents" / "added-later.txt").write_text("orphan")
    (upload_dir / "photos" / "added-later.jpg").write_bytes(b"jpg")
    (tmp_path / "outside.txt").write_text("not an upload")

    zf = _uploads_zip({"manifest.json": "{}", "uploads/documents/kept.txt": "backup copy",
                       "uploads/org/logo.png": "png"})
    assert _restore_uploads(zf, str(upload_dir)) == 2

    assert (upload_dir / "documents" / "kept.txt").read_text() == "backup copy"
    assert (upload_dir / "org" / "logo.png").read_text() == "png"
    assert not (upload_dir / "documents" / "added-later.txt").exists()
    assert not (upload_dir / "photos" / "added-later.jpg").exists()
    assert (tmp_path / "outside.txt").read_text() == "not an upload"


def test_restore_uploads_keeps_a_file_whose_backup_entry_was_refused(tmp_path, monkeypatch):
    """An entry refused for size is still in the backup, so the copy on disk stays."""
    from app.routers import backup as backup_router
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(backup_router, "MAX_UPLOAD_ENTRY_BYTES", 3)
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    (upload_dir / "big.bin").write_text("on disk")

    zf = _uploads_zip({"uploads/big.bin": "too large"})
    assert backup_router._restore_uploads(zf, str(upload_dir)) == 0
    assert (upload_dir / "big.bin").read_text() == "on disk"


def test_restore_uploads_never_cleans_a_folder_that_holds_the_data_dir(tmp_path, monkeypatch):
    """If the upload folder were configured as the data folder, a cleanup would
    delete the databases. It is skipped instead."""
    from app.routers.backup import _restore_uploads
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    (tmp_path / "drone_unit_manager.db").write_bytes(b"db")

    zf = _uploads_zip({"uploads/a.txt": "a"})
    assert _restore_uploads(zf, str(tmp_path)) == 1
    assert (tmp_path / "drone_unit_manager.db").exists()


def test_restore_uploads_refuses_entries_that_escape_the_folder(tmp_path, monkeypatch):
    from app.routers.backup import _restore_uploads
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    zf = _uploads_zip({"uploads/../escaped.txt": "x", "uploads/ok.txt": "ok"})
    assert _restore_uploads(zf, str(upload_dir)) == 1
    assert not (tmp_path / "escaped.txt").exists()
    assert (upload_dir / "ok.txt").read_text() == "ok"


def test_a_key_from_a_backup_before_4_1_is_restored_with_permissions(db):
    """A 4.0.0 backup row has a read-only switch and areas, not permissions."""
    from app.routers import backup as backup_router

    legacy = {"id": 7, "name": "old", "token_hash": "h", "token_prefix": "dum_old", "user_id": 1,
              "read_only": True, "scopes": '["maintenance"]'}
    (row,) = backup_router._prepare_restore_rows(db, "api_tokens", [legacy])
    assert "read_only" not in row and "scopes" not in row
    assert row["permissions"] == '{"maintenance.view": "yes"}'
    assert row["sensitive"] == "{}"
