"""append-only audit log

Ported from pineops/signal90 src/db/migrations/0052_audit_append_only.sql at
a4c206d: there a revoked grant on PostgreSQL, here SQLite triggers.

Adds audit_logs.sealed (every existing entry starts sealed) with a partial
index on the open ones, and two triggers that refuse UPDATE and DELETE of a
sealed entry. The app writes an entry unsealed and seals it as its
transaction commits; a restore suspends the triggers inside its own
transaction.

The downgrade drops the triggers, the index and the column. The older
release then changes audit entries as it did before.

Revision ID: 0022_audit_append_only
Revises: 0021_encrypt_secret_settings
Create Date: 2026-12-22 18:30:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0022_audit_append_only'
down_revision: str | None = '0021_encrypt_secret_settings'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = 'audit_logs'
INDEX = 'ix_audit_logs_unsealed'
TRIGGERS = (
    ('audit_logs_no_update',
     "CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs WHEN OLD.sealed = 1 "
     "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"),
    ('audit_logs_no_delete',
     "CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs WHEN OLD.sealed = 1 "
     "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"),
)
DROP_TRIGGERS = (
    "DROP TRIGGER IF EXISTS audit_logs_no_update",
    "DROP TRIGGER IF EXISTS audit_logs_no_delete",
)

# Dropping (or, depending on the default, adding) a column rebuilds the table on
# SQLite; keep its AUTOINCREMENT (0014) and the ids it has handed out.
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
    seq = _sequence(TABLE)
    with op.batch_alter_table(TABLE, schema=None, table_kwargs=KEEP_AUTOINCREMENT) as batch_op:
        batch_op.add_column(sa.Column('sealed', sa.Boolean(), server_default=sa.true(), nullable=False))
    _keep_sequence(TABLE, seq)
    op.create_index(INDEX, TABLE, ['id'], unique=False, sqlite_where=sa.text('sealed = 0'))
    for _name, sql in TRIGGERS:
        op.execute(sql)


def downgrade() -> None:
    for sql in DROP_TRIGGERS:
        op.execute(sql)
    op.drop_index(INDEX, table_name=TABLE)
    seq = _sequence(TABLE)
    with op.batch_alter_table(TABLE, schema=None, table_kwargs=KEEP_AUTOINCREMENT) as batch_op:
        batch_op.drop_column('sealed')
    _keep_sequence(TABLE, seq)
