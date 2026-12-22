"""server-side sessions

Adds sessions: one row per signed-in browser, keyed by the SHA-256 of the
random value in its cookie, with the user, when it started, when it was last
used, when it ends, whether the device is trusted and a short browser label.
Login tokens are no longer issued or accepted, so everyone signs in again
after the upgrade. API tokens are unchanged.

users.token_version stays for one release and is dropped in a later revision.

The downgrade drops the table and every session with it, and adds one to
every users.token_version, so no login token issued before the upgrade is
accepted again (it may still be within its lifetime, and a password changed
since then did not touch the version). Everyone signs in again after a
downgrade too. API tokens do not carry the version and are unchanged.

Revision ID: 0019_sessions
Revises: 0018_rolling_requirements
Create Date: 2026-12-21 12:00:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0019_sessions'
down_revision: str | None = '0018_rolling_requirements'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.Column('trusted', sa.Boolean(), nullable=False),
    sa.Column('label', sa.String(length=100), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash'),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_index(op.f('ix_sessions_expires_at'), 'sessions', ['expires_at'], unique=False)


def downgrade() -> None:
    op.execute("UPDATE users SET token_version = COALESCE(token_version, 0) + 1")
    op.drop_index(op.f('ix_sessions_expires_at'), table_name='sessions')
    op.drop_index(op.f('ix_sessions_user_id'), table_name='sessions')
    op.drop_table('sessions')
