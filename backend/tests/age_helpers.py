"""Open an age-encrypted backup in a test."""

import tempfile

from app.services.age_crypto import decrypt_to


def decrypt(content: bytes, secret_key: str) -> bytes:
    with tempfile.TemporaryFile() as out:
        decrypt_to(content, secret_key, out)
        out.seek(0)
        return out.read()
