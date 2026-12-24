"""unique user email

One account per email address, compared without case. A blank address is no
address. Sign-in codes and reset links go to the address, so two accounts on
one address could not be told apart.

The upgrade stops here when accounts already share an address. It names the
user ids (never the addresses). Migration 0024, already applied by then, stays
applied. docs/upgrading.md gives the recovery: downgrade to 0023, start the
older release, give each account its own address, and upgrade again.

Revision ID: 0025_unique_user_email
Revises: 0024_repair_id_counters
Create Date: 2026-12-23 09:30:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0025_unique_user_email'
down_revision: str | None = '0024_repair_id_counters'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HAS_ADDRESS = "email IS NOT NULL AND email <> ''"
SHARED = ("SELECT group_concat(id, ', ') FROM users WHERE " + HAS_ADDRESS + " "
          "GROUP BY lower(email) HAVING count(*) > 1 ORDER BY min(id)")


def upgrade() -> None:
    bind = op.get_bind()
    shared = [row[0] for row in bind.execute(sa.text(SHARED))]
    if shared:
        groups = "; ".join(f"users {ids}" for ids in shared)
        raise RuntimeError(
            "Some accounts share an email address. Accounts sharing one: "
            f"{groups}. See 'One account per email address' in docs/upgrading.md to recover.")
    op.create_index('ux_users_email', 'users', [sa.text('lower(email)')], unique=True,
                    sqlite_where=sa.text(HAS_ADDRESS))


def downgrade() -> None:
    op.drop_index('ux_users_email', table_name='users')
