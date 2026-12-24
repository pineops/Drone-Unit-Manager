"""One account per email address, compared without case (migration 0025).

The database refuses a second account on an address; the Users page gets a
409 naming the clash before it gets that far. The upgrade stops, changing
nothing, when accounts already share an address.
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError

import app.config
from app.models.user import User

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
TAKEN = "Another account already uses this email address."


def _config(url):
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_the_database_refuses_a_second_account_on_an_address(db, admin_user, pilot_user):
    db.get(User, admin_user.id).email = "same@example.test"
    db.commit()
    db.get(User, pilot_user.id).email = "Same@Example.test"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_blank_addresses_never_clash(db, admin_user, pilot_user):
    for user in (admin_user, pilot_user):
        db.get(User, user.id).email = ""
    db.commit()
    for user in (admin_user, pilot_user):
        db.get(User, user.id).email = None
    db.commit()


def test_creating_a_user_on_a_taken_address_is_refused(client, db, admin_user, admin_headers):
    db.get(User, admin_user.id).email = "taken@example.test"
    db.commit()

    resp = client.post("/api/auth/users", headers=admin_headers, json={
        "username": "newcomer", "password": "NewcomerPassw0rd!", "display_name": "Newcomer",
        "role": "viewer", "email": "TAKEN@example.test"})

    assert resp.status_code == 409
    assert resp.json()["detail"] == TAKEN
    assert db.query(User).filter(User.username == "newcomer").count() == 0


@pytest.mark.parametrize("confirmed", [False, True])
def test_giving_a_user_a_taken_address_is_refused(client, db, admin_user, pilot_user, admin_headers, confirmed):
    from datetime import datetime, timezone
    db.get(User, admin_user.id).email = "taken@example.test"
    pilot = db.get(User, pilot_user.id)
    pilot.email = "pilot@example.test"
    pilot.email_confirmed_at = datetime.now(timezone.utc) if confirmed else None
    db.commit()

    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers,
                        json={"email": "Taken@example.test"})

    assert resp.status_code == 409
    assert resp.json()["detail"] == TAKEN
    db.expire_all()
    assert db.get(User, pilot_user.id).email == "pilot@example.test"


def test_the_upgrade_stops_when_accounts_share_an_address(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'shared.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0024_repair_id_counters")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for name, email in (("one", "a@example.test"), ("two", "A@example.test"), ("three", "")):
                conn.exec_driver_sql(
                    "INSERT INTO users (username, password_hash, display_name, role, is_active, theme, "
                    "token_version, email) VALUES (?, 'x', ?, 'viewer', 1, 'sandstone', 0, ?)", (name, name, email))
        with pytest.raises(RuntimeError, match=r"users 1, 2\."):
            command.upgrade(cfg, "0025_unique_user_email")
        with engine.begin() as conn:
            assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == \
                "0024_repair_id_counters"
    finally:
        engine.dispose()
