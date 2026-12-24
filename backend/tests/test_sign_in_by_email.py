"""Signing in by email address, and the username rule that keeps it unambiguous.

Text with an @ names an account by its email address (compared as the unique
index compares addresses) and never by username; other text is the username,
exactly. The sign-in limits count under the account's username however it was
named. A username cannot contain @, so no account is out of reach by name.
"""

import pytest
from pydantic import ValidationError

from app.models.sign_in import AuthThrottle
from app.models.user import User
from app.schemas.user import SetupRequest
from app.services.sign_in_policy import THROTTLE_LIMITS
from tests.conftest import PILOT_PASSWORD
from tests.session_auth import LOGIN_URL, ready_for_codes, sign_in

WRONG = "Wrong1Password"


@pytest.fixture
def pilot_mail(db, pilot_user):
    ready_for_codes("pilot", "Jamie.Pilot@example.test")
    db.expire_all()
    return pilot_user


def _login(client, typed, password):
    return client.post(LOGIN_URL, json={"username": typed, "password": password})


def test_the_email_address_signs_in_without_regard_to_capitals(client, pilot_mail):
    resp = sign_in(client, "JAMIE.PILOT@example.test", PILOT_PASSWORD)
    assert resp.status_code == 200
    assert resp.json()["user"]["username"] == "pilot"


def test_a_wrong_password_by_email_gets_the_usual_answer(client, pilot_mail):
    assert _login(client, "jamie.pilot@example.test", WRONG).status_code == 401
    assert _login(client, "nobody@example.test", WRONG).status_code == 401


def test_naming_the_account_by_email_gains_no_extra_tries(client, db, pilot_mail):
    """The per-address limit counts under the username, so tries split between
    the username and the address share one count."""
    for i in range(THROTTLE_LIMITS["password_ip"]):
        typed = "pilot" if i % 2 else "jamie.pilot@example.test"
        assert _login(client, typed, WRONG).status_code == 401
    assert _login(client, "jamie.pilot@example.test", PILOT_PASSWORD).status_code == 429
    assert _login(client, "pilot", PILOT_PASSWORD).status_code == 429
    keys = {t.key for t in db.query(AuthThrottle).filter(AuthThrottle.kind == "password")}
    assert keys == {"pilot"}


def test_text_with_an_at_never_matches_a_username(client, db, pilot_mail):
    """An account made before the rule, with an @ in its username, is not
    reached by that text: it names an email address only."""
    db.get(User, pilot_mail.id).username = "pilot@unit"
    db.commit()
    assert _login(client, "pilot@unit", PILOT_PASSWORD).status_code == 401


def test_a_username_with_an_at_is_refused_when_adding_a_user(client, db, admin_user, admin_headers):
    resp = client.post("/api/auth/users", headers=admin_headers, json={
        "username": "new@comer", "password": "NewcomerPassw0rd!", "display_name": "Newcomer",
        "role": "viewer", "email": "newcomer@example.test"})
    assert resp.status_code == 422
    assert "cannot contain @" in str(resp.json()["detail"])
    assert db.query(User).filter(User.username == "new@comer").count() == 0


def test_a_username_with_an_at_is_refused_at_setup():
    with pytest.raises(ValidationError, match="cannot contain @"):
        SetupRequest(username="admin@unit", password="AdminPassw0rd!", email="admin@example.test")
    assert SetupRequest(username="admin", password="AdminPassw0rd!").username == "admin"
