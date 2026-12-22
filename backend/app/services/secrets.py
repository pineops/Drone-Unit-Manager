# Ported from pineops/signal90 src/lib/crypto/secrets.ts at a4c206d (same "v2." format and purpose binding).
"""Secret settings, encrypted at rest under SECRETS_KEY.

A value is AES-256-GCM with the setting's name as additional data, written as
"v2." and base64 of iv (12 bytes) + auth tag (16 bytes) + ciphertext. A value
copied into another setting does not decrypt there. DUM never had an earlier
encrypted format, so a value without the mark is plain text from before the
upgrade (or from an older backup). It reads as itself, as Signal 90 reads its
unmarked values, and encrypt_plain_settings encrypts it at the upgrade and
after a restore.
"""

import base64
import logging
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import SECRET_KEYS
from app.models.setting import Setting

logger = logging.getLogger(__name__)

V2 = "v2."
IV_BYTES = 12
TAG_BYTES = 16


class SecretUnreadable(ValueError):
    """A stored value that SECRETS_KEY does not open for its setting."""


def is_encrypted(value: str | None) -> bool:
    """Whether a stored value is in the encrypted format."""
    return bool(value) and value.startswith(V2)


def encrypt_with(key: bytes, plain: str, purpose: str) -> str:
    iv = os.urandom(IV_BYTES)
    sealed = AESGCM(key).encrypt(iv, plain.encode("utf-8"), purpose.encode("utf-8"))
    # cryptography appends the tag; the stored layout puts it after the iv.
    body, tag = sealed[:-TAG_BYTES], sealed[-TAG_BYTES:]
    return V2 + base64.b64encode(iv + tag + body).decode("ascii")


def decrypt_with(key: bytes, enc: str, purpose: str) -> str:
    if not is_encrypted(enc):
        raise SecretUnreadable("not an encrypted value")
    try:
        buf = base64.b64decode(enc[len(V2):], validate=True)
    except ValueError:
        raise SecretUnreadable("malformed encrypted value") from None
    if len(buf) < IV_BYTES + TAG_BYTES:
        raise SecretUnreadable("malformed encrypted value")
    iv, tag, body = buf[:IV_BYTES], buf[IV_BYTES:IV_BYTES + TAG_BYTES], buf[IV_BYTES + TAG_BYTES:]
    try:
        return AESGCM(key).decrypt(iv, body + tag, purpose.encode("utf-8")).decode("utf-8")
    except InvalidTag:
        raise SecretUnreadable("the key does not open this value") from None


def encrypt(plain: str, purpose: str) -> str:
    return encrypt_with(settings.secrets_key(), plain, purpose)


def decrypt(enc: str, purpose: str) -> str:
    return decrypt_with(settings.secrets_key(), enc, purpose)


def stored_value(key: str, value: str) -> str:
    """What to store for a setting: secret settings encrypted, empty kept empty."""
    return encrypt(value, key) if key in SECRET_KEYS and value else value


def read_secret(db: Session, key: str) -> str:
    """A secret setting in plain text, or "" when it is not set or cannot be
    read. An unreadable value is logged by name only and treated as not set,
    so a wrong key stops the integration instead of sending garbage."""
    row = db.query(Setting).filter(Setting.key == key).first()
    if row is None or not row.value:
        return ""
    if not is_encrypted(row.value):
        return row.value
    try:
        return decrypt(row.value, key)
    except SecretUnreadable:
        logger.warning("Secret setting %s cannot be read with SECRETS_KEY; enter it again in Settings", key)
        return ""


def unreadable_secrets(db: Session) -> list[str]:
    """Names of stored secret settings that SECRETS_KEY does not open."""
    key = settings.secrets_key()
    names = []
    for row in db.query(Setting).filter(Setting.key.in_(SECRET_KEYS)).all():
        if not is_encrypted(row.value):
            continue
        try:
            decrypt_with(key, row.value, row.key)
        except SecretUnreadable:
            names.append(row.key)
    return sorted(names)


def encrypt_plain_settings(db: Session) -> int:
    """Encrypt every secret setting still stored as plain text (from before the
    upgrade, or restored from an older backup). Does not commit. Returns how
    many were encrypted."""
    count = 0
    for row in db.query(Setting).filter(Setting.key.in_(SECRET_KEYS)).all():
        if row.value and not is_encrypted(row.value):
            row.value = encrypt(row.value, row.key)
            count += 1
    return count


def _under_new_key(value: str, purpose: str, old_key: bytes, new_key: bytes) -> str | None:
    """value encrypted under new_key, or None when new_key already opens it.
    Plain text (from before the upgrade) is encrypted. Raises SecretUnreadable
    when neither key opens it."""
    if not is_encrypted(value):
        return encrypt_with(new_key, value, purpose)
    try:
        decrypt_with(new_key, value, purpose)
        return None
    except SecretUnreadable:
        return encrypt_with(new_key, decrypt_with(old_key, value, purpose), purpose)


def rotate(db: Session, old_key: bytes, new_key: bytes) -> tuple[int, int, list[str]]:
    """Re-encrypt every secret setting under new_key, in one transaction.

    Safe to run again after an interruption: a value new_key already opens is
    left as it is. Returns (moved, already_new, failed names). When any value
    opens with neither key nothing is saved, and moved is 0.
    """
    moved, already, failed = 0, 0, []
    for row in db.query(Setting).filter(Setting.key.in_(SECRET_KEYS)).order_by(Setting.key).all():
        if not row.value:
            continue
        try:
            new_value = _under_new_key(row.value, row.key, old_key, new_key)
        except SecretUnreadable:
            failed.append(row.key)
            continue
        if new_value is None:
            already += 1
        else:
            row.value = new_value
            moved += 1
    if failed:
        db.rollback()
        moved = 0
    else:
        db.commit()
    return moved, already, failed
