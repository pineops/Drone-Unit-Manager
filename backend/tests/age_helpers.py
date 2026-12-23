"""Open an age-encrypted backup in a test, or seal one for a restore."""

import functools
import re
import shutil
import subprocess
import tempfile

from app.services.age_crypto import decrypt_to, encrypt_stream


def decrypt(content: bytes, secret_key: str) -> bytes:
    with tempfile.TemporaryFile() as out:
        decrypt_to(content, secret_key, out)
        out.seek(0)
        return out.read()


@functools.cache
def restore_keys() -> tuple[str, str]:
    """One age key pair, (public, secret), shared by every restore test."""
    keygen = shutil.which("age-keygen")
    assert keygen, "age-keygen is not installed; the backup tests need it (apt-get install age)"
    out = subprocess.run([keygen], capture_output=True, text=True, check=True).stdout
    public = re.search(r"^# public key: (age1\S+)$", out, re.M).group(1)
    secret = re.search(r"^(AGE-SECRET-KEY-1\S+)$", out, re.M).group(1)
    return public, secret


def sealed(archive: bytes) -> bytes:
    """A backup ZIP encrypted to restore_keys(), as the app writes one."""
    return b"".join(encrypt_stream(iter([archive]), restore_keys()[0]))


def restore_upload(archive: bytes, **form) -> dict:
    """The data= and files= of a restore request for a plain backup ZIP:
    the ZIP sealed with age, and its secret key in the form."""
    return {"data": {**form, "backup_secret_key": restore_keys()[1]},
            "files": {"file": ("b.zip.age", sealed(archive), "application/octet-stream")}}
