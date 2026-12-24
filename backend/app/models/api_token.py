from datetime import datetime
from typing import Optional

from sqlalchemy import String, Text, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.types import UTCDateTime


class ApiToken(Base):
    """Long-lived API token for external integrations (e.g. Home Assistant).

    The raw token is shown once at creation and stored only as a SHA-256
    hash. A token acts as its creating user, never above that user's role:
    its own permissions (role grid keys and values) cap the owner's on every
    request. Sensitive areas are off unless the token names them, and the
    token API itself is closed to every token (see app.services.api_tokens).
    """

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(16))  # display hint only
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # JSON object of role grid key -> value. A key it does not name is off.
    permissions: Mapped[str] = mapped_column(Text, default="{}")
    # JSON object of sensitive area -> "view" or "manage". An area it does not name is off.
    sensitive: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    last_used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    # Empty means the token never expires.
    expires_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
