import re
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints, field_validator

# Conservative email shape check. EmailStr is intentionally NOT used here
# because the email-validator package is not installed.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+\Z")


def _validate_optional_email(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return value
    if not _EMAIL_RE.match(value):
        raise ValueError("invalid email address")
    return value


def _validate_required_email(value: str) -> str:
    """Trimmed and required: sign-in codes and reset links go to it."""
    value = value.strip()
    if not value:
        raise ValueError("an email address is required: sign-in codes go to it")
    return _validate_optional_email(value)


def _validate_username(value: str) -> str:
    """No @: sign-in reads text with an @ as an email address, so a username
    with one could never sign in by name."""
    if "@" in value:
        raise ValueError("cannot contain @, since sign-in reads text with @ as an email address")
    return value


def _validate_display_name(value: Optional[str]) -> Optional[str]:
    """Trimmed; a blank name would show as nothing in lists and the audit log."""
    if value is None:
        return value
    value = value.strip()
    if not value:
        raise ValueError("display name is required")
    return value


# The roles the permission checks recognize. Anything else would create an
# account that silently matches no check.
Role = Literal["admin", "supervisor", "pilot", "viewer"]

# The theme ids the app offers (frontend ThemeContext THEMES).
Theme = Literal["sandstone", "white-sandstone", "carbon-amber"]


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=255)
    display_name: str = Field(max_length=255)
    role: Role = "viewer"
    pilot_id: Optional[int] = None
    email: str = Field(max_length=255)

    _validate_username = field_validator("username")(_validate_username)
    _validate_email = field_validator("email")(_validate_required_email)
    _validate_name = field_validator("display_name")(_validate_display_name)


class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=255)
    role: Optional[Role] = None
    is_active: Optional[bool] = None
    theme: Optional[Theme] = None
    pilot_id: Optional[int] = None
    email: Optional[str] = Field(default=None, max_length=255)

    _validate_email = field_validator("email")(_validate_optional_email)
    _validate_name = field_validator("display_name")(_validate_display_name)


# A dashboard or analytics tile id, as the frontend names its tiles.
TileId = Annotated[str, StringConstraints(min_length=1, max_length=50, pattern=r"^[a-z0-9-]+$")]


def _unique_ids(ids: list[str]) -> list[str]:
    if len(set(ids)) != len(ids):
        raise ValueError("tile ids must not repeat")
    return ids


class Layout(BaseModel):
    """A tile arrangement: tile ids in display order, and the ids switched off."""
    order: list[TileId] = Field(max_length=50)
    hidden: list[TileId] = Field(max_length=50)

    model_config = {"extra": "forbid"}

    _check_unique = field_validator("order", "hidden")(_unique_ids)


class ProfileUpdate(UserUpdate):
    """What a user may change on their own account. The layouts are only
    accepted here, so no one can arrange another user's pages."""
    dashboard_layout: Optional[Layout] = None
    analytics_layout: Optional[Layout] = None
    # Needed with a new email address: the address receives sign-in codes and
    # reset links, so changing it is as strong as changing the password.
    current_password: Optional[str] = Field(default=None, max_length=255)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=255)
    new_password: str = Field(min_length=8, max_length=255)


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=255)


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    theme: str
    pilot_id: Optional[int] = None
    email: Optional[str] = None
    # Set once a link or sign-in code sent to the address was used.
    email_confirmed_at: Optional[datetime] = None
    # A new address waiting for its confirmation link (filled in where it matters).
    pending_email: Optional[str] = None
    last_sign_in_at: Optional[datetime] = None
    # Set while the account is locked for not being used; a password reset clears it.
    locked_at: Optional[datetime] = None
    created_at: datetime
    dashboard_layout: Optional[dict] = None
    analytics_layout: Optional[dict] = None
    # Resolved values, filled in on the signed-in user's own responses only.
    permissions: dict[str, str] = Field(default_factory=dict)

    model_config = {"from_attributes": True}


class SetupRequest(BaseModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=255)
    display_name: str = Field(default="", max_length=255)
    org_name: str = Field(default="", max_length=255)
    email: str = Field(default="", max_length=255)
    timezone: str = Field(default="America/Chicago", max_length=64)

    _validate_username = field_validator("username")(_validate_username)
    _validate_email = field_validator("email")(_validate_optional_email)


class LoginRequest(BaseModel):
    username: str = Field(max_length=150)
    password: str = Field(max_length=255)


class LoginResponse(BaseModel):
    """"signed_in" with the user, or "code_sent" when the emailed code is next."""
    status: Literal["signed_in", "code_sent"] = "signed_in"
    user: Optional[UserOut] = None


class CodeRequest(BaseModel):
    code: str = Field(max_length=20)
    trust_device: bool = False


class ForgotPasswordRequest(BaseModel):
    """A username or an email address."""
    identifier: str = Field(max_length=320)


class ResetPasswordRequest(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(min_length=8, max_length=255)


class TokenRequest(BaseModel):
    token: str = Field(max_length=200)


class EmailChangeRequest(BaseModel):
    email: str = Field(max_length=255)
    # Needed for an address other than the current one (see ProfileUpdate).
    current_password: Optional[str] = Field(default=None, max_length=255)

    _validate_email = field_validator("email")(_validate_optional_email)
