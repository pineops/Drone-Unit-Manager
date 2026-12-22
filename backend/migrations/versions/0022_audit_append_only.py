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


def upgrade() -> None:
    with op.batch_alter_table(TABLE, schema=None) as batch_op:
        batch_op.add_column(sa.Column('sealed', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_index(INDEX, TABLE, ['id'], unique=False, sqlite_where=sa.text('sealed = 0'))
    for _name, sql in TRIGGERS:
        op.execute(sql)


def downgrade() -> None:
    for sql in DROP_TRIGGERS:
        op.execute(sql)
    op.drop_index(INDEX, table_name=TABLE)
    with op.batch_alter_table(TABLE, schema=None) as batch_op:
        batch_op.drop_column('sealed')
