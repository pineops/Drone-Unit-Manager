"""Merging away a pilot who has a sign-in account needs an admin.

The merge moves that account onto the keeper, which changes whose records the
account can edit; a supervisor must not be able to do that (owner decision
2026-12-22). Pilots without an account still merge as before.
"""

from app.models.pilot import Pilot
from app.models.user import User


def _pair(db):
    keeper = Pilot(first_name="Keep", last_name="Er")
    duplicate = Pilot(first_name="Dupe", last_name="Licate")
    db.add_all([keeper, duplicate])
    db.commit()
    return keeper, duplicate


def _merge(client, headers, keeper, duplicate):
    return client.post(f"/api/pilots/{keeper.id}/merge", headers=headers, json={"source_id": duplicate.id})


def test_supervisor_cannot_merge_a_pilot_with_an_account(client, db, supervisor_headers, pilot_user):
    keeper, duplicate = _pair(db)
    pilot_user.pilot_id = duplicate.id
    db.commit()
    resp = _merge(client, supervisor_headers, keeper, duplicate)
    assert resp.status_code == 403
    db.expire_all()
    assert db.get(Pilot, duplicate.id) is not None
    assert db.get(User, pilot_user.id).pilot_id == duplicate.id


def test_admin_can_merge_a_pilot_with_an_account(client, db, admin_headers, pilot_user):
    keeper, duplicate = _pair(db)
    pilot_user.pilot_id = duplicate.id
    db.commit()
    resp = _merge(client, admin_headers, keeper, duplicate)
    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(User, pilot_user.id).pilot_id == keeper.id


def test_supervisor_can_merge_pilots_without_accounts(client, db, supervisor_headers):
    keeper, duplicate = _pair(db)
    duplicate_id = duplicate.id
    resp = _merge(client, supervisor_headers, keeper, duplicate)
    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(Pilot, duplicate_id) is None


def test_an_api_key_cannot_merge_a_pilot_with_an_account(client, db, admin_headers, pilot_user):
    keeper, duplicate = _pair(db)
    pilot_user.pilot_id = duplicate.id
    db.commit()
    token = client.post("/api/api-tokens", headers=admin_headers, json={
        "name": "roster", "permissions": {"pilots.view": "yes", "pilots.manage": "yes"}}).json()["token"]

    resp = _merge(client, {"Authorization": f"Bearer {token}"}, keeper, duplicate)

    assert resp.status_code == 403
    db.expire_all()
    assert db.get(Pilot, duplicate.id) is not None
