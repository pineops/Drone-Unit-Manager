"""encrypt secret settings

Encrypts the secret settings (smtp_password, skydio_api_token,
skydio_token_id) still stored as plain text, with AES-256-GCM under
SECRETS_KEY and the setting's name as additional data
(app.services.secrets). A value the key already opens is left as it is, so
running it twice changes nothing. Anything else is plain text from the older
release, even one that starts with the encrypted mark "v2." (an SMTP password
can), and is encrypted. Needs SECRETS_KEY, which the app checks
before it migrates.

The downgrade decrypts them back to plain text with the same key, so the
older release reads them as before. A value the key does not open stops the
downgrade with its setting named. The app cannot save it at this point (the
0022 downgrade before this one leaves it unable to write its audit log), so
the way out is `alembic upgrade head`, entering the setting again in the app,
and starting the rollback again (ROLLBACK.md).

Revision ID: 0021_encrypt_secret_settings
Revises: 0020_sign_in
Create Date: 2026-12-22 18:00:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0021_encrypt_secret_settings'
down_revision: str | None = '0020_sign_in'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The secret settings at this revision. A later secret setting is encrypted
# when it is saved, so it needs no step here.
SECRET_SETTINGS = ('smtp_password', 'skydio_api_token', 'skydio_token_id')

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.Text))


def _rows(conn):
    return conn.execute(sa.select(settings_table.c.key, settings_table.c.value)
                        .where(settings_table.c.key.in_(SECRET_SETTINGS))).all()


def _set(conn, key: str, value: str) -> None:
    conn.execute(settings_table.update().where(settings_table.c.key == key).values(value=value))


def _opens(secrets, value: str, key: str) -> bool:
    """Whether SECRETS_KEY opens value as this setting, so it is already encrypted."""
    try:
        secrets.decrypt(value, key)
        return True
    except secrets.SecretUnreadable:
        return False


def upgrade() -> None:
    from app.services import secrets
    conn = op.get_bind()
    for key, value in _rows(conn):
        if value and not _opens(secrets, value, key):
            _set(conn, key, secrets.encrypt(value, key))


def downgrade() -> None:
    from app.services import secrets
    conn = op.get_bind()
    for key, value in _rows(conn):
        if not secrets.is_encrypted(value):
            continue
        try:
            plain = secrets.decrypt(value, key)
        except secrets.SecretUnreadable:
            raise RuntimeError(f"SECRETS_KEY does not open the setting {key}. Run alembic upgrade head, enter "
                               "the setting again in the app, then start the rollback again (ROLLBACK.md).") from None
        _set(conn, key, plain)
