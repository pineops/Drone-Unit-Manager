"""The backup scripts/backup.sh takes, through ``python -m app.cli backup``.

It writes an online copy of both databases and the upload folder as one tar,
the layout of a restore snapshot, encrypted with age to the backup public key
set in Settings (or one given with --recipient). It refuses to write anything
without a key: there are no unencrypted backups.
"""

import io
import sqlite3
import tarfile

from app import cli
from app.config import settings as app_settings
from app.models.pilot import Pilot
from app.models.setting import Setting
from app.services import restore_snapshot
from tests.age_helpers import decrypt


def _env(tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "note.txt").write_text("kept")
    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)


def test_backup_is_an_encrypted_tar_of_both_databases_and_uploads(db, tmp_path, monkeypatch, age_keys):
    _env(tmp_path, monkeypatch)
    public, secret = age_keys
    db.add(Pilot(first_name="Avery", last_name="Script", status="active"))
    db.commit()

    out_path = tmp_path / "backup.tar.age"
    with open(out_path, "wb") as out:
        cli.write_backup(out, public)

    content = out_path.read_bytes()
    assert content.startswith(b"age-encryption.org/v1\n")
    plain = decrypt(content, secret)
    with tarfile.open(fileobj=io.BytesIO(plain)) as tar:
        names = set(tar.getnames())
        assert {"drone_unit_manager.db", "telemetry.db", "uploads/note.txt"} <= names
        tar.extract("drone_unit_manager.db", tmp_path / "out", filter="data")
    copy = sqlite3.connect(tmp_path / "out" / "drone_unit_manager.db")
    try:
        assert copy.execute("SELECT last_name FROM pilots").fetchall() == [("Script",)]
    finally:
        copy.close()
    # The working copies of the databases are gone.
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".backup-")] == []


def test_backup_uses_the_settings_public_key(db, tmp_path, monkeypatch, age_keys):
    _env(tmp_path, monkeypatch)
    public, _ = age_keys
    db.add(Setting(key="backup_public_key", value=public))
    db.commit()
    used = []
    monkeypatch.setattr(cli, "write_backup", lambda out, recipient: used.append(recipient))

    assert cli.main(["backup"]) == 0
    assert used == [public]


def test_backup_without_a_key_writes_nothing(db, tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    called = []
    monkeypatch.setattr(cli, "write_backup", lambda out, recipient: called.append(recipient))

    assert cli.main(["backup"]) == 1
    assert called == []
    assert "backup public key" in capsys.readouterr().err


def test_backup_refuses_a_recipient_that_is_not_an_age_key(db, tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    called = []
    monkeypatch.setattr(cli, "write_backup", lambda out, recipient: called.append(recipient))

    assert cli.main(["backup", "--recipient", "not-a-key"]) == 1
    assert called == []


def test_snapshot_still_holds_both_databases_and_uploads(db, tmp_path, monkeypatch):
    """write_snapshot shares the tar writer with the script backup."""
    _env(tmp_path, monkeypatch)
    name = restore_snapshot.write_snapshot()
    with tarfile.open(tmp_path / "restore-snapshots" / name) as tar:
        assert {"drone_unit_manager.db", "telemetry.db", "uploads/note.txt"} <= set(tar.getnames())
