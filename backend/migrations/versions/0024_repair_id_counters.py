"""repair id counters

The vehicles and users id counters could have dropped below ids already handed
out (a table rebuild restarts the counter at the highest id left, so a record
deleted for good before it frees its id). A new record could then take the id
of a deleted one, and old audit entries naming that id would point at it.

This raises each counter to the highest id the install has ever seen: the
counter itself, the table's rows, and the audit log's references (the record
an entry is about and, for users, who made it). It only ever raises a counter.
The downgrade changes nothing: a higher counter is right for every release.

Revision ID: 0024_repair_id_counters
Revises: 0023_flight_soft_delete
Create Date: 2026-12-23 09:00:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0024_repair_id_counters'
down_revision: str | None = '0023_flight_soft_delete'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Fixed statements only. Each yields the highest id the table has handed out.
HIGHEST = {
    'vehicles': (
        "SELECT max(coalesce((SELECT max(seq) FROM sqlite_sequence WHERE name = 'vehicles'), 0), "
        "coalesce((SELECT max(id) FROM vehicles), 0), "
        "coalesce((SELECT max(entity_id) FROM audit_logs WHERE entity_type = 'vehicle'), 0))"
    ),
    'users': (
        "SELECT max(coalesce((SELECT max(seq) FROM sqlite_sequence WHERE name = 'users'), 0), "
        "coalesce((SELECT max(id) FROM users), 0), "
        "coalesce((SELECT max(entity_id) FROM audit_logs WHERE entity_type = 'user'), 0), "
        "coalesce((SELECT max(user_id) FROM audit_logs), 0))"
    ),
}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        return
    for table, highest_sql in HIGHEST.items():
        seq = int(bind.execute(sa.text(highest_sql)).scalar() or 0)
        if seq == 0:
            continue
        params = {"t": table, "s": seq}
        if bind.execute(sa.text("UPDATE sqlite_sequence SET seq = max(seq, :s) WHERE name = :t"),
                        params).rowcount == 0:
            bind.execute(sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES (:t, :s)"), params)


def downgrade() -> None:
    pass
