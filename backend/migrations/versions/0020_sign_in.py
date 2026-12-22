"""sign-in codes, limits, password reset and dormant lock

Adds to users: email_confirmed_at, last_sign_in_at, password_set_at,
locked_at, code_forced_at and lock_reason; to notification_preferences:
email_override_confirmed_at. Creates auth_throttle, ip_blocks,
trusted_addresses, email_codes, trusted_devices, email_changes,
password_resets, sign_in_links and rate_limits.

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

USERS = 'users'
USER_FK = 'users.id'
ID = 'id'
USER_ID = 'user_id'
NEW_USER_COLUMNS = ('email_confirmed_at', 'last_sign_in_at', 'password_set_at', 'locked_at', 'code_forced_at')
TOKEN_TABLES = ('trusted_devices', 'password_resets', 'sign_in_links')
USER_TABLES = ('email_codes', 'email_changes') + TOKEN_TABLES


def _id() -> sa.Column:
    return sa.Column(ID, sa.Integer(), nullable=False)


def _when(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(), nullable=nullable)


def _hash(name: str = 'token_hash') -> sa.Column:
    return sa.Column(name, sa.String(length=64), nullable=False)


def _user_table(name: str, *columns, unique: str = 'token_hash') -> None:
    """A table of rows that each belong to one user (removed with the user) and
    end at expires_at, with one unique hashed value."""
    op.create_table(name,
    _id(),
    sa.Column(USER_ID, sa.Integer(), nullable=False),
    *columns,
    _when('created_at'),
    _when('expires_at'),
    sa.ForeignKeyConstraint([USER_ID], [USER_FK], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint(ID),
    sa.UniqueConstraint(unique),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f(f'ix_{name}_{USER_ID}'), name, [USER_ID], unique=False)


def upgrade() -> None:
    for column in NEW_USER_COLUMNS:
        op.add_column(USERS, _when(column, nullable=True))
    op.add_column(USERS, sa.Column('lock_reason', sa.String(length=20), nullable=True))
    op.add_column('notification_preferences', _when('email_override_confirmed_at', nullable=True))
    # Naive UTC in SQLAlchemy's SQLite text form, as the UTCDateTime columns store it.
    upgraded_at = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f')
    op.get_bind().execute(sa.text('UPDATE users SET last_sign_in_at = :at'), {'at': upgraded_at})

    op.create_table('auth_throttle',
    _id(),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('key', sa.String(length=255), nullable=False),
    _when('at'),
    sa.PrimaryKeyConstraint(ID),
    sqlite_autoincrement=True,
    )
    op.create_index('ix_auth_throttle_kind_key_at', 'auth_throttle', ['kind', 'key', 'at'], unique=False)
    op.create_index(op.f('ix_auth_throttle_at'), 'auth_throttle', ['at'], unique=False)

    op.create_table('ip_blocks',
    _id(),
    sa.Column('address', sa.String(length=64), nullable=False),
    sa.Column('level', sa.Integer(), nullable=False),
    _when('started_at'),
    _when('blocked_until'),
    _when('lifted_at', nullable=True),
    sa.Column('lifted_by_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['lifted_by_id'], [USER_FK], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint(ID),
    sqlite_autoincrement=True,
    )
    op.create_index(op.f('ix_ip_blocks_address'), 'ip_blocks', ['address'], unique=False)

    op.create_table('trusted_addresses',
    _id(),
    sa.Column('network', sa.String(length=64), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    _when('created_at'),
    sa.ForeignKeyConstraint(['created_by_id'], [USER_FK], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint(ID),
    sa.UniqueConstraint('network'),
    sqlite_autoincrement=True,
    )

    _user_table('email_codes',
                _hash('challenge_hash'), _hash('code_hash'),
                sa.Column('email', sa.String(length=255), nullable=False),
                sa.Column('attempts', sa.Integer(), nullable=False),
                unique='challenge_hash')
    _user_table('email_changes',
                sa.Column('purpose', sa.String(length=10), nullable=False),
                sa.Column('new_email', sa.String(length=255), nullable=False),
                _hash())
    for name in TOKEN_TABLES:
        _user_table(name, _hash())

    op.create_table('rate_limits',
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    _when('window_start'),
    sa.PrimaryKeyConstraint('key'),
    )


def downgrade() -> None:
    op.drop_table('rate_limits')
    for name in reversed(USER_TABLES):
        op.drop_index(op.f(f'ix_{name}_{USER_ID}'), table_name=name)
        op.drop_table(name)
    op.drop_table('trusted_addresses')
    op.drop_index(op.f('ix_ip_blocks_address'), table_name='ip_blocks')
    op.drop_table('ip_blocks')
    op.drop_index(op.f('ix_auth_throttle_at'), table_name='auth_throttle')
    op.drop_index('ix_auth_throttle_kind_key_at', table_name='auth_throttle')
    op.drop_table('auth_throttle')
    op.drop_column('notification_preferences', 'email_override_confirmed_at')
    op.drop_column(USERS, 'lock_reason')
    for column in reversed(NEW_USER_COLUMNS):
        op.drop_column(USERS, column)
