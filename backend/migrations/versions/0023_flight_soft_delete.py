"""flight soft delete

Flights gain deleted_at and deleted_by_id. A delete now hides the flight and
keeps it, its telemetry, and its photo, media and incident links; it can be
restored, and only an admin purge removes it for good. Every existing flight
is live.

The downgrade drops both columns. Run it only after purging or restoring every
deleted flight: the older release does not know the columns, so a flight still
marked deleted would come back as live (see ROLLBACK.md).

Revision ID: 0023_flight_soft_delete
Revises: 0022_audit_append_only
Create Date: 2026-12-22 22:00:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0023_flight_soft_delete'
down_revision: str | None = '0022_audit_append_only'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Adding a foreign key rebuilds the table on SQLite; keep its AUTOINCREMENT (0014)
# and the ids it has handed out.
KEEP_AUTOINCREMENT = {'sqlite_autoincrement': True}


def _sequence(table: str) -> int | None:
    """The highest id AUTOINCREMENT has handed out for table (SQLite)."""
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        return None
    return bind.execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = :t"), {"t": table}).scalar()


def _keep_sequence(table: str, seq: int | None) -> None:
    """A rebuild copies the rows, so the sequence restarts at the highest id
    left: an id purged before the rebuild would be handed out again. Put back
    at least the value it had."""
    if seq is None:
        return
    bind = op.get_bind()
    params = {"t": table, "s": seq}
    if bind.execute(sa.text("UPDATE sqlite_sequence SET seq = max(seq, :s) WHERE name = :t"), params).rowcount == 0:
        bind.execute(sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES (:t, :s)"), params)


def upgrade() -> None:
    seq = _sequence('flights')
    with op.batch_alter_table('flights', schema=None, table_kwargs=KEEP_AUTOINCREMENT) as batch_op:
        batch_op.add_column(sa.Column('deleted_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('deleted_by_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_flights_deleted_by_id_users', 'users', ['deleted_by_id'], ['id'])
        batch_op.create_index('ix_flights_deleted_at', ['deleted_at'], unique=False)
    _keep_sequence('flights', seq)


def downgrade() -> None:
    seq = _sequence('flights')
    with op.batch_alter_table('flights', schema=None, table_kwargs=KEEP_AUTOINCREMENT) as batch_op:
        batch_op.drop_index('ix_flights_deleted_at')
        batch_op.drop_constraint('fk_flights_deleted_by_id_users', type_='foreignkey')
        batch_op.drop_column('deleted_by_id')
        batch_op.drop_column('deleted_at')
    _keep_sequence('flights', seq)
