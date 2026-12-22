"""Input and resource limits (security redesign, phase 2).

Each test here fails when its change is reverted: capped sign-in fields, the
pixel limit on images, fixed error messages, path containment, byte-wise
signature comparison, geocoding cache and throttle, weather bounds, the report
body cap, the SMTP port check and the Skydio client's logging and URL quoting.
"""

from app.models.audit_log import AuditLog
from tests.conftest import ADMIN_PASSWORD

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
