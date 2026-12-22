"""Backup encryption with age (https://age-encryption.org), through the age
command, which the image installs.

Backups are encrypted to an age public key set in Settings. The server never
holds the matching secret key: a restore is given it with the file, and it is
handed to age through a pipe, so it never touches the disk or a log. The public
key goes to age through a pipe too, as a recipients file, so no value from
Settings or a command line is ever one of age's arguments. The archive streams
through age, so memory stays flat however large it is.
"""

import os
import re
import shutil
import subprocess
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import cache

# The first line of every age file (the binary form, which age writes by default).
AGE_HEADER = b"age-encryption.org/v1\n"
_BECH32 = "[02-9ac-hj-np-z]"
_RECIPIENT = re.compile(rf"age1{_BECH32}{{58}}\Z")
_IDENTITY = re.compile(rf"AGE-SECRET-KEY-1{_BECH32.upper()}{{58}}\Z")
CHUNK = 1024 * 1024


class AgeError(Exception):
    """age refused or failed. The message is safe to show; age's own output is not kept."""


AGE_MISSING = "The age program is not installed on this server, so backups cannot be encrypted or opened."


@cache
def _age_path() -> str | None:
    return shutil.which("age")


def age_command() -> str:
    """The age program's absolute path, found once. Raises AgeError when it is missing."""
    path = _age_path()
    if not path:
        raise AgeError(AGE_MISSING)
    return path


# BIP-173 bech32, the encoding of age keys: its 6-character checksum catches any
# one mistyped character, which the shape alone lets through.
_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32_GENERATOR = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)


def _bech32_polymod(values: list[int]) -> int:
    chk = 1
    for value in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ value
        for i, gen in enumerate(_BECH32_GENERATOR):
            if (top >> i) & 1:
                chk ^= gen
    return chk


def bech32_checksum_ok(value: str) -> bool:
    """Whether value (one case throughout) carries a valid bech32 checksum.
    Length is not limited, as age does not limit it."""
    if value != value.lower() and value != value.upper():
        return False
    hrp, sep, data = value.lower().rpartition("1")
    if not sep or not hrp or len(data) < 6 or any(c not in _BECH32_CHARSET for c in data):
        return False
    expanded = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    return _bech32_polymod(expanded + [_BECH32_CHARSET.index(c) for c in data]) == 1


def valid_recipient(value: str) -> bool:
    """Whether value is an age public key: age1 and 58 characters, with a valid
    bech32 checksum."""
    return bool(_RECIPIENT.match(value or "")) and bech32_checksum_ok(value)


def valid_identity(value: str) -> bool:
    """Whether value is an age secret key (AGE-SECRET-KEY-1 and 58 characters)."""
    return bool(_IDENTITY.match(value or ""))


def is_age_file(head: bytes) -> bool:
    return head.startswith(AGE_HEADER)


@contextmanager
def _encrypt_command(recipient: str) -> Iterator[tuple[list[str], int]]:
    """The age command that encrypts to recipient, and the pipe it reads
    recipient from (its recipients file). Start age inside the block, passing
    the pipe (pass_fds); the parent's end is closed on leaving it."""
    if not valid_recipient(recipient):
        raise AgeError("The backup public key is not an age public key.")
    age = age_command()
    read_end, write_end = os.pipe()
    try:
        # A key is under 100 bytes, far below a pipe's buffer, so this cannot block.
        os.write(write_end, recipient.encode("ascii") + b"\n")
    except BaseException:
        os.close(read_end)
        raise
    finally:
        os.close(write_end)
    try:
        yield [age, "--encrypt", "--recipients-file", f"/dev/fd/{read_end}"], read_end
    finally:
        os.close(read_end)


@contextmanager
def encrypting_to(recipient: str, out):
    """Yield a writable stream; what is written lands in ``out`` (a real file)
    encrypted to recipient. Raises AgeError if age fails."""
    with _encrypt_command(recipient) as (command, recipients_fd):
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out,
                                stderr=subprocess.DEVNULL, pass_fds=(recipients_fd,))
    try:
        yield proc.stdin
        proc.stdin.close()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    if proc.wait() != 0:
        raise AgeError("age could not encrypt the backup.")


def encrypt_stream(chunks: Iterable[bytes], recipient: str) -> Iterator[bytes]:
    """Yield ``chunks`` encrypted to recipient, as they are produced.

    A thread feeds age while this generator reads what age writes, so neither
    side waits on the other. If the consumer stops early, age is stopped and
    the source is closed; if the source fails, the stream ends with an error
    rather than as if it were complete.
    """
    with _encrypt_command(recipient) as (command, recipients_fd):
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, pass_fds=(recipients_fd,))
    failure: list[Exception] = []

    def feed():
        try:
            for chunk in chunks:
                proc.stdin.write(chunk)
            proc.stdin.close()
        except Exception as exc:  # a build error, or a broken pipe after a stop
            failure.append(exc)
            proc.kill()
        except BaseException:
            proc.kill()
            raise
        finally:
            close = getattr(chunks, "close", None)
            if close:
                close()

    feeder = threading.Thread(target=feed, name="backup-encrypt", daemon=True)
    feeder.start()
    try:
        while data := proc.stdout.read1(CHUNK):
            yield data
        feeder.join()
        if failure:
            raise AgeError("The backup could not be built.") from failure[0]
        if proc.wait() != 0:
            raise AgeError("age could not encrypt the backup.")
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        feeder.join(timeout=10)
        proc.stdout.close()


def decrypt_to(content: bytes, identity: str, out) -> None:
    """Decrypt an age file into ``out`` (a real file) with the secret key
    ``identity``. The key goes to age through a pipe and is never written to
    disk. Raises AgeError when the key is malformed or does not open the file."""
    if not valid_identity(identity):
        raise AgeError("The backup secret key is not an age secret key (AGE-SECRET-KEY-1...).")
    age = age_command()
    read_end, write_end = os.pipe()
    try:
        # A key is under 100 bytes, far below a pipe's buffer, so this cannot block.
        os.write(write_end, identity.encode("ascii") + b"\n")
        os.close(write_end)
        write_end = None
        result = subprocess.run([age, "--decrypt", "--identity", f"/dev/fd/{read_end}"], input=content,
                                stdout=out, stderr=subprocess.DEVNULL, pass_fds=(read_end,), check=False)
    finally:
        os.close(read_end)
        if write_end is not None:
            os.close(write_end)
    if result.returncode != 0:
        raise AgeError("The backup secret key does not open this backup, or the file is damaged.")
