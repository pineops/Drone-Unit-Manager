"""Secret settings are encrypted under SECRETS_KEY, and SMTP never logs in
over a connection that is not encrypted.

Covers the key itself (required, base64 of 32 bytes, never in the data
folder), the v2 format and its purpose binding, the settings API storing
ciphertext, the readers getting plain text, the upgrade migration and its
downgrade, the key change command, the SMTP TLS rule, and clearing the SMTP
password when its server or user changes.
"""

import base64
import os

import pytest
from alembic import command
from sqlalchemy import create_engine, text

import app.config
from app import cli
from app.config import Settings, settings
from app.main import _health_warnings, check_secrets_key
from app.models.setting import Setting
from app.services import email_digest, secrets
from app.services.sync_manager import _build_creds
from tests.test_schema import _alembic_config

BULK = "/api/settings/bulk"


def _key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def _stored(db, key):
    db.expire_all()
    row = db.query(Setting).filter(Setting.key == key).first()
    return row.value if row else None


# The key -----------------------------------------------------------------------

def test_startup_refuses_without_a_key(monkeypatch):
    monkeypatch.setattr(settings, "SECRETS_KEY", "")
    monkeypatch.setattr(settings, "SECRETS_KEY_FILE", "")
    with pytest.raises(RuntimeError, match="SECRETS_KEY is not set"):
        check_secrets_key()


@pytest.mark.parametrize("value", ["not base64!", base64.b64encode(b"short").decode()])
def test_startup_refuses_a_malformed_key(monkeypatch, value):
    monkeypatch.setattr(settings, "SECRETS_KEY", value)
    with pytest.raises(RuntimeError, match="SECRETS_KEY"):
        check_secrets_key()


def test_key_file_outside_the_data_folder_is_read(tmp_path):
    key = _key()
    key_file = tmp_path / "keys" / "secrets_key"
    key_file.parent.mkdir()
    key_file.write_text(key + "\n")
    s = Settings(SECRETS_KEY="", SECRETS_KEY_FILE=str(key_file), DATA_DIR=tmp_path / "data")
    assert s.load_secrets_key() == base64.b64decode(key)


def test_key_file_inside_the_data_folder_is_refused(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "secrets_key").write_text(_key())
    s = Settings(SECRETS_KEY="", SECRETS_KEY_FILE=str(data / "secrets_key"), DATA_DIR=data)
    with pytest.raises(ValueError, match="inside the data folder"):
        s.load_secrets_key()


# The format --------------------------------------------------------------------

def test_a_value_opens_only_for_its_own_setting():
    enc = secrets.encrypt("hunter2", "smtp_password")
    assert enc.startswith("v2.") and "hunter2" not in enc
    assert secrets.decrypt(enc, "smtp_password") == "hunter2"
    with pytest.raises(secrets.SecretUnreadable):
        secrets.decrypt(enc, "skydio_api_token")


def test_another_key_or_a_changed_byte_does_not_open():
    enc = secrets.encrypt("hunter2", "smtp_password")
    with pytest.raises(secrets.SecretUnreadable):
        secrets.decrypt_with(os.urandom(32), enc, "smtp_password")
    raw = bytearray(base64.b64decode(enc[3:]))
    raw[-1] ^= 1
    with pytest.raises(secrets.SecretUnreadable):
        secrets.decrypt("v2." + base64.b64encode(bytes(raw)).decode(), "smtp_password")


# The settings API and the readers ------------------------------------------------

def test_saved_secrets_are_stored_encrypted_and_read_back_plain(client, db, admin_headers):
    resp = client.put(BULK, headers=admin_headers, json=[
        {"key": "smtp_password", "value": "mail-pass"},
        {"key": "skydio_api_token", "value": "api-token"},
        {"key": "skydio_token_id", "value": "token-id"},
    ])
    assert resp.status_code == 200
    for key, plain in (("smtp_password", "mail-pass"), ("skydio_api_token", "api-token"),
                       ("skydio_token_id", "token-id")):
        assert secrets.is_encrypted(_stored(db, key))
        assert plain not in _stored(db, key)
        assert secrets.read_secret(db, key) == plain
    creds = _build_creds(db, "skydio")
    assert (creds.api_token, creds.token_id) == ("api-token", "token-id")
    listed = {s["key"]: s["value"] for s in client.get("/api/settings", headers=admin_headers).json()}
    assert listed["smtp_password"] == "********"


def test_single_setting_save_is_encrypted(client, db, admin_headers):
    resp = client.put("/api/settings", headers=admin_headers, json={"key": "smtp_password", "value": "pw"})
    assert resp.status_code == 200
    assert secrets.decrypt(_stored(db, "smtp_password"), "smtp_password") == "pw"


def test_saving_the_same_secret_again_is_not_a_change(client, db, admin_headers):
    client.put(BULK, headers=admin_headers, json=[{"key": "skydio_api_token", "value": "same"}])
    first = _stored(db, "skydio_api_token")
    client.put(BULK, headers=admin_headers, json=[{"key": "skydio_api_token", "value": "same"},
                                                   {"key": "org_name", "value": "Unit"}])
    from app.models.audit_log import AuditLog
    named = [a for a in db.query(AuditLog).all() if "skydio_api_token" in (a.details or "")]
    assert len(named) == 1
    assert _stored(db, "skydio_api_token") == first


def test_unreadable_secret_reads_as_unset_and_is_named_in_the_health_warnings(db):
    db.add(Setting(key="smtp_password", value=secrets.encrypt_with(os.urandom(32), "pw", "smtp_password")))
    db.commit()
    assert secrets.read_secret(db, "smtp_password") == ""
    assert any("smtp_password" in w for w in _health_warnings(db))


def test_plain_text_from_before_the_upgrade_still_reads(db):
    db.add(Setting(key="skydio_api_token", value="legacy"))
    db.commit()
    assert secrets.read_secret(db, "skydio_api_token") == "legacy"


# The migration -----------------------------------------------------------------

def test_migration_encrypts_plain_secrets_and_the_downgrade_decrypts(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'secrets.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0020_sign_in")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO settings (key, value) VALUES "
                              "('smtp_password', 'mail-pass'), ('skydio_api_token', ''), ('org_name', 'Unit')"))
        command.upgrade(cfg, "0021_encrypt_secret_settings")
        with engine.connect() as conn:
            values = dict(conn.execute(text("SELECT key, value FROM settings")).all())
        assert secrets.decrypt(values["smtp_password"], "smtp_password") == "mail-pass"
        assert values["skydio_api_token"] == ""
        assert values["org_name"] == "Unit"

        command.downgrade(cfg, "0020_sign_in")
        with engine.connect() as conn:
            values = dict(conn.execute(text("SELECT key, value FROM settings")).all())
        assert values["smtp_password"] == "mail-pass"
    finally:
        engine.dispose()


def test_migration_encrypts_a_legacy_password_that_starts_with_the_mark(tmp_path, monkeypatch):
    """A 3.x SMTP password may itself start with "v2.": it is plain text all the
    same, and must come out of the upgrade readable."""
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0020_sign_in")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO settings (key, value) VALUES ('smtp_password', 'v2.mail-pass')"))
        command.upgrade(cfg, "0021_encrypt_secret_settings")
        with engine.connect() as conn:
            stored = conn.execute(text("SELECT value FROM settings WHERE key = 'smtp_password'")).scalar_one()
        assert secrets.decrypt(stored, "smtp_password") == "v2.mail-pass"
        command.downgrade(cfg, "0020_sign_in")
        with engine.connect() as conn:
            stored = conn.execute(text("SELECT value FROM settings WHERE key = 'smtp_password'")).scalar_one()
        assert stored == "v2.mail-pass"
    finally:
        engine.dispose()


def test_the_rollback_route_for_a_setting_the_key_does_not_open(tmp_path, monkeypatch):
    """ROLLBACK.md, 3.7.2 from 4.0.0: once 0022 is downgraded the 4.0.0 app can
    save nothing (each save writes an audit entry, whose sealed column is
    gone), so a setting the key does not open is entered again only after
    `alembic upgrade head`; the downgrades then go through."""
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session
    from app.models.audit_log import AuditLog
    url = f"sqlite:///{tmp_path / 'rollback.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO settings (key, value) VALUES ('smtp_password', :v)"),
                         {"v": secrets.encrypt_with(os.urandom(32), "old-pass", "smtp_password")})
        with Session(engine) as db:
            assert secrets.unreadable_secrets(db) == ["smtp_password"]

        command.downgrade(cfg, "0021_encrypt_secret_settings")
        with Session(engine) as db:
            db.add(AuditLog(user_name="Tester", action="update", entity_type="setting"))
            with pytest.raises(OperationalError):
                db.commit()
        with pytest.raises(RuntimeError, match="smtp_password"):
            command.downgrade(cfg, "0020_sign_in")

        command.upgrade(cfg, "head")
        with Session(engine) as db:
            db.get(Setting, "smtp_password").value = secrets.encrypt("new-pass", "smtp_password")
            db.add(AuditLog(user_name="Tester", action="update", entity_type="setting"))
            db.commit()
            assert secrets.unreadable_secrets(db) == []
        command.downgrade(cfg, "0020_sign_in")
        with engine.connect() as conn:
            stored = conn.execute(text("SELECT value FROM settings WHERE key = 'smtp_password'")).scalar_one()
        assert stored == "new-pass"
    finally:
        engine.dispose()


# Restore -----------------------------------------------------------------------

@pytest.mark.parametrize("version, plain", [
    ("3.7.2", True), ("2.2.0", True), (None, True), ("x", True), ("4.0.0", False), ("4.1.3", False),
])
def test_backups_before_four_hold_plain_secrets(version, plain):
    from app.routers.backup import _plain_secrets
    assert _plain_secrets(version) is plain


def test_restoring_an_older_backup_encrypts_a_password_that_starts_with_the_mark(db):
    from app.routers.backup import _restore_main_tables
    _restore_main_tables(db, {"settings": [{"key": "smtp_password", "value": "v2.mail-pass"}]},
                         plain_secrets=True)
    db.commit()
    assert secrets.is_encrypted(_stored(db, "smtp_password"))
    assert secrets.read_secret(db, "smtp_password") == "v2.mail-pass"


def test_restoring_a_four_backup_keeps_its_ciphertext(db):
    from app.routers.backup import _restore_main_tables
    enc = secrets.encrypt("mail-pass", "smtp_password")
    _restore_main_tables(db, {"settings": [{"key": "smtp_password", "value": enc}]})
    db.commit()
    assert _stored(db, "smtp_password") == enc


# The key change ----------------------------------------------------------------

def test_rotate_moves_every_secret_to_the_new_key(db, monkeypatch):
    old, new = settings.load_secrets_key(), os.urandom(32)
    db.add_all([Setting(key="smtp_password", value=secrets.encrypt("pw", "smtp_password")),
                Setting(key="skydio_api_token", value="plain-from-before")])
    db.commit()
    monkeypatch.setenv("SECRETS_KEY_OLD", base64.b64encode(old).decode())
    monkeypatch.setattr(settings, "SECRETS_KEY", base64.b64encode(new).decode())

    assert cli.main(["rotate-secrets-key"]) == 0
    assert secrets.decrypt_with(new, _stored(db, "smtp_password"), "smtp_password") == "pw"
    assert secrets.decrypt_with(new, _stored(db, "skydio_api_token"), "skydio_api_token") == "plain-from-before"
    # Running it again changes nothing.
    before = _stored(db, "smtp_password")
    assert cli.main(["rotate-secrets-key"]) == 0
    assert _stored(db, "smtp_password") == before


def test_rotate_saves_nothing_when_a_value_opens_with_neither_key(db, monkeypatch, capsys):
    old, new = settings.load_secrets_key(), os.urandom(32)
    db.add_all([Setting(key="smtp_password", value=secrets.encrypt("pw", "smtp_password")),
                Setting(key="skydio_token_id", value=secrets.encrypt_with(os.urandom(32), "x", "skydio_token_id"))])
    db.commit()
    before = _stored(db, "smtp_password")
    monkeypatch.setenv("SECRETS_KEY_OLD", base64.b64encode(old).decode())
    monkeypatch.setattr(settings, "SECRETS_KEY", base64.b64encode(new).decode())

    assert cli.main(["rotate-secrets-key"]) == 1
    assert "skydio_token_id" in capsys.readouterr().err
    assert _stored(db, "smtp_password") == before


# SMTP --------------------------------------------------------------------------

class _FakeSMTP:
    logins: list = []
    starttls_called = False

    def __init__(self, host, port, timeout=None, context=None):
        pass

    def starttls(self, context=None):
        _FakeSMTP.starttls_called = True

    def login(self, user, password):
        _FakeSMTP.logins.append((user, password))

    def sendmail(self, *_):
        pass

    def quit(self):
        pass


def _smtp(db, tls: str, port: str = "587"):
    for key, value in (("smtp_host", "mail.example.test"), ("smtp_port", port), ("smtp_username", "unit"),
                       ("smtp_from_address", "unit@example.test"), ("smtp_tls", tls)):
        db.add(Setting(key=key, value=value))
    db.add(Setting(key="smtp_password", value=secrets.encrypt("mail-pass", "smtp_password")))
    db.commit()


@pytest.fixture
def fake_smtp(monkeypatch):
    _FakeSMTP.logins = []
    _FakeSMTP.starttls_called = False
    monkeypatch.setattr(email_digest.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(email_digest.smtplib, "SMTP_SSL", _FakeSMTP)
    return _FakeSMTP


def test_smtp_logs_in_with_the_decrypted_password_over_starttls(db, fake_smtp):
    _smtp(db, "true")
    assert email_digest.send_email("a@example.test", "s", "<p>x</p>", db)
    assert fake_smtp.starttls_called
    assert fake_smtp.logins == [("unit", "mail-pass")]


def test_smtp_refuses_to_log_in_without_tls(db, fake_smtp):
    _smtp(db, "false")
    assert not email_digest.send_email("a@example.test", "s", "<p>x</p>", db)
    assert fake_smtp.logins == []


def test_smtp_logs_in_on_port_465_with_tls_off(db, fake_smtp):
    _smtp(db, "false", port="465")
    assert email_digest.send_email("a@example.test", "s", "<p>x</p>", db)
    assert fake_smtp.logins == [("unit", "mail-pass")]


@pytest.mark.parametrize("tls,port,warned", [("false", "587", True), ("true", "587", False),
                                             ("false", "465", False)])
def test_health_warns_when_the_mail_login_would_be_refused(db, tls, port, warned):
    _smtp(db, tls, port=port)
    assert any("Email cannot sign in" in w for w in _health_warnings(db)) is warned


def test_no_mail_warning_without_a_login(db):
    db.add_all([Setting(key="smtp_host", value="mail.example.test"), Setting(key="smtp_tls", value="false")])
    db.commit()
    assert not any("Email cannot sign in" in w for w in _health_warnings(db))


def test_smtp_does_not_fall_back_when_the_server_refuses_starttls(db, monkeypatch):
    class NoStartTLS(_FakeSMTP):
        def starttls(self, context=None):
            raise email_digest.smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server.")

    NoStartTLS.logins = []
    monkeypatch.setattr(email_digest.smtplib, "SMTP", NoStartTLS)
    _smtp(db, "true")
    assert not email_digest.send_email("a@example.test", "s", "<p>x</p>", db)
    assert NoStartTLS.logins == []


@pytest.mark.parametrize("key", ["smtp_host", "smtp_username"])
def test_changing_the_smtp_server_or_user_clears_the_password(client, db, admin_headers, key):
    _smtp(db, "true")
    resp = client.put(BULK, headers=admin_headers, json=[
        {"key": key, "value": "changed.example.test"}, {"key": "smtp_password", "value": "********"}])
    assert resp.status_code == 200
    assert _stored(db, "smtp_password") == ""


def test_single_save_of_a_new_smtp_host_clears_the_password(client, db, admin_headers):
    _smtp(db, "true")
    resp = client.put("/api/settings", headers=admin_headers, json={"key": "smtp_host", "value": "new.example.test"})
    assert resp.status_code == 200
    assert _stored(db, "smtp_password") == ""


def test_a_new_password_saved_with_the_new_host_is_kept(client, db, admin_headers):
    _smtp(db, "true")
    resp = client.put(BULK, headers=admin_headers, json=[
        {"key": "smtp_host", "value": "new.example.test"}, {"key": "smtp_password", "value": "new-pass"}])
    assert resp.status_code == 200
    assert secrets.read_secret(db, "smtp_password") == "new-pass"


def test_the_same_password_typed_with_a_new_host_is_kept(client, db, admin_headers):
    """Typed again with the new server, the unchanged password is not a change
    but it is still the one the admin chose for that server."""
    _smtp(db, "true")
    resp = client.put(BULK, headers=admin_headers, json=[
        {"key": "smtp_host", "value": "new.example.test"}, {"key": "smtp_password", "value": "mail-pass"}])
    assert resp.status_code == 200
    assert secrets.read_secret(db, "smtp_password") == "mail-pass"


def test_saving_the_same_smtp_host_keeps_the_password(client, db, admin_headers):
    _smtp(db, "true")
    resp = client.put(BULK, headers=admin_headers, json=[
        {"key": "smtp_host", "value": "mail.example.test"}, {"key": "smtp_password", "value": "********"}])
    assert resp.status_code == 200
    assert secrets.read_secret(db, "smtp_password") == "mail-pass"
