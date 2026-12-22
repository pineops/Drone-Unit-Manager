# Ported from pineops/signal90 tests/integration/auth/auth.test.ts, tests/integration/users/email-change.test.ts
# and tests/e2e/flows/sign-in-codes.spec.ts at a4c206d.
"""Sign-in through the API: the emailed code, trusted devices, the dormant
lock, password reset, address changes and the break-glass link."""

import logging
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

import app.config
from app.config import settings
from app.models.audit_log import AuditLog
from app.models.notification_preference import NotificationPreference
from app.models.setting import Setting
from app.models.sign_in import EmailChange, EmailCode, PasswordReset, SignInLink, TrustedDevice
from app.models.user import User
from app.models.user_session import UserSession
from app.services import email_codes
from tests.conftest import ADMIN_PASSWORD, PILOT_PASSWORD
from tests.session_auth import (
    CODE_URL, LOGIN_URL, Mailbox, cookie_headers, ready_for_codes, response_cookie,
    session_cookie, session_headers, sign_in,
)
from tests.test_schema import _alembic_config

ME = "/api/auth/me"
RESEND = "/api/auth/login/resend"
FORGOT = "/api/auth/forgot-password"
RESET = "/api/auth/reset-password"
CONFIRM = "/api/auth/email-change/confirm"
LINK = "/api/auth/sign-in-link"
INFO = "/api/auth/sign-in-info"
END_OTHERS = "/api/auth/sessions/end-others"
NEW_PASSWORD = "FreshPassw0rd!!"


def _now():
    return datetime.now(timezone.utc)


@pytest.fixture
def mail(monkeypatch):
    return Mailbox().install(monkeypatch)


@pytest.fixture
def ready(db, admin_user, pilot_user):
    ready_for_codes("admin")
    ready_for_codes("pilot")
    db.expire_all()


def _password(client, username, password, headers=None):
    return client.post(LOGIN_URL, headers=headers, json={"username": username, "password": password})


def _confirmed(db, user):
    user.email_confirmed_at = _now()
    db.commit()


def _actions(db, action):
    return db.query(AuditLog).filter(AuditLog.action == action).all()


# 1. The emailed code ------------------------------------------------------------

def test_admin_gets_a_code_and_no_session_until_it_is_entered(client, db, ready, mail):
    resp = _password(client, "admin", ADMIN_PASSWORD)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "code_sent", "user": None}
    assert response_cookie(resp) is None
    assert db.query(UserSession).count() == 0
    assert mail.sent[-1]["to"] == "admin@example.test"
    code = mail.last_code()
    resp = client.post(CODE_URL, json={"code": code})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "signed_in"
    assert resp.json()["user"]["username"] == "admin"
    assert response_cookie(resp)
    assert client.get(ME).status_code == 200


def test_the_code_confirms_the_address_it_reached(client, db, ready, admin_user, mail):
    assert admin_user.email_confirmed_at is None
    assert sign_in(client, "admin", ADMIN_PASSWORD).status_code == 200
    db.expire_all()
    assert db.get(User, admin_user.id).email_confirmed_at is not None


def test_the_code_does_not_confirm_an_address_another_account_has_confirmed(
        client, db, ready, admin_user, pilot_user, mail):
    """The sign-in still works; the address stays unconfirmed, so two accounts
    never both hold it confirmed."""
    pilot = db.get(User, pilot_user.id)
    pilot.email = "shared@example.test"
    pilot.email_confirmed_at = _now()
    admin = db.get(User, admin_user.id)
    admin.email = "Shared@Example.test"
    db.commit()

    assert sign_in(client, "admin", ADMIN_PASSWORD).status_code == 200

    db.expire_all()
    assert db.get(User, admin_user.id).email_confirmed_at is None


def test_spaces_and_dashes_in_a_pasted_code_are_ignored(client, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    code = mail.last_code()
    assert client.post(CODE_URL, json={"code": f" {code[:3]}-{code[3:]} "}).status_code == 200


def test_a_wrong_code_is_refused_in_words_and_five_end_it(client, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    code = mail.last_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(email_codes.MAX_TRIES - 1):
        resp = client.post(CODE_URL, json={"code": wrong})
        assert resp.status_code == 400
        assert "not right" in resp.json()["detail"]
    resp = client.post(CODE_URL, json={"code": wrong})
    assert "Sign in again" in resp.json()["detail"]
    assert client.post(CODE_URL, json={"code": code}).status_code == 400


def test_the_code_works_only_in_the_browser_that_entered_the_password(client, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    code = mail.last_code()
    client.cookies.clear()
    resp = client.post(CODE_URL, json={"code": code})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "This sign-in has expired. Sign in again to get a new code."


def test_a_code_expires_after_ten_minutes(client, db, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    row = db.query(EmailCode).one()
    row.expires_at = _now() - timedelta(seconds=1)
    db.commit()
    assert client.post(CODE_URL, json={"code": mail.last_code()}).status_code == 400


def test_a_new_code_ends_the_old_one(client, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    first = mail.last_code()
    assert client.post(RESEND).json()["status"] == "code_sent"
    second = mail.last_code()
    if first != second:
        assert client.post(CODE_URL, json={"code": first}).status_code == 400
    assert client.post(CODE_URL, json={"code": second}).status_code == 200


def test_the_sixth_code_in_fifteen_minutes_is_refused(client, ready, mail):
    _password(client, "admin", ADMIN_PASSWORD)
    for _ in range(4):
        assert client.post(RESEND).status_code == 200
    resp = client.post(RESEND)
    assert resp.status_code == 429
    assert "Try again in" in resp.json()["detail"]


def test_the_code_is_stored_hashed_and_never_logged(client, db, ready, mail, caplog):
    with caplog.at_level(logging.DEBUG):
        _password(client, "admin", ADMIN_PASSWORD)
        code = mail.last_code()
        client.post(CODE_URL, json={"code": code})
    assert code not in caplog.text
    assert not any(code in (e.details or "") for e in db.query(AuditLog))


def test_an_account_without_an_address_is_told_to_ask_an_admin(client, db, admin_user, mail):
    ready_for_codes("admin")
    db.expire_all()
    user = db.get(User, admin_user.id)
    user.email = None
    db.commit()
    resp = _password(client, "admin", ADMIN_PASSWORD)
    assert resp.status_code == 403
    assert "no email address" in resp.json()["detail"]
    assert _actions(db, "login_blocked")


def test_a_code_that_cannot_be_emailed_says_so(client, db, admin_user):
    admin_user.email = "admin@example.test"
    db.commit()
    resp = _password(client, "admin", ADMIN_PASSWORD)
    assert resp.status_code == 503
    assert "could not be emailed" in resp.json()["detail"]


def test_pilots_sign_in_with_the_password_alone_when_their_switch_is_off(client, db, ready, mail):
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()
    resp = _password(client, "pilot", PILOT_PASSWORD)
    assert resp.json()["status"] == "signed_in"
    assert mail.sent == []
    # Admins still need it.
    assert _password(client, "admin", ADMIN_PASSWORD).json()["status"] == "code_sent"


@pytest.mark.parametrize("code", ["123456", "not a code"])
def test_a_code_a_resend_removed_during_its_check_is_used_up(db, ready, admin_user, code):
    """The check commits its count, then reads the code again; a resend that
    deleted it in between ends the check as used up, not as a server error."""
    from app import database
    user = db.get(User, admin_user.id)
    challenge, _ = email_codes.issue(db, user)
    db.commit()
    row = email_codes.find(db, challenge)
    commit = db.commit

    def commit_then_resend():
        commit()
        other = database.SessionLocal()
        try:
            email_codes.end_codes(other, user.id)
            other.commit()
        finally:
            other.close()

    db.commit = commit_then_resend
    try:
        assert email_codes.check(db, row, challenge, code) == email_codes.USED_UP
    finally:
        db.commit = commit


# 2. Trusted devices ---------------------------------------------------------------

def test_a_trusted_device_skips_the_code_and_stays_signed_in(client, db, ready, mail):
    resp = sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True)
    assert resp.status_code == 200
    trust = resp.cookies.get(settings.trust_cookie_name)
    assert trust and trust not in [d.token_hash for d in db.query(TrustedDevice)]
    session_cookie_line = [h for h in resp.headers.get_list("set-cookie")
                           if h.startswith(settings.session_cookie_name)][0]
    assert "max-age" in session_cookie_line.lower()
    sent = len(mail.sent)
    again = _password(client, "admin", ADMIN_PASSWORD)
    assert again.json()["status"] == "signed_in"
    assert len(mail.sent) == sent


def test_trust_is_off_when_the_setting_is_zero(client, db, ready):
    db.add(Setting(key="trusted_device_days", value="0"))
    db.commit()
    resp = sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True)
    assert resp.cookies.get(settings.trust_cookie_name) is None
    assert db.query(TrustedDevice).count() == 0


def test_a_trusted_device_needs_the_code_after_many_failed_passwords(client, ready, mail, monkeypatch):
    """Ten wrong passwords from anywhere: the right one then needs the code,
    even on a trusted device, so a stolen password alone is not enough."""
    from app.routers import auth as auth_router
    sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True)
    monkeypatch.setattr(auth_router, "_client_ip", lambda request: request.headers.get("x-test-ip", "198.51.100.1"))
    for i in range(10):
        resp = client.post(LOGIN_URL, headers={"X-Test-IP": f"203.0.113.{i + 1}"},
                           json={"username": "admin", "password": "Nope1nope!"})
        assert resp.status_code == 401
    assert _password(client, "admin", ADMIN_PASSWORD).json()["status"] == "code_sent"


def test_sign_out_other_devices_forgets_every_trusted_device(client, db, ready, mail):
    resp = sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True)
    raw = response_cookie(resp)
    assert db.query(TrustedDevice).count() == 1
    out = client.post(END_OTHERS, headers=cookie_headers(raw))
    assert out.status_code == 200
    assert db.query(TrustedDevice).count() == 0
    assert _password(client, "admin", ADMIN_PASSWORD).json()["status"] == "code_sent"


def test_admin_sign_out_of_all_devices_forgets_trusted_devices(client, db, ready, admin_headers, pilot_user):
    sign_in(client, "pilot", PILOT_PASSWORD, trust_device=True)
    assert db.query(TrustedDevice).count() == 1
    resp = client.post(f"/api/auth/users/{pilot_user.id}/end-sessions", headers=admin_headers)
    assert resp.status_code == 200
    assert db.query(TrustedDevice).count() == 0


def test_a_password_change_forgets_trusted_devices(client, db, ready, pilot_user):
    resp = sign_in(client, "pilot", PILOT_PASSWORD, trust_device=True)
    raw = response_cookie(resp)
    resp = client.post("/api/auth/change-password", headers=cookie_headers(raw),
                       json={"current_password": PILOT_PASSWORD, "new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert db.query(TrustedDevice).count() == 0


def test_change_password_counts_wrong_guesses(client, ready, pilot_headers):
    for _ in range(5):
        resp = client.post("/api/auth/change-password", headers=pilot_headers,
                           json={"current_password": "Wrong1Password", "new_password": NEW_PASSWORD})
        assert resp.status_code == 400
    resp = client.post("/api/auth/change-password", headers=pilot_headers,
                       json={"current_password": PILOT_PASSWORD, "new_password": NEW_PASSWORD})
    assert resp.status_code == 429


# 3. The dormant lock ---------------------------------------------------------------

def _dormant(db, user, days=100):
    user.last_sign_in_at = _now() - timedelta(days=days)
    user.created_at = _now() - timedelta(days=400)
    db.commit()


def test_an_account_not_used_for_the_set_days_is_locked_after_the_right_password(client, db, ready, pilot_user):
    _dormant(db, pilot_user)
    resp = _password(client, "pilot", PILOT_PASSWORD)
    assert resp.status_code == 403
    assert "Reset your password" in resp.json()["detail"]
    db.expire_all()
    assert db.get(User, pilot_user.id).lock_reason == "inactivity"
    assert [e.user_name for e in _actions(db, "lock")] == ["System"]


def test_a_wrong_password_on_a_dormant_account_says_only_wrong(client, db, ready, pilot_user):
    _dormant(db, pilot_user)
    resp = _password(client, "pilot", "Wrong1Password")
    assert resp.status_code == 401


def test_the_lock_is_off_when_the_setting_is_zero(client, db, ready, pilot_user, mail):
    db.add(Setting(key="dormant_lock_days", value="0"))
    db.commit()
    _dormant(db, pilot_user)
    assert _password(client, "pilot", PILOT_PASSWORD).status_code == 200


def test_a_reset_unlocks_the_account(client, db, ready, pilot_user, mail):
    _dormant(db, pilot_user)
    _confirmed(db, pilot_user)
    _password(client, "pilot", PILOT_PASSWORD)
    client.post(FORGOT, json={"identifier": "pilot"})
    token = mail.last_token()
    assert client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD}).status_code == 200
    db.expire_all()
    assert db.get(User, pilot_user.id).locked_at is None
    assert _actions(db, "unlock")
    assert sign_in(client, "pilot", NEW_PASSWORD).status_code == 200


def test_the_sign_in_page_states_the_rule(client, db):
    assert client.get(INFO).json() == {
        "dormant_days": 90,
        "dormant_notice": "Accounts not signed in within the past 3 months require a password reset.",
        "trusted_device_days": 30,
    }
    db.add(Setting(key="dormant_lock_days", value="0"))
    db.add(Setting(key="trusted_device_days", value="0"))
    db.commit()
    assert client.get(INFO).json() == {"dormant_days": 0, "dormant_notice": None, "trusted_device_days": 0}


# 4. Password reset -----------------------------------------------------------------

def test_forgot_password_answers_the_same_for_any_identifier(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    answers = {client.post(FORGOT, json={"identifier": who}).json()["message"]
               for who in ("pilot", "PILOT@example.test", "ghost", "nobody@example.test")}
    assert len(answers) == 1
    assert [m["to"] for m in mail.sent] == ["pilot@example.test", "pilot@example.test"]


def test_no_link_goes_to_an_unconfirmed_address(client, db, ready, mail):
    client.post(FORGOT, json={"identifier": "pilot"})
    assert mail.sent == []


def test_a_reset_link_works_once_and_ends_every_session(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    other = session_cookie(pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    token = mail.last_token()
    resp = client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert client.get(ME, headers=cookie_headers(other)).status_code == 401
    again = client.post(RESET, json={"token": token, "new_password": "AnotherPassw0rd!"})
    assert again.status_code == 400
    assert "expired or was already used" in again.json()["detail"]


def test_each_reset_email_names_its_account(client, db, ready, pilot_user, supervisor_user, mail):
    """Two accounts on one confirmed address get one link each, and each email
    says which account its link resets."""
    for user in (pilot_user, supervisor_user):
        user.email = "shared@example.test"
        user.email_confirmed_at = _now()
    db.commit()
    client.post(FORGOT, json={"identifier": "shared@example.test"})
    resets = [m for m in mail.sent if "reset" in m["subject"].lower()]
    assert sorted(m["to"] for m in resets) == ["shared@example.test", "shared@example.test"]
    assert any("account pilot." in m["text"] for m in resets)
    assert any("account supervisor." in m["text"] for m in resets)


def test_asking_again_keeps_the_first_link_and_its_end(client, db, ready, pilot_user, mail):
    """Nobody can cancel the owner's link, or stretch one, by asking for more."""
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    first = mail.last_token()
    client.post(FORGOT, json={"identifier": "pilot"})
    second = mail.last_token()
    assert first != second
    ends = {row.expires_at for row in db.query(PasswordReset)}
    assert len(ends) == 1
    assert client.post(RESET, json={"token": first, "new_password": NEW_PASSWORD}).status_code == 200
    # The reset ends every link.
    assert client.post(RESET, json={"token": second, "new_password": "AnotherPassw0rd!"}).status_code == 400


def test_an_expired_reset_link_is_refused(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    row = db.query(PasswordReset).one()
    row.expires_at = _now() - timedelta(seconds=1)
    db.commit()
    assert client.post(RESET, json={"token": mail.last_token(), "new_password": NEW_PASSWORD}).status_code == 400


def test_a_weak_password_keeps_the_link(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    token = mail.last_token()
    assert client.post(RESET, json={"token": token, "new_password": "short1Aa"}).status_code == 400
    assert client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD}).status_code == 200


def test_reset_links_are_stored_hashed(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    assert mail.last_token() not in db.query(PasswordReset).one().token_hash


def _reset_meanwhile(monkeypatch, user_id):
    """Make a password reset commit, on its own connection, right after the
    sign-in has checked the password (or the code) and before it signs in."""
    from app import database
    from app.routers.auth import hash_password
    from app.services import password_reset, sign_in_policy
    original = sign_in_policy.check_dormant
    done = []

    def check_then_reset(db, user, now=None):
        locked = original(db, user, now)
        if not done:
            done.append(True)
            other = database.SessionLocal()
            try:
                target = other.get(User, user_id)
                target.password_hash = hash_password(NEW_PASSWORD)
                password_reset.after_password_set(other, target)
                other.commit()
            finally:
                other.close()
        return locked

    monkeypatch.setattr(sign_in_policy, "check_dormant", check_then_reset)
    return done


def test_a_reset_during_a_password_sign_in_refuses_the_session(client, db, ready, pilot_user, mail, monkeypatch):
    """The reset lands after the password check and before the session is
    written: the sign-in must not leave a session the reset cannot end."""
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()
    done = _reset_meanwhile(monkeypatch, pilot_user.id)
    resp = _password(client, "pilot", PILOT_PASSWORD)
    assert done
    assert resp.status_code == 401
    assert response_cookie(resp) is None
    assert db.query(UserSession).filter(UserSession.user_id == pilot_user.id).count() == 0
    assert _password(client, "pilot", NEW_PASSWORD).json()["status"] == "signed_in"


def test_a_reset_during_a_password_check_sends_no_code(client, db, ready, admin_user, mail, monkeypatch):
    done = _reset_meanwhile(monkeypatch, admin_user.id)
    resp = _password(client, "admin", ADMIN_PASSWORD)
    assert done
    assert resp.status_code == 401
    assert mail.sent == []
    assert db.query(EmailCode).filter(EmailCode.user_id == admin_user.id).count() == 0


def test_a_reset_during_a_code_check_refuses_the_session(client, db, ready, admin_user, mail):
    resp = _password(client, "admin", ADMIN_PASSWORD)
    assert resp.json()["status"] == "code_sent"
    code = mail.last_code()
    with pytest.MonkeyPatch.context() as mp:
        done = _reset_meanwhile(mp, admin_user.id)
        resp = client.post(CODE_URL, json={"code": code})
    assert done
    assert resp.status_code == 401
    assert response_cookie(resp) is None
    assert db.query(UserSession).filter(UserSession.user_id == admin_user.id).count() == 0


def test_a_reset_after_a_sign_in_ends_that_session(client, db, ready, admin_headers, pilot_user, mail):
    """The other order: the sign-in commits first, so the reset sees its
    session and ends it."""
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()
    resp = _password(client, "pilot", PILOT_PASSWORD)
    raw = response_cookie(resp)
    assert raw
    client.cookies.clear()
    reset = client.post(f"/api/auth/users/{pilot_user.id}/reset-password", headers=admin_headers,
                        json={"new_password": NEW_PASSWORD})
    assert reset.status_code == 200, reset.text
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 401


# 5. Email address changes ------------------------------------------------------------

def test_a_new_address_waits_for_its_link(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    here = session_cookie(pilot_user)
    elsewhere = session_cookie(pilot_user)
    resp = client.patch(ME, headers=cookie_headers(here),
                        json={"email": "new@example.test", "current_password": PILOT_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "pilot@example.test"
    assert resp.json()["pending_email"] == "new@example.test"
    assert sorted(m["to"] for m in mail.sent) == ["new@example.test", "pilot@example.test"]
    token = mail.sent[0]["text"].split("#token=")[1].split()[0]
    resp = client.post(CONFIRM, headers=cookie_headers(here), json={"token": token})
    assert resp.status_code == 200, resp.text
    db.expire_all()
    user = db.get(User, pilot_user.id)
    assert user.email == "new@example.test" and user.email_confirmed_at is not None
    assert client.get(ME, headers=cookie_headers(here)).status_code == 200
    assert client.get(ME, headers=cookie_headers(elsewhere)).status_code == 401
    assert client.post(CONFIRM, json={"token": token}).status_code == 400


def test_an_address_another_account_confirmed_is_refused(client, db, ready, admin_user, pilot_user, pilot_headers):
    _confirmed(db, admin_user)
    resp = client.patch(ME, headers=pilot_headers,
                        json={"email": "ADMIN@example.test", "current_password": PILOT_PASSWORD})
    assert resp.status_code == 409


def test_an_address_another_account_took_meanwhile_is_refused_at_the_link(
        client, db, ready, admin_user, pilot_user, mail):
    """Both asked for the same address while neither had it; the second link
    to be opened is refused and its account keeps its old address."""
    _confirmed(db, pilot_user)
    pilot = session_cookie(pilot_user)
    resp = client.patch(ME, headers=cookie_headers(pilot),
                        json={"email": "shared@example.test", "current_password": PILOT_PASSWORD})
    assert resp.status_code == 200, resp.text
    pilot_token = mail.sent[0]["text"].split("#token=")[1].split()[0]
    admin = db.get(User, admin_user.id)
    admin.email = "Shared@Example.test"
    admin.email_confirmed_at = _now()
    db.commit()

    resp = client.post(CONFIRM, headers=cookie_headers(pilot), json={"token": pilot_token})

    assert resp.status_code == 409
    assert "Another account already uses this email address" in resp.json()["detail"]
    db.expire_all()
    user = db.get(User, pilot_user.id)
    assert user.email == "pilot@example.test"
    assert client.get(ME, headers=cookie_headers(pilot)).status_code == 200
    assert not _actions(db, "confirm_email")
    # Refused with nothing changed: the link is still there to open later.
    assert db.query(EmailChange).filter(EmailChange.user_id == pilot_user.id).count() == 1


def test_an_old_confirmation_link_stops_working_when_an_admin_replaces_the_address(
        client, db, ready, admin_headers, pilot_user, mail):
    """The admin sent a link to the address, then corrected it: the old link
    must not put the old address back, confirmed, as the reset destination."""
    resp = client.post(f"/api/auth/users/{pilot_user.id}/confirm-link", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    old_link = mail.last_token()
    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers,
                        json={"email": "corrected@example.test"})
    assert resp.status_code == 200, resp.text

    resp = client.post(CONFIRM, json={"token": old_link})
    assert resp.status_code == 400
    db.expire_all()
    user = db.get(User, pilot_user.id)
    assert user.email == "corrected@example.test"
    assert user.email_confirmed_at is None


def test_confirming_a_new_address_keeps_this_browser_only_as_an_ordinary_session(client, db, ready, mail):
    """Trusted devices are forgotten, so the browser that stays signed in loses
    its trusted lifetime too; the normal limits apply from now."""
    raw = response_cookie(sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True))
    client.cookies.clear()
    resp = client.post("/api/auth/email-change", headers=cookie_headers(raw),
                       json={"email": "new-admin@example.test", "current_password": ADMIN_PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = client.post(CONFIRM, headers=cookie_headers(raw), json={"token": mail.last_token()})
    assert resp.status_code == 200, resp.text
    db.expire_all()
    row = db.query(UserSession).one()
    assert not row.trusted
    assert row.expires_at <= _now() + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES + 1)
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 200


def test_an_address_cannot_be_blanked(client, ready, pilot_headers):
    assert client.patch(ME, headers=pilot_headers, json={"email": ""}).status_code == 400


def test_an_admin_change_to_a_confirmed_address_also_waits_for_the_link(
        client, db, ready, admin_headers, pilot_user, mail):
    _confirmed(db, pilot_user)
    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers,
                        json={"email": "moved@example.test"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "pilot@example.test"
    assert resp.json()["pending_email"] == "moved@example.test"
    assert db.query(EmailChange).count() == 1


def test_an_admin_sets_an_unconfirmed_address_at_once(client, db, ready, admin_headers, pilot_user, mail):
    resp = client.patch(f"/api/auth/users/{pilot_user.id}", headers=admin_headers,
                        json={"email": "typo-fixed@example.test"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "typo-fixed@example.test"
    assert mail.sent == []


def test_a_digest_address_is_used_only_after_its_link(client, db, ready, supervisor_user, mail):
    from app.services.email_digest import digest_address
    ready_for_codes("supervisor")
    db.expire_all()
    _confirmed(db, db.get(User, supervisor_user.id))
    headers = session_headers(supervisor_user)
    resp = client.put("/api/notifications/preferences", headers=headers,
                      json={"email_override": "desk@example.test"})
    assert resp.status_code == 200, resp.text
    assert mail.sent[-1]["to"] == "desk@example.test"
    assert (resp.json()["email_override"], resp.json()["email_override_confirmed"]) == ("desk@example.test", False)
    db.expire_all()
    user = db.get(User, supervisor_user.id)
    pref = db.query(NotificationPreference).filter_by(user_id=user.id).one()
    assert digest_address(db, user, pref) == "supervisor@example.test"
    assert client.post(CONFIRM, json={"token": mail.last_token()}).status_code == 200
    db.expire_all()
    pref = db.query(NotificationPreference).filter_by(user_id=user.id).one()
    assert digest_address(db, user, pref) == "desk@example.test"
    # A later save answers with the address as stored, now confirmed.
    resp = client.put("/api/notifications/preferences", headers=headers, json={"email_override": "desk@example.test"})
    assert (resp.json()["email_override"], resp.json()["email_override_confirmed"]) == ("desk@example.test", True)


def test_an_unconfirmed_account_address_gets_no_digest(db, pilot_user):
    from app.services.email_digest import digest_address
    pilot_user.email = "pilot@example.test"
    db.commit()
    assert digest_address(db, pilot_user, NotificationPreference(user_id=pilot_user.id)) is None


# 6. The break-glass link -------------------------------------------------------------

def _cli_link(capsys, username="admin"):
    from app.cli import main
    assert main(["admin-signin", username]) == 0
    return capsys.readouterr().out.strip().splitlines()[-1].split("#token=")[1]


def test_the_server_command_prints_a_link_that_signs_an_admin_in_once(client, db, admin_user, capsys):
    token = _cli_link(capsys)
    resp = client.post(LINK, json={"token": token})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "signed_in"
    assert response_cookie(resp)
    assert [e.user_name for e in _actions(db, "sign_in_link")] == ["System"]
    assert "command line" in _actions(db, "login")[0].details
    assert client.post(LINK, json={"token": token}).status_code == 400


def test_the_link_clears_a_dormant_lock(client, db, admin_user, capsys):
    _dormant(db, admin_user)
    admin_user.locked_at = _now()
    admin_user.lock_reason = "inactivity"
    db.commit()
    assert client.post(LINK, json={"token": _cli_link(capsys)}).status_code == 200
    db.expire_all()
    assert db.get(User, admin_user.id).locked_at is None


def test_the_link_lasts_fifteen_minutes(client, db, admin_user, capsys):
    token = _cli_link(capsys)
    row = db.query(SignInLink).one()
    row.expires_at = _now() - timedelta(seconds=1)
    db.commit()
    assert client.post(LINK, json={"token": token}).status_code == 400


def test_the_command_refuses_anyone_but_an_active_admin(db, pilot_user, capsys):
    from app.cli import main
    assert main(["admin-signin", "pilot"]) == 1
    assert main(["admin-signin", "ghost"]) == 1
    assert db.query(SignInLink).count() == 0


# 7. Address blocks and trusted addresses, for admins ------------------------------------

def test_admins_list_and_lift_blocks(client, db, admin_headers, pilot_headers):
    from app.services import ip_blocks
    from app.services.sign_in_policy import IP_FAILURE_LIMIT
    for _ in range(IP_FAILURE_LIMIT):
        ip_blocks.count_ip_failure("203.0.113.5")
    assert client.get("/api/auth/ip-blocks", headers=pilot_headers).status_code == 403
    blocks = client.get("/api/auth/ip-blocks", headers=admin_headers).json()
    assert [b["address"] for b in blocks] == ["203.0.113.5"]
    assert client.post(f"/api/auth/ip-blocks/{blocks[0]['id']}/lift", headers=admin_headers).status_code == 200
    assert client.get("/api/auth/ip-blocks", headers=admin_headers).json() == []


def test_a_blocked_address_is_refused_even_with_the_right_password(client, db, ready, monkeypatch):
    from app.routers import auth as auth_router
    from app.services import ip_blocks
    from app.services.sign_in_policy import IP_FAILURE_LIMIT
    monkeypatch.setattr(auth_router, "_client_ip", lambda request: "203.0.113.5")
    for _ in range(IP_FAILURE_LIMIT):
        ip_blocks.count_ip_failure("203.0.113.5")
    resp = _password(client, "pilot", PILOT_PASSWORD)
    assert resp.status_code == 429
    assert "from this network" in resp.json()["detail"]


def test_admins_trust_and_untrust_an_address(client, db, admin_headers, pilot_headers):
    url = "/api/auth/trusted-addresses"
    assert client.post(url, headers=pilot_headers, json={"address": "192.0.2.1", "label": "Office"}).status_code == 403
    resp = client.post(url, headers=admin_headers, json={"address": "192.0.2.77/24", "label": "Main office"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["network"] == "192.0.2.0/24"
    assert client.post(url, headers=admin_headers, json={"address": "192.0.2.0/24", "label": "x"}).status_code == 409
    bad = client.post(url, headers=admin_headers, json={"address": "10.0.0.0/16", "label": "LAN"})
    assert bad.status_code == 400 and "Private" in bad.json()["detail"]
    assert client.post(url, headers=admin_headers, json={"address": "192.0.2.9", "label": " "}).status_code == 400
    assert [r["label"] for r in client.get(url, headers=admin_headers).json()] == ["Main office"]
    assert client.delete(f"{url}/{resp.json()['id']}", headers=admin_headers).status_code == 200
    assert client.get(url, headers=admin_headers).json() == []
    assert {e.action for e in db.query(AuditLog).filter(AuditLog.entity_type == "trusted_address")} == \
        {"create", "delete"}


def test_sign_in_status_reports_whether_mail_can_go_out(client, db, admin_headers):
    assert client.get("/api/auth/sign-in-status", headers=admin_headers).json() == {"smtp_configured": False}
    ready_for_codes("admin")
    assert client.get("/api/auth/sign-in-status", headers=admin_headers).json() == {"smtp_configured": True}


# 8. The migration ----------------------------------------------------------------------

def test_the_migration_downgrades_and_upgrades_again(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'sign_in.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0019_sessions")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert not tables & {"auth_throttle", "ip_blocks", "email_codes", "trusted_devices", "rate_limits"}
        assert "locked_at" not in {c["name"] for c in inspect(engine).get_columns("users")}
    finally:
        engine.dispose()
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        assert "auth_throttle" in set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_the_migration_starts_the_dormant_count_at_the_upgrade(tmp_path, monkeypatch):
    from sqlalchemy import text
    url = f"sqlite:///{tmp_path / 'dormant.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0019_sessions")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (username, password_hash, display_name, role, is_active, theme, created_at) "
                          "VALUES ('old', 'x', 'Old', 'pilot', 1, 'dark', '2020-01-01 00:00:00')"))
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        value = conn.execute(text("SELECT last_sign_in_at FROM users")).scalar_one()
    engine.dispose()
    assert value.startswith(str(datetime.now(timezone.utc).year))


def test_the_sessions_downgrade_refuses_login_tokens_from_before_the_upgrade(tmp_path, monkeypatch):
    """Stepping back past 0019 bumps every token_version, so a login token the
    older release issued before the upgrade is not accepted again. API tokens
    do not carry it and are left alone."""
    from sqlalchemy import text
    url = f"sqlite:///{tmp_path / 'sessions.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0019_sessions")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for name, version in (("old", 0), ("changed", 3)):
                conn.execute(text(
                    "INSERT INTO users (username, password_hash, display_name, role, is_active, theme, created_at, "
                    "token_version) VALUES (:n, 'x', :n, 'pilot', 1, 'dark', '2020-01-01 00:00:00', :v)"),
                    {"n": name, "v": version})
            conn.execute(text(
                "INSERT INTO api_tokens (name, token_hash, token_prefix, user_id, read_only) "
                "SELECT 'Script', 'h', 'dum_abc', id, 1 FROM users WHERE username = 'old'"))
        command.downgrade(cfg, "0018_rolling_requirements")
        with engine.connect() as conn:
            versions = dict(conn.execute(text("SELECT username, token_version FROM users")).all())
            token = conn.execute(text("SELECT token_hash, revoked_at FROM api_tokens")).one()
    finally:
        engine.dispose()
    assert versions == {"old": 1, "changed": 4}
    assert tuple(token) == ("h", None)


# 9. Review fixes ------------------------------------------------------------------------

def test_the_forced_code_outlasts_the_failure_window(client, db, ready, mail):
    """Ten failures mark the account. Waiting out the 15-minute count does not
    let the right password in without the code; a completed sign-in clears it."""
    from app.services import sign_in_policy as policy
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()
    long_ago = _now() - timedelta(minutes=16)
    for _ in range(policy.THROTTLE_LIMITS["password"]):
        policy.count_password_failure("pilot", long_ago)
    assert _password(client, "pilot", PILOT_PASSWORD).json()["status"] == "code_sent"
    assert client.post(CODE_URL, json={"code": mail.last_code()}).json()["status"] == "signed_in"
    db.expire_all()
    assert db.query(User).filter_by(username="pilot").one().code_forced_at is None
    assert _password(client, "pilot", PILOT_PASSWORD).json()["status"] == "signed_in"


def test_a_password_reset_clears_the_forced_code(client, db, ready, pilot_user, admin_headers):
    from app.services import sign_in_policy as policy
    for _ in range(policy.THROTTLE_LIMITS["password"]):
        policy.count_password_failure("pilot")
    db.expire_all()
    assert db.get(User, pilot_user.id).code_forced_at is not None
    resp = client.post(f"/api/auth/users/{pilot_user.id}/reset-password", headers=admin_headers,
                       json={"new_password": NEW_PASSWORD})
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(User, pilot_user.id).code_forced_at is None


def test_failures_mark_a_username_sqlite_does_not_fold(db, ready):
    """The count is keyed by username_key; the mark must find the same account
    even where SQLite's lower() would not (non-ASCII, surrounding space)."""
    from app.services import sign_in_policy as policy
    from app.routers.auth import hash_password
    user = User(username="Änne", display_name="Test Pilot", role="pilot", is_active=True,
                password_hash=hash_password(PILOT_PASSWORD))
    db.add(user)
    db.commit()
    for _ in range(policy.THROTTLE_LIMITS["password"]):
        policy.count_password_failure("ÄNNE")
    db.expire_all()
    assert db.get(User, user.id).code_forced_at is not None


@pytest.mark.parametrize("stored, days", [("+0", 0), (" 0 ", 0), ("45", 45), ("-5", 90), ("soon", 90)])
def test_day_settings_are_read_as_the_settings_page_checks_them(db, stored, days):
    from app.services import sign_in_policy as policy
    db.add(Setting(key=policy.DORMANT_DAYS_KEY, value=stored))
    db.commit()
    assert policy._days(db, policy.DORMANT_DAYS_KEY, 90) == days


def test_a_sign_in_that_landed_after_the_load_keeps_the_account_unlocked(db, ready, pilot_user):
    """check_dormant judges the user as loaded; a sign-in committed since then
    must not be locked out on stale dates."""
    from app import database
    from app.services import sign_in_policy as policy
    long_ago = _now() - timedelta(days=200)
    db.add(Setting(key=policy.DORMANT_DAYS_KEY, value="90"))
    user = db.get(User, pilot_user.id)
    user.last_sign_in_at = long_ago
    user.password_set_at = long_ago
    db.commit()
    assert user.last_sign_in_at is not None
    other = database.SessionLocal()
    try:
        other.get(User, pilot_user.id).last_sign_in_at = _now()
        other.commit()
    finally:
        other.close()

    assert policy.check_dormant(db, user) is False
    db.expire_all()
    assert db.get(User, pilot_user.id).locked_at is None
    assert not db.query(AuditLog).filter_by(action="lock").count()


def test_a_new_address_needs_the_current_password(client, db, ready, pilot_user, mail):
    _confirmed(db, pilot_user)
    headers = session_headers(pilot_user)
    for body in ({"email": "new@example.test"}, {"email": "new@example.test", "current_password": "Wrong1Password"}):
        resp = client.patch(ME, headers=headers, json=body)
        assert resp.status_code == 400
        assert resp.json()["detail"] == "Current password is incorrect"
        resp = client.post("/api/auth/email-change", headers=headers, json=body)
        assert resp.status_code == 400
    assert mail.sent == []
    assert db.query(EmailChange).count() == 0
    # The guesses count under the sign-in limits: four so far, a fifth, then refused.
    assert client.patch(ME, headers=headers, json={"email": "new@example.test"}).status_code == 400
    assert client.patch(ME, headers=headers, json={"email": "new@example.test",
                                                   "current_password": PILOT_PASSWORD}).status_code == 429


def test_a_link_for_the_current_address_needs_no_password(client, db, ready, pilot_user, mail):
    resp = client.post("/api/auth/email-change", headers=session_headers(pilot_user),
                       json={"email": "pilot@example.test"})
    assert resp.status_code == 200, resp.text
    assert mail.sent[-1]["to"] == "pilot@example.test"


def test_links_carry_the_token_after_the_hash(client, db, ready, pilot_user, mail):
    from app.services.auth_mail import link
    assert link("/reset-password", "abc") == f"{settings.PUBLIC_ORIGIN}/reset-password#token=abc"
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    assert "#token=" in mail.sent[-1]["text"] and "?token=" not in mail.sent[-1]["text"]
    assert "?token=" not in mail.sent[-1]["html"]


def _two_sessions():
    from app import database
    return database.SessionLocal(), database.SessionLocal()


def test_a_reset_link_used_twice_at_once_works_once(client, db, ready, pilot_user, mail):
    from app.services import password_reset
    _confirmed(db, pilot_user)
    client.post(FORGOT, json={"identifier": "pilot"})
    token = mail.last_token()
    first, second = _two_sessions()
    try:
        row_a = password_reset.find_reset(first, token)
        row_b = password_reset.find_reset(second, token)
        assert row_a is not None and row_b is not None
        assert password_reset.complete_reset(first, row_a, "hash-a") is not None
        first.commit()
        assert password_reset.complete_reset(second, row_b, "hash-b") is None
        second.rollback()
    finally:
        first.close()
        second.close()
    db.expire_all()
    assert db.get(User, pilot_user.id).password_hash == "hash-a"


def test_a_sign_in_link_used_twice_at_once_works_once(db, admin_user, capsys):
    from app.services import password_reset
    from app.services.one_time import use_up
    token = _cli_link(capsys)
    first, second = _two_sessions()
    try:
        # The second request found the link before the first used it up.
        row = second.query(SignInLink).one()
        assert password_reset.use_sign_in_link(first, token) is not None
        first.commit()
        assert not use_up(second, SignInLink, row)
    finally:
        first.close()
        second.close()


def test_a_confirmation_link_used_twice_at_once_works_once(client, db, ready, pilot_user, mail):
    from app.services import email_change
    client.post("/api/auth/email-change", headers=session_headers(pilot_user), json={"email": "pilot@example.test"})
    token = mail.last_token()
    first, second = _two_sessions()
    try:
        row_a = email_change.find(first, token)
        row_b = email_change.find(second, token)
        assert email_change.confirm(first, row_a, None)[0] is not None
        first.commit()
        assert email_change.confirm(second, row_b, None) == (None, 0)
    finally:
        first.close()
        second.close()


def test_a_restored_account_counts_as_used_at_the_restore(client, db):
    """A backup from before the column existed: the dormant lock counts from the restore."""
    from app.routers.auth import hash_password
    from app.routers.backup import _restore_main_tables
    long_ago = (_now() - timedelta(days=400)).isoformat()
    _restore_main_tables(db, {"users": [{
        "id": 7, "username": "restored", "password_hash": hash_password(PILOT_PASSWORD),
        "display_name": "Restored Pilot", "role": "pilot", "email": "restored@example.test", "is_active": True,
        "theme": "dark", "token_version": 0, "created_at": long_ago, "updated_at": long_ago,
    }]})
    db.add(Setting(key="sign_in_code_pilot", value="false"))
    db.commit()
    resp = _password(client, "restored", PILOT_PASSWORD)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "signed_in"


def test_setup_needs_an_email_address(client, db, tmp_path, monkeypatch):
    from app.routers.backup import _install_token_path
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    with open(_install_token_path(), "w") as f:
        f.write("setup-token")
    resp = client.post("/api/auth/setup", headers={"X-Install-Token": "setup-token"},
                       json={"username": "founder", "password": NEW_PASSWORD, "display_name": "Founder"})
    assert resp.status_code == 400
    assert "email address is required" in resp.json()["detail"]
    assert db.query(User).count() == 0


@pytest.mark.parametrize("email", [None, "", "   "])
def test_a_new_user_needs_an_email_address(client, db, admin_headers, email):
    body = {"username": "newbie", "password": NEW_PASSWORD, "display_name": "Newbie", "role": "pilot"}
    if email is not None:
        body["email"] = email
    assert client.post("/api/auth/users", headers=admin_headers, json=body).status_code == 422
    body["email"] = "newbie@example.test"
    assert client.post("/api/auth/users", headers=admin_headers, json=body).status_code == 200


def test_saving_an_unconfirmed_digest_address_again_sends_a_new_link(client, db, ready, supervisor_user, mail):
    headers = session_headers(supervisor_user)
    body = {"email_override": "desk@example.test"}
    assert client.put("/api/notifications/preferences", headers=headers, json=body).status_code == 200
    resp = client.put("/api/notifications/preferences", headers=headers, json=body)
    assert "Open the link" in resp.json()["message"]
    assert [m["to"] for m in mail.sent] == ["desk@example.test", "desk@example.test"]
    assert client.post(CONFIRM, json={"token": mail.last_token()}).status_code == 200
    resp = client.put("/api/notifications/preferences", headers=headers, json=body)
    assert resp.json()["message"] == "Notification preferences updated"
    assert len(mail.sent) == 2


def test_an_admin_sends_a_confirmation_link_for_an_unconfirmed_address(
        client, db, ready, admin_headers, pilot_user, pilot_headers, mail):
    other = session_cookie(pilot_user)
    url = f"/api/auth/users/{pilot_user.id}/confirm-link"
    assert client.post(url, headers=pilot_headers).status_code == 403
    resp = client.post(url, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert mail.sent[-1]["to"] == "pilot@example.test"
    resp = client.post(CONFIRM, json={"token": mail.last_token()})
    assert resp.json()["sessions_ended"] == 0
    db.expire_all()
    assert db.get(User, pilot_user.id).email_confirmed_at is not None
    assert client.get(ME, headers=cookie_headers(other)).status_code == 200
    assert client.post(url, headers=admin_headers).status_code == 400


def test_sign_out_other_devices_makes_this_session_an_ordinary_one(client, db, ready):
    resp = sign_in(client, "admin", ADMIN_PASSWORD, trust_device=True)
    raw = response_cookie(resp)
    row = db.query(UserSession).one()
    assert row.trusted and row.expires_at > _now() + timedelta(days=29)
    assert client.post(END_OTHERS, headers=cookie_headers(raw)).status_code == 200
    db.expire_all()
    row = db.query(UserSession).one()
    assert not row.trusted
    assert row.expires_at <= _now() + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES + 1)
    assert client.get(ME, headers=cookie_headers(raw)).status_code == 200
