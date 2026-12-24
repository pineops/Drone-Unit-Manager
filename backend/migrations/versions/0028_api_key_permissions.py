"""api key permissions

Each API key gets its own permissions, using the role grid's keys and values,
and a level for each sensitive area (users, sign-in, settings, backups), in
place of the read-only switch and the list of areas.

Every existing key keeps what it could reach: each area it named (all areas
but the audit log, when it named none) becomes that area's keys at their
highest value, view keys only for a read-only key. No existing key gets a
sensitive area. Operating authorities were not reachable before, so no
existing key gets them.

The downgrade turns the keys back into areas: an area is named when the key
holds any of its keys, and a key holding no write key is read-only. Keys made
for operating authorities or a sensitive area lose them.

The key lists are frozen here as they stood in 4.0.0, so later changes to the
role grid do not change what this migration does.

Revision ID: 0028_api_key_permissions
Revises: 0027_three_themes
Create Date: 2026-12-23 14:00:00.000000

"""
import json
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0028_api_key_permissions'
down_revision: str | None = '0027_three_themes'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 4.0.0 area -> {key: highest value}.
AREA_KEYS = {
    "fleet": {"fleet.view": "yes", "fleet.manage": "yes", "fleet.location": "yes", "checkouts.use": "yes",
              "checkouts.delete": "yes", "registrations.view": "yes", "registrations.manage": "yes"},
    "flights": {"flights.view": "yes", "flights.create": "yes", "flights.edit": "all", "flights.delete": "all",
                "flights.review": "yes", "flight_plans.view": "yes", "flight_plans.create": "yes",
                "flight_plans.edit": "all", "flight_plans.approve": "yes", "logs.view": "yes",
                "logs.create": "yes", "logs.edit": "all"},
    "pilots": {"pilots.view": "yes", "pilots.contacts": "yes", "pilots.edit": "all", "pilots.manage": "yes",
               "certifications.view": "yes", "certifications.manage": "yes", "requirements.view": "yes",
               "requirements.manage": "yes", "requirements.excuse": "yes"},
    "maintenance": {"maintenance.view": "yes", "maintenance.create": "yes", "maintenance.edit": "all",
                    "schedules.complete": "yes", "schedules.manage": "yes"},
    "operations": {"calendar.view": "yes", "calendar.create": "yes", "calendar.edit": "all",
                   "checklists.view": "yes", "checklists.complete": "yes", "checklists.manage": "yes",
                   "incidents.view": "yes", "incidents.create": "yes", "incidents.edit": "all",
                   "incidents.resolve": "yes", "incidents.delete": "yes", "alerts.view": "yes",
                   "alerts.dismiss": "yes"},
    "documents": {"files.view": "yes", "files.upload": "all", "files.edit": "all", "files.custody": "yes",
                  "folders.manage": "yes"},
    "reports": {"reports.generate": "yes", "reports.export": "yes"},
    "audit": {"audit.view": "yes"},
}
READ_KEYS = {key for keys in AREA_KEYS.values() for key in keys
             if key.endswith(".view")} | {"pilots.contacts", "reports.export"}


def legacy_permissions(read_only, scopes) -> dict:
    """A 4.0.0 key's read-only switch and areas JSON as a permissions object."""
    if not scopes:
        # 4.0.0: no areas meant all of them, except the audit log.
        areas = [area for area in AREA_KEYS if area != "audit"]
    else:
        try:
            areas = json.loads(scopes)
        except ValueError:
            areas = []
        if not isinstance(areas, list):
            areas = []
    values = {}
    for area in areas:
        for key, value in AREA_KEYS.get(area, {}).items():
            if not read_only or key in READ_KEYS:
                values[key] = value
    return values


def upgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("api_tokens") as batch:
        batch.add_column(sa.Column("permissions", sa.Text(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("sensitive", sa.Text(), nullable=False, server_default="{}"))
    for token_id, read_only, scopes in bind.execute(
            sa.text("SELECT id, read_only, scopes FROM api_tokens")).fetchall():
        bind.execute(sa.text("UPDATE api_tokens SET permissions = :p WHERE id = :id"),
                     {"p": json.dumps(legacy_permissions(bool(read_only), scopes)), "id": token_id})
    with op.batch_alter_table("api_tokens") as batch:
        batch.drop_column("read_only")
        batch.drop_column("scopes")


def downgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("api_tokens") as batch:
        batch.add_column(sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("scopes", sa.Text(), nullable=True))
    for token_id, permissions in bind.execute(sa.text("SELECT id, permissions FROM api_tokens")).fetchall():
        try:
            held = json.loads(permissions or "{}")
        except ValueError:
            held = {}
        held = {k: v for k, v in held.items() if v not in ("no", "none")} if isinstance(held, dict) else {}
        areas = [area for area, keys in AREA_KEYS.items() if keys.keys() & held.keys()]
        read_only = not any(key not in READ_KEYS for key in held)
        bind.execute(sa.text("UPDATE api_tokens SET read_only = :r, scopes = :s WHERE id = :id"),
                     {"r": read_only, "s": json.dumps(areas), "id": token_id})
    with op.batch_alter_table("api_tokens") as batch:
        batch.drop_column("permissions")
        batch.drop_column("sensitive")
