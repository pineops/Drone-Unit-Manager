"""Backups are encrypted with age, and a restore writes a snapshot first.

* Every backup the app writes, downloaded or scheduled, is encrypted to the
  backup public key set in Settings. Scheduled backups refuse to run without
  one, raise an admin alert and say so on the health page.
* A restore takes the encrypted file and its secret key in one request. The
  key is used for that request only: never stored, never logged. A wrong key
  changes nothing. A plain ZIP (from before 4.0.0) is refused.
* Before anything is replaced, a snapshot of both databases and the upload
  folder is written; the newest three are kept, and a restore whose snapshot
  fails replaces nothing.
* An archive declaring too many entries or oversized dumps is refused.
"""

import io
import json
import logging
import sqlite3
import tarfile
import zipfile

import pytest
from app.config import settings as app_settings
from app.models.alert import Alert
from app.models.audit_log import AuditLog
from app.models.pilot import Pilot
from app.models.setting import Setting
from app.routers import backup as backup_router
from app.routers.backup import CONFIRM_RESTORE_TEXT, build_backup_archive
from app.services import age_crypto, backup_jobs, restore_snapshot
from tests.age_helpers import decrypt, restore_upload

IMPORT_URL = "/api/backup/import"
EXPORT_URL = "/api/backup/export"
OTHER_SECRET = "AGE-SECRET-KEY-1" + "Q" * 58
# The example recipient in age's own README: a real public key, checksum included.
RECIPIENT = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p"
# The same key with its last character changed: the right shape, a wrong checksum.
TYPO = RECIPIENT[:-1] + "q"
# Kept before the suite points snapshots at each test's own folder.
REAL_SNAPSHOT_DIR = restore_snapshot.snapshot_dir


def _env(tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)


def _encrypted_backup(db, public_key) -> bytes:
    plain = build_backup_archive(db, include_telemetry=False)[0].read()
    return b"".join(age_crypto.encrypt_stream(iter([plain]), public_key))


def _restore(client, headers, content, **form):
    """Restore content: an age file as it is, a plain ZIP sealed first."""
    form.setdefault("confirm_restore", CONFIRM_RESTORE_TEXT)
    if not age_crypto.is_age_file(content[:len(age_crypto.AGE_HEADER)]):
        return client.post(IMPORT_URL, headers=headers, **restore_upload(content, **form))
    return client.post(IMPORT_URL, headers=headers, data=form,
                       files={"file": ("b.zip.age", content, "application/octet-stream")})


def _pilots(db):
    db.expire_all()
    return sorted(p.last_name for p in db.query(Pilot).all())


# Keys ----------------------------------------------------------------------------

def test_key_formats_are_checked():
    assert age_crypto.valid_recipient(RECIPIENT)
    assert not age_crypto.valid_recipient(RECIPIENT + "\n")
    assert not age_crypto.valid_recipient("age1" + "b" * 58)  # b is not in bech32
    assert not age_crypto.valid_recipient(OTHER_SECRET)
    assert age_crypto.valid_identity(OTHER_SECRET)
    assert not age_crypto.valid_identity(RECIPIENT)


@pytest.mark.parametrize("value", [
    TYPO,
    RECIPIENT[:10] + ("q" if RECIPIENT[10] != "q" else "p") + RECIPIENT[11:],
    "age1" + "q" * 58,
])
def test_a_public_key_with_a_wrong_checksum_is_refused(value):
    """The shape alone lets a one-character typo through; age would then refuse
    it at the first backup. BIP-173 bech32 catches any one changed character."""
    assert age_crypto.valid_recipient(value) is False


def test_the_checksum_follows_bip173():
    """The BIP-173 test vectors: valid strings pass, a changed character fails."""
    assert age_crypto.bech32_checksum_ok("A12UEL5L")
    assert age_crypto.bech32_checksum_ok("bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4")
    assert not age_crypto.bech32_checksum_ok("bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t5")
    assert not age_crypto.bech32_checksum_ok("A12UEL5LX")


def test_a_mistyped_public_key_is_refused_when_saved(client, admin_headers):
    resp = client.put("/api/settings", headers=admin_headers, json={"key": "backup_public_key", "value": TYPO})
    assert resp.status_code == 422
    assert "age public key" in resp.json()["detail"]


def test_a_post_quantum_public_key_is_refused_with_the_classic_key_command(client, admin_headers):
    """age-keygen 1.4 makes a post-quantum key by default; age in the image cannot use it."""
    resp = client.put("/api/settings", headers=admin_headers,
                      json={"key": "backup_public_key", "value": "age1pq1" + "q" * 1952})
    assert resp.status_code == 422
    assert "post-quantum" in resp.json()["detail"]
    assert "age-keygen -pq=false" in resp.json()["detail"]
    assert client.get("/api/backup/status", headers=admin_headers).json()["public_key"] == ""


def test_the_public_key_setting_is_validated(client, admin_headers, age_keys):
    bad = client.put("/api/settings", headers=admin_headers, json={"key": "backup_public_key", "value": "age1x"})
    assert bad.status_code == 422
    assert "age public key" in bad.json()["detail"]
    secret = client.put("/api/settings", headers=admin_headers,
                        json={"key": "backup_public_key", "value": age_keys[1]})
    assert secret.status_code == 422
    ok = client.put("/api/settings", headers=admin_headers,
                    json={"key": "backup_public_key", "value": f" {age_keys[0]}\n"})
    assert ok.status_code == 200, ok.text
    assert client.get("/api/backup/status", headers=admin_headers).json()["public_key"] == age_keys[0]


def test_a_stream_round_trips_and_only_the_right_key_opens_it(age_keys, tmp_path):
    data = b"backup bytes " * 100_000
    encrypted = b"".join(age_crypto.encrypt_stream(iter([data[:5], data[5:]]), age_keys[0]))
    assert age_crypto.is_age_file(encrypted)
    assert data[:200] not in encrypted
    assert decrypt(encrypted, age_keys[1]) == data
    with pytest.raises(age_crypto.AgeError):
        decrypt(encrypted, OTHER_SECRET)


def test_a_failing_source_does_not_end_as_a_complete_stream(age_keys):
    def source():
        yield b"first part"
        raise OSError("disk went away")

    with pytest.raises(age_crypto.AgeError):
        b"".join(age_crypto.encrypt_stream(source(), age_keys[0]))


# Scheduled backups -----------------------------------------------------------------

@pytest.fixture
def scheduled(db, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(backup_jobs, "SessionLocal", lambda: db)
    return tmp_path / "backups" / "app"


def _open_key_alerts(db):
    db.expire_all()
    return db.query(Alert).filter(Alert.type == backup_jobs.BACKUP_KEY_ALERT, Alert.is_dismissed.is_(False)).all()


def test_scheduled_backup_refuses_without_a_key_and_alerts_once(db, scheduled):
    backup_jobs.run_scheduled_backup()
    backup_jobs.run_scheduled_backup()

    assert not scheduled.exists() or list(scheduled.iterdir()) == []
    result = json.loads(db.query(Setting).filter(Setting.key == "last_backup_result").one().value)
    assert result["ok"] is False
    assert result["error"] == backup_jobs.NO_BACKUP_KEY
    (alert,) = _open_key_alerts(db)
    assert alert.severity == "critical"


def test_scheduled_backup_without_a_key_shows_on_the_health_page(client, db, admin_headers):
    body = client.get("/api/health/details", headers=admin_headers).json()
    assert any("backup public key" in w for w in body["warnings"])


def test_a_scheduled_backup_with_the_key_is_encrypted_and_clears_the_alert(db, scheduled, age_keys):
    backup_jobs.run_scheduled_backup()
    assert len(_open_key_alerts(db)) == 1
    db.add(Setting(key="backup_public_key", value=age_keys[0]))
    db.commit()

    backup_jobs.run_scheduled_backup()

    (written,) = list(scheduled.iterdir())
    assert written.name.endswith(".zip.age")
    content = written.read_bytes()
    assert age_crypto.is_age_file(content)
    with zipfile.ZipFile(io.BytesIO(decrypt(content, age_keys[1]))) as zf:
        assert "database.json" in zf.namelist()
    assert _open_key_alerts(db) == []


# Restore ---------------------------------------------------------------------------

def test_an_encrypted_backup_restores_with_its_key(client, db, admin_headers, backup_key, tmp_path,
                                                   monkeypatch, caplog):
    _env(tmp_path, monkeypatch)
    db.add(Pilot(first_name="In", last_name="Backup", status="active"))
    db.commit()
    content = _encrypted_backup(db, backup_key[0])
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()
    caplog.set_level(logging.INFO)

    resp = _restore(client, admin_headers, content, backup_secret_key=f"{backup_key[1]}\n")

    assert resp.status_code == 200, resp.text
    assert _pilots(db) == ["Backup"]
    assert backup_key[1] not in caplog.text
    db.expire_all()
    stored = " ".join(f"{s.key}={s.value}" for s in db.query(Setting).all())
    assert backup_key[1] not in stored
    assert all(backup_key[1] not in (e.details or "") for e in db.query(AuditLog).all())


def test_an_encrypted_backup_without_its_key_is_refused(client, db, admin_headers, backup_key, tmp_path,
                                                        monkeypatch):
    _env(tmp_path, monkeypatch)
    content = _encrypted_backup(db, backup_key[0])
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()

    resp = _restore(client, admin_headers, content)

    assert resp.status_code == 400
    assert "secret key" in resp.json()["detail"]
    assert _pilots(db) == ["Later"]


@pytest.mark.parametrize("key", [OTHER_SECRET, "not-a-key"])
def test_a_wrong_key_changes_nothing(client, db, admin_headers, backup_key, tmp_path, monkeypatch, key):
    _env(tmp_path, monkeypatch)
    content = _encrypted_backup(db, backup_key[0])
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()

    resp = _restore(client, admin_headers, content, backup_secret_key=key)

    assert resp.status_code == 400
    assert _pilots(db) == ["Later"]
    assert not (tmp_path / "restore-snapshots").exists()


def test_a_plain_zip_is_refused_and_changes_nothing(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    plain = build_backup_archive(db, include_telemetry=False)[0].read()
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()

    resp = client.post(IMPORT_URL, headers=admin_headers, data={"confirm_restore": CONFIRM_RESTORE_TEXT},
                       files={"file": ("b.zip", plain, "application/zip")})

    assert resp.status_code == 400
    assert "not encrypted" in resp.json()["detail"]
    assert _pilots(db) == ["Later"]
    assert not (tmp_path / "restore-snapshots").exists()


# Snapshot --------------------------------------------------------------------------

def test_a_restore_writes_a_snapshot_of_what_it_replaces(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    archive = build_backup_archive(db, include_telemetry=False)[0].read()
    db.add(Pilot(first_name="Before", last_name="Restore", status="active"))
    db.commit()
    (tmp_path / "uploads" / "note.txt").write_text("kept in the snapshot")

    resp = _restore(client, admin_headers, archive)

    assert resp.status_code == 200, resp.text
    (snapshot,) = list((tmp_path / "restore-snapshots").iterdir())
    assert snapshot.stat().st_mode & 0o077 == 0  # owner-only, like the data it copies
    with tarfile.open(snapshot) as tar:
        names = set(tar.getnames())
        assert {"drone_unit_manager.db", "telemetry.db", "uploads/note.txt"} <= names
        tar.extract("drone_unit_manager.db", tmp_path / "out", filter="data")
    copy = sqlite3.connect(tmp_path / "out" / "drone_unit_manager.db")
    try:
        assert copy.execute("SELECT last_name FROM pilots").fetchall() == [("Restore",)]
    finally:
        copy.close()
    db.expire_all()
    (summary,) = db.query(AuditLog).filter(AuditLog.action == "import").all()
    assert f"snapshot={snapshot.name}" in summary.details


def test_only_the_newest_three_snapshots_are_kept(db, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    names = [restore_snapshot.write_snapshot() for _ in range(5)]
    kept = sorted(p.name for p in (tmp_path / "restore-snapshots").iterdir())
    assert kept == sorted(names[-3:])


def test_the_snapshot_folder_is_under_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    assert REAL_SNAPSHOT_DIR() == str(tmp_path / "backups" / "restore-snapshots")


def test_a_restore_whose_snapshot_fails_replaces_nothing(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    archive = build_backup_archive(db, include_telemetry=False)[0].read()
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()

    def full_disk():
        raise OSError("no space left on device")

    monkeypatch.setattr(restore_snapshot, "write_snapshot", full_disk)
    resp = _restore(client, admin_headers, archive)

    assert resp.status_code == 500
    assert "snapshot" in resp.json()["detail"]
    assert _pilots(db) == ["Later"]


# Archive caps ----------------------------------------------------------------------

def _archive_with(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return out.getvalue()


def test_an_oversized_manifest_is_refused(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(backup_router, "MAX_MANIFEST_BYTES", 1000)
    archive = _archive_with({"manifest.json": b" " * 2000 + b"{}", "database.json": b"{}"})

    resp = _restore(client, admin_headers, archive)

    assert resp.status_code == 400
    assert "manifest.json is larger" in resp.json()["detail"]


def test_an_oversized_database_dump_is_refused(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(backup_router, "MAX_DATABASE_BYTES", 1000)
    archive = _archive_with({"manifest.json": b"{}", "database.json": b" " * 2000 + b"{}"})

    assert _restore(client, admin_headers, archive).status_code == 400


def test_too_many_entries_are_refused(client, db, admin_headers, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(backup_router, "MAX_BACKUP_ENTRIES", 3)
    archive = _archive_with({"manifest.json": b"{}", "database.json": b"{}",
                             **{f"uploads/f{i}.txt": b"x" for i in range(3)}})

    resp = _restore(client, admin_headers, archive)

    assert resp.status_code == 400
    assert "entries" in resp.json()["detail"]


# Without the age program ------------------------------------------------------------

@pytest.fixture
def no_age(monkeypatch):
    monkeypatch.setattr(age_crypto, "_age_path", lambda: None)


def test_export_without_age_is_a_fixed_error(client, db, admin_headers, backup_key, no_age, caplog):
    resp = client.get(EXPORT_URL, headers=admin_headers)
    assert resp.status_code == 500
    assert resp.json()["detail"] == "Backups cannot be encrypted on this server. Details are in the server log."
    assert age_crypto.AGE_MISSING in caplog.text


def test_scheduled_backup_without_age_fails_and_leaves_no_file(db, scheduled, backup_key, no_age):
    backup_jobs.run_scheduled_backup()
    assert not scheduled.exists() or list(scheduled.iterdir()) == []
    result = json.loads(db.query(Setting).filter(Setting.key == "last_backup_result").one().value)
    assert result == {"at": result["at"], "ok": False, "error": backup_jobs.BACKUP_FAILED}


def test_restore_without_age_changes_nothing(client, db, admin_headers, age_keys, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    content = _encrypted_backup(db, age_keys[0])
    db.add(Pilot(first_name="Added", last_name="Later", status="active"))
    db.commit()
    monkeypatch.setattr(age_crypto, "_age_path", lambda: None)

    resp = _restore(client, admin_headers, content, backup_secret_key=age_keys[1])

    assert resp.status_code == 500
    assert "cannot be opened on this server" in resp.json()["detail"]
    assert _pilots(db) == ["Later"]


def test_age_reads_the_public_key_from_a_pipe_not_its_command_line(monkeypatch, age_keys, tmp_path):
    """The public key reaches age as data (a recipients file on a pipe), so no
    value from Settings or the command line is ever an argument of age. Both
    ways of encrypting still produce a file the secret key opens."""
    public, secret = age_keys
    real_popen = age_crypto.subprocess.Popen
    commands = []

    def recording_popen(args, **kwargs):
        commands.append(list(args))
        return real_popen(args, **kwargs)

    monkeypatch.setattr(age_crypto.subprocess, "Popen", recording_popen)

    streamed = b"".join(age_crypto.encrypt_stream(iter([b"streamed"]), public))
    with open(tmp_path / "out.age", "wb") as out:
        with age_crypto.encrypting_to(public, out) as encrypted:
            encrypted.write(b"to a file")

    assert decrypt(streamed, secret) == b"streamed"
    assert decrypt((tmp_path / "out.age").read_bytes(), secret) == b"to a file"
    # Opening the files runs age too (subprocess.run goes through Popen); only the encrypting runs matter here.
    encrypting = [command for command in commands if "--encrypt" in command]
    assert len(encrypting) == 2
    for command in encrypting:
        assert public not in command
        assert "--recipient" not in command
        assert "--recipients-file" in command
