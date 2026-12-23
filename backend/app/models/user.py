from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Index, String, ForeignKey, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import UTCDateTime


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # "admin", "supervisor", "pilot", or "viewer"
    is_active: Mapped[bool] = mapped_column(default=True)
    theme: Mapped[str] = mapped_column(String(30), default="sandstone")
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pilot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pilots.id"), nullable=True)
    # Carried in every login token. Bumping it (password change or reset, role
    # change, deactivation, logout) invalidates every token issued before.
    token_version: Mapped[int] = mapped_column(default=0, server_default="0")
    # Set when a link or sign-in code sent to the address was used. Digests,
    # requirement emails and password reset links go only to a confirmed address.
    email_confirmed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    last_sign_in_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    # When the password was last set; a reset after a dormant lock counts as use.
    password_set_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    # Set when the account is locked for not being used (lock_reason "inactivity").
    # A password reset clears it.
    locked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    lock_reason: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Set when the account reaches its failed-password limit: from then on the
    # right password needs the emailed code, whatever the role or device, until
    # a sign-in completes or the password is set again.
    code_forced_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), onupdate=func.now())
    # The user's own dashboard and analytics arrangement; NULL = use the default.
    dashboard_layout: Mapped[Optional[dict | list]] = mapped_column(JSON, nullable=True)
    analytics_layout: Mapped[Optional[dict | list]] = mapped_column(JSON, nullable=True)

    pilot = relationship("Pilot", back_populates="user", foreign_keys=[pilot_id])


# One account per address, compared without case; a blank address is none
# (migration 0025).
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def email_key(email: str | None) -> str:
    """An address as the unique index compares it: SQLite's lower() folds only
    A to Z, so every check in Python folds the same letters and no others."""
    return (email or "").strip().translate(_ASCII_LOWER)


Index("ux_users_email", func.lower(User.email), unique=True,
      sqlite_where=text("email IS NOT NULL AND email <> ''"))
