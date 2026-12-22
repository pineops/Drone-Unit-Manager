"""Random one-time values (link tokens, cookie values) and how they are stored.

Only the SHA-256 of a value is kept, so a copy of the database cannot be used
to follow a link or pass as a trusted browser.
"""

import hashlib
import secrets

# A value longer than this is not one the server issued; it is refused before
# it is hashed.
MAX_TOKEN_LENGTH = 128


def new_token() -> str:
    """A random 256-bit value, URL-safe."""
    return secrets.token_urlsafe(32)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def usable(raw: str | None) -> bool:
    """Whether ``raw`` could be a value the server issued."""
    return bool(raw) and len(raw) <= MAX_TOKEN_LENGTH


def use_up(db, model, row) -> bool:
    """Delete a one-time row in one statement. False when another request
    already used it: of two requests at once, only one deletes it."""
    return db.query(model).filter(model.id == row.id).delete(synchronize_session=False) == 1
