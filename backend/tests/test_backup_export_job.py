"""Manual backup export as a background job.

A full export with telemetry held one request for minutes, so a page refresh
or a proxy timeout lost it. The Settings page now starts a job, polls its
progress, and downloads the finished file, and finds the job again after a
refresh.
"""

import io
import json
import threading
import time
import zipfile

import pytest
from app.config import settings as app_settings
from app.models.audit_log import AuditLog
from app.models.pilot import Pilot
from app.routers import backup as backup_router
from app.services import backup_export, jobs
from app.services.sync_lock import restore_active
from tests.age_helpers import decrypt

START_URL = "/api/backup/export-jobs"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(backup_export, "_latest", {"job_id": None, "path": None})
    yield
    # A job left running by a failed test must not hold the next test's lock.
    backup_export.wait_for_idle(timeout=30)


def _wait(client, headers, job_id, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"{START_URL}/{job_id}", headers=headers).json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("export job did not finish")


def test_an_export_job_writes_an_encrypted_backup_to_download(client, db, admin_headers, backup_key, tmp_path):
    db.add(Pilot(first_name="Avery", last_name="Example", status="active"))
    db.commit()
    (tmp_path / "uploads" / "note.txt").write_text("hello")

    resp = client.post(START_URL, headers=admin_headers, json={"include_telemetry": False})
    assert resp.status_code == 200, resp.text
    job = _wait(client, admin_headers, resp.json()["job_id"])

    assert job["status"] == "done", job
    assert job["kind"] == "backup_export"
    assert job["result"]["filename"].endswith(".zip.age")
    assert job["result"]["bytes"] > 0
    assert "path" not in job["result"]
    download = client.get(f"{START_URL}/{job['id']}/download", headers=admin_headers)
    assert download.status_code == 200
    assert job["result"]["filename"] in download.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(decrypt(download.content, backup_key[1])))
    database = json.loads(archive.read("database.json"))
    assert any(p["last_name"] == "Example" for p in database["pilots"])
    assert archive.read("uploads/note.txt") == b"hello"


def test_the_job_reports_its_progress(client, admin_headers, backup_key, tmp_path):
    for n in range(3):
        (tmp_path / "uploads" / f"f{n}.txt").write_text("x")

    job = _wait(client, admin_headers, client.post(START_URL, headers=admin_headers, json={}).json()["job_id"])

    assert job["progress"] == {"step": "files", "done": 3, "total": 3}


def test_progress_steps_through_database_telemetry_and_files(db, tmp_path):
    seen = []
    backup_router.write_backup_archive(db, io.BytesIO(), include_telemetry=True, progress=seen.append)

    assert [p["step"] for p in seen][0] == "database"
    assert "telemetry" in [p["step"] for p in seen]
    assert seen[-1]["step"] == "files"


def test_the_page_finds_the_job_again_after_a_refresh(client, admin_headers, backup_key):
    assert client.get(f"{START_URL}/current", headers=admin_headers).json() == {"job": None}
    job_id = client.post(START_URL, headers=admin_headers, json={}).json()["job_id"]
    _wait(client, admin_headers, job_id)

    current = client.get(f"{START_URL}/current", headers=admin_headers).json()["job"]
    assert current["id"] == job_id
    assert current["status"] == "done"


def test_one_export_at_a_time(client, admin_headers, backup_key, monkeypatch):
    release = threading.Event()
    real = backup_router.write_backup_archive

    def slow(*args, **kwargs):
        release.wait(30)
        return real(*args, **kwargs)
    monkeypatch.setattr(backup_export, "write_backup_archive", slow)

    first = client.post(START_URL, headers=admin_headers, json={})
    assert first.status_code == 200
    second = client.post(START_URL, headers=admin_headers, json={})
    release.set()

    assert second.status_code == 409
    assert "already running" in second.json()["detail"]
    assert _wait(client, admin_headers, first.json()["job_id"])["status"] == "done"


def test_a_new_export_removes_the_last_file(client, admin_headers, backup_key):
    first = _wait(client, admin_headers, client.post(START_URL, headers=admin_headers, json={}).json()["job_id"])
    second = _wait(client, admin_headers, client.post(START_URL, headers=admin_headers, json={}).json()["job_id"])

    assert client.get(f"{START_URL}/{first['id']}/download", headers=admin_headers).status_code == 410
    assert client.get(f"{START_URL}/{second['id']}/download", headers=admin_headers).status_code == 200
    assert len(list(backup_export.export_dir().iterdir())) == 1


def test_startup_clears_files_left_by_an_earlier_run(tmp_path):
    folder = backup_export.export_dir()
    folder.mkdir(parents=True)
    (folder / "old.zip.age").write_bytes(b"x")
    (folder / "cut-short.zip.age.part").write_bytes(b"x")

    backup_export.clear_leftovers()

    assert list(folder.iterdir()) == []


def test_a_failed_export_leaves_no_file_and_says_so(client, admin_headers, backup_key, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(backup_export, "write_backup_archive", broken)

    job = _wait(client, admin_headers, client.post(START_URL, headers=admin_headers, json={}).json()["job_id"])

    assert job["status"] == "failed"
    assert "disk on fire" not in json.dumps(job)
    assert list(backup_export.export_dir().iterdir()) == []
    assert client.get(f"{START_URL}/{job['id']}/download", headers=admin_headers).status_code == 409


def test_download_before_it_is_done_is_refused(client, admin_headers, backup_key, monkeypatch):
    release = threading.Event()
    real = backup_router.write_backup_archive

    def slow(*args, **kwargs):
        release.wait(30)
        return real(*args, **kwargs)
    monkeypatch.setattr(backup_export, "write_backup_archive", slow)

    job_id = client.post(START_URL, headers=admin_headers, json={}).json()["job_id"]
    resp = client.get(f"{START_URL}/{job_id}/download", headers=admin_headers)
    release.set()

    assert resp.status_code == 409
    _wait(client, admin_headers, job_id)


def test_no_key_set_refuses_to_start(client, admin_headers):
    resp = client.post(START_URL, headers=admin_headers, json={})
    assert resp.status_code == 409
    assert "backup public key" in resp.json()["detail"]


def test_refused_while_a_restore_runs(client, admin_headers, backup_key):
    restore_active.set()
    try:
        resp = client.post(START_URL, headers=admin_headers, json={})
    finally:
        restore_active.clear()
    assert resp.status_code == 409


def test_unknown_job_is_404(client, admin_headers):
    assert client.get(f"{START_URL}/nope", headers=admin_headers).status_code == 404
    assert client.get(f"{START_URL}/nope/download", headers=admin_headers).status_code == 404


def test_another_kind_of_job_is_not_an_export(client, admin_headers):
    other = jobs.start("sync", lambda: {"ok": True})
    assert client.get(f"{START_URL}/{other}", headers=admin_headers).status_code == 404
    assert client.get(f"{START_URL}/{other}/download", headers=admin_headers).status_code == 404


def test_admins_only(client, pilot_headers, supervisor_headers):
    for headers in (pilot_headers, supervisor_headers):
        assert client.post(START_URL, headers=headers, json={}).status_code == 403
        assert client.get(f"{START_URL}/current", headers=headers).status_code == 403


def test_starting_an_export_is_audited(client, db, admin_headers, backup_key):
    job_id = client.post(START_URL, headers=admin_headers, json={"include_telemetry": True}).json()["job_id"]
    _wait(client, admin_headers, job_id)

    entry = db.query(AuditLog).filter(AuditLog.entity_type == "backup", AuditLog.action == "export").one()
    assert "include_telemetry=True" in entry.details


def test_a_failed_start_frees_the_next_export(client, admin_headers, backup_key, monkeypatch):
    # An earlier export, so the module still remembers a job id.
    _wait(client, admin_headers, client.post(START_URL, headers=admin_headers, json={}).json()["job_id"])

    def read_only():
        raise OSError("read-only file system")
    monkeypatch.setattr(backup_export, "clear_leftovers", read_only)
    with pytest.raises(OSError):
        backup_export.start(backup_key[0], False)

    assert not backup_export.is_running()


def test_a_restore_waits_for_a_running_export(client, db, admin_headers, backup_key, monkeypatch):
    from app.routers.backup import CONFIRM_RESTORE_TEXT, build_backup_archive
    from tests.age_helpers import restore_upload
    archive = build_backup_archive(db, include_telemetry=False)[0].read()
    release = threading.Event()
    real = backup_router.write_backup_archive

    def slow(*args, **kwargs):
        release.wait(30)
        return real(*args, **kwargs)
    monkeypatch.setattr(backup_export, "write_backup_archive", slow)
    job_id = client.post(START_URL, headers=admin_headers, json={}).json()["job_id"]

    resp = client.post("/api/backup/import", headers=admin_headers,
                       **restore_upload(archive, confirm_restore=CONFIRM_RESTORE_TEXT))
    release.set()

    assert resp.status_code == 409
    assert "export is running" in resp.json()["detail"]
    assert not restore_active.is_set()
    _wait(client, admin_headers, job_id)
