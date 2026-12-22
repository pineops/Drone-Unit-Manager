"""sign-in codes, limits, password reset and dormant lock

Adds to users: email_confirmed_at, last_sign_in_at, password_set_at, locked_at
and lock_reason; to notification_preferences: email_override_confirmed_at.
Creates auth_throttle, ip_blocks, trusted_addresses, email_codes,
trusted_devices, email_changes, password_resets, sign_in_links and
rate_limits.

Existing email addresses start unconfirmed: each is confirmed by the first
sign-in code sent to it, or by a confirmation link. Every existing account's
last sign-in is set to the time of the upgrade, so the dormant lock counts
from the upgrade and nobody is locked by it on the first day.

The downgrade drops the new tables and columns. Pending codes, reset links,
trusted devices, address blocks, trusted addresses and every confirmation are
lost; the older release has none of them.

Revision ID: 0020_sign_in
Revises: 0019_sessions
Create Date: 2026-12-22 12:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020_sign_in'
down_revision: str | None = '0019_sessions'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_FK = 'users.id'
NEW_USER_COLUMNS = ('email_confirmed_at', 'last_sign_in_at', 'password_set_at', 'locked_at')
TOKEN_TABLES = ('trusted_devices', 'password_resets', 'sign_in_links')


def _token_table(name: str) -> None:
    """A table of hashed one-time values, each for one user, with an expiry."""
    op.create_table(name,
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], [USER_FK], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash'),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f(f'ix_{name}_user_id'), name, ['user_id'], unique=False)


def upgrade() -> None:
    for column in NEW_USER_COLUMNS:
        op.add_column('users', sa.Column(column, sa.DateTime(), nullable=True))
    op.add_column('users', sa.Column('lock_reason', sa.String(length=20), nullable=True))
    op.add_column('notification_preferences',
                  sa.Column('email_override_confirmed_at', sa.DateTime(), nullable=True))
    # Naive UTC in SQLAlchemy's SQLite text form, as the UTCDateTime columns store it.
    upgraded_at = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f')
    op.get_bind().execute(sa.text('UPDATE users SET last_sign_in_at = :at'), {'at': upgraded_at})

    op.create_table('auth_throttle',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('key', sa.String(length=255), nullable=False),
    sa.Column('at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sqlite_autoincrement=True,
    )
    op.create_index('ix_auth_throttle_kind_key_at', 'auth_throttle', ['kind', 'key', 'at'], unique=False)
    op.create_index(op.f('ix_auth_throttle_at'), 'auth_throttle', ['at'], unique=False)

    op.create_table('ip_blocks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('address', sa.String(length=64), nullable=False),
    sa.Column('level', sa.Integer(), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('blocked_until', sa.DateTime(), nullable=False),
    sa.Column('lifted_at', sa.DateTime(), nullable=True),
    sa.Column('lifted_by_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['lifted_by_id'], [USER_FK], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f('ix_ip_blocks_address'), 'ip_blocks', ['address'], unique=False)

    op.create_table('trusted_addresses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('network', sa.String(length=64), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], [USER_FK], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('network'),
    sqlite_autoincrement=True,
    )

    op.create_table('email_codes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('challenge_hash', sa.String(length=64), nullable=False),
    sa.Column('code_hash', sa.String(length=64), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], [USER_FK], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('challenge_hash'),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f('ix_email_codes_user_id'), 'email_codes', ['user_id'], unique=False)

    op.create_table('email_changes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('purpose', sa.String(length=10), nullable=False),
    sa.Column('new_email', sa.String(length=255), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], [USER_FK], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash'),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f('ix_email_changes_user_id'), 'email_changes', ['user_id'], unique=False)

    for name in TOKEN_TABLES:
        _token_table(name)

    op.create_table('rate_limits',
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('window_start', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('key'),
    )


def downgrade() -> None:
    op.drop_table('rate_limits')
    for name in reversed(TOKEN_TABLES):
        op.drop_index(op.f(f'ix_{name}_user_id'), table_name=name)
        op.drop_table(name)
    op.drop_index(op.f('ix_email_changes_user_id'), table_name='email_changes')
    op.drop_table('email_changes')
    op.drop_index(op.f('ix_email_codes_user_id'), table_name='email_codes')
    op.drop_table('email_codes')
    op.drop_table('trusted_addresses')
    op.drop_index(op.f('ix_ip_blocks_address'), table_name='ip_blocks')
    op.drop_table('ip_blocks')
    op.drop_index(op.f('ix_auth_throttle_at'), table_name='auth_throttle')
    op.drop_index('ix_auth_throttle_kind_key_at', table_name='auth_throttle')
    op.drop_table('auth_throttle')
    op.drop_column('notification_preferences', 'email_override_confirmed_at')
    op.drop_column('users', 'lock_reason')
    for column in reversed(NEW_USER_COLUMNS):
        op.drop_column('users', column)
