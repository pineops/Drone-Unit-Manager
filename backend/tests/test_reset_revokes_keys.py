"""Any password reset revokes the account's API keys; an own change does not.

A reset is what happens when the old password may be known to someone else,
so a key made with that access must stop too (owner decision 2026-12-22).
"""

from app.models.api_token import ApiToken
from app.services import api_tokens, password_reset
from tests.conftest import ADMIN_PASSWORD, _seed_user
from tests.session_auth import session_headers

NEW_PASSWORD = "BrandNewPassw0rd!"


def _key_for(db, user, name="Key"):
    token = ApiToken(name=name, token_hash=api_tokens.hash_token(api_tokens.generate_token()),
                     token_prefix="dum_test", user_id=user.id, read_only=True)
    db.add(token)
    db.commit()
    return token


def _live_keys(db, user):
    db.expire_all()
    return db.query(ApiToken).filter(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None)).count()


def test_admin_reset_revokes_the_users_keys(client, db, admin_headers):
    other = _seed_user(db, username="second", role="admin", password=ADMIN_PASSWORD)
    _key_for(db, other)
    _key_for(db, other, "Second key")
    resp = client.post(f"/api/auth/users/{other.id}/reset-password", headers=admin_headers,
                       json={"new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert _live_keys(db, other) == 0


def test_admin_reset_leaves_other_users_keys(client, db, admin_user, admin_headers):
    other = _seed_user(db, username="second", role="admin", password=ADMIN_PASSWORD)
    _key_for(db, admin_user)
    client.post(f"/api/auth/users/{other.id}/reset-password", headers=admin_headers,
                json={"new_password": NEW_PASSWORD})
    assert _live_keys(db, admin_user) == 1


def test_emailed_reset_revokes_the_users_keys(db, admin_user):
    _key_for(db, admin_user)
    raw = password_reset.issue_reset(db, admin_user)
    db.commit()
    row = password_reset.find_reset(db, raw)
    assert password_reset.complete_reset(db, row, "hash") is not None
    db.commit()
    assert _live_keys(db, admin_user) == 0


def test_own_password_change_keeps_the_keys(client, db, admin_user):
    _key_for(db, admin_user)
    resp = client.post("/api/auth/change-password", headers=session_headers(admin_user),
                       json={"current_password": ADMIN_PASSWORD, "new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    assert _live_keys(db, admin_user) == 1
