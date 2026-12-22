"""Application configuration loaded from environment variables and .env file."""

import base64
import binascii
import ipaddress
import os
import secrets
from pathlib import Path

from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings


def normalized_origin(value: str) -> str:
    """``value`` as a browser writes an origin: lower-case scheme and host, the
    port only when given, no trailing slash. Raises ValueError for anything
    that is not an http or https origin."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError as e:
        raise ValueError("PUBLIC_ORIGIN must look like https://dum.example.gov") from e
    if (parts.scheme.lower() not in ("http", "https") or not parts.hostname or parts.username
            or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("PUBLIC_ORIGIN must look like https://dum.example.gov, with no path")
    scheme, host = parts.scheme.lower(), parts.hostname.lower()
    # A browser writes an IPv6 address compressed and a Unicode name in its
    # ASCII (IDNA) form.
    try:
        host = ipaddress.ip_address(host).compressed
    except ValueError:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as e:
            raise ValueError("PUBLIC_ORIGIN has a host name that is not valid") from e
    if ":" in host:
        host = f"[{host}]"
    # A browser leaves the scheme's default port out of the Origin it sends.
    if port is None or (scheme, port) in (("http", 80), ("https", 443)):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


class Settings(BaseSettings):
    """Central configuration for the Drone Unit Manager backend.

    All fields can be overridden via environment variables or a .env file.
    Directories are created automatically on startup.
    """

    APP_NAME: str = "Drone Unit Manager"
    SECRET_KEY: str = ""  # Signing key (resolved in model_post_init); sessions do not use it
    DATABASE_URL: str = ""  # SQLite connection string (auto-generated if blank)
    TELEMETRY_DATABASE_URL: str = ""  # Separate DB for high-volume telemetry data
    DATA_DIR: Path = Path(__file__).parent.parent / "data"  # Root data directory
    UPLOAD_DIR: Path = Path("")  # File upload storage path
    MEDIA_CACHE_DIR: Path = Path("")  # Cached media (thumbnails, etc.)
    # The key that encrypts secret settings (SMTP password, Skydio token):
    # base64 of 32 random bytes, from SECRETS_KEY or a file named by
    # SECRETS_KEY_FILE. Required at startup and never generated, so it is not
    # kept beside the database it protects. See docs/upgrading.md.
    SECRETS_KEY: str = ""
    SECRETS_KEY_FILE: str = ""
    SESSION_EXPIRE_MINUTES: int = 720  # Absolute session lifetime (12 hours); the idle limit is a setting
    # The address people use to reach the app, scheme and host only, for
    # example https://dum.example.gov. Required at startup. The session cookie
    # follows its scheme (Secure with the __Host- prefix on https://, neither on
    # http://), and every change made with the cookie must come from it.
    PUBLIC_ORIGIN: str = ""
    # Extra origins allowed to call the API from a browser. None by default: the
    # app serves its own pages, and the Vite dev server proxies /api, so neither
    # needs one. Set as a JSON list, e.g. CORS_ORIGINS=["http://localhost:5173"].
    CORS_ORIGINS: list[str] = []
    MAX_UPLOAD_SIZE: int = 50 * 1024 * 1024  # 50 MB, one file
    # A bulk archive is a different thing from a single upload. A full
    # Airdata export runs to hundreds of megabytes and is the first thing a
    # new unit imports, so capping it at the single-file limit means it
    # cannot be imported at all. Safe because the archive is streamed to
    # disk and its entries are read one at a time, so memory tracks the
    # largest entry rather than the archive.
    MAX_ARCHIVE_SIZE: int = 500 * 1024 * 1024  # 500 MB, a bulk archive
    # One file inside an archive. A flight log is under a megabyte; this is
    # generous and stops an archive that claims to decompress to gigabytes.
    MAX_ARCHIVE_ENTRY_SIZE: int = 50 * 1024 * 1024
    TRUST_PROXY_HEADERS: bool = True  # Honor CF-Connecting-IP/X-Forwarded-For from trusted proxies
    # Peers whose forwarding headers are believed, as a comma-separated list of
    # addresses or CIDR ranges (your reverse proxy or tunnel). Empty by default:
    # no forwarding header is trusted and every client is identified by the
    # address it connects from. Behind a proxy, set this to the proxy's address.
    TRUSTED_PROXIES: str = ""
    # The interactive API docs (/docs, /redoc, /openapi.json). Off in
    # production so the full API surface is not handed out unauthenticated;
    # set true in development to get them back.
    EXPOSE_API_DOCS: bool = False

    model_config = {"env_file": ".env", "extra": "ignore"}

    @field_validator("PUBLIC_ORIGIN")
    @classmethod
    def _check_public_origin(cls, value: str) -> str:
        """Blank, or an http(s) origin with no path, kept in the form a browser
        sends in its Origin header."""
        return normalized_origin(value) if value.strip() else ""

    @property
    def secure_cookies(self) -> bool:
        """False only for an http:// origin; unset counts as https://, so an
        unconfigured app never sends the cookie in the clear."""
        return not self.PUBLIC_ORIGIN.startswith("http://")

    def _cookie_name(self, base: str) -> str:
        """``__Host-<base>`` on https. On http, ``<base>_<port>``: a browser
        does not keep cookies apart by port, so two instances on one host (for
        example production on 3014 and staging on 3015) would otherwise sign
        each other out."""
        if self.secure_cookies:
            return f"__Host-{base}"
        return f"{base}_{urlsplit(self.PUBLIC_ORIGIN).port or 80}"

    @property
    def session_cookie_name(self) -> str:
        return self._cookie_name("dum_session")

    @property
    def sign_in_cookie_name(self) -> str:
        """The cookie that ties an emailed code to the browser that entered the password."""
        return self._cookie_name("dum_signin")

    @property
    def trust_cookie_name(self) -> str:
        """The cookie of a trusted device, which skips the emailed code."""
        return self._cookie_name("dum_trust")

    def load_secrets_key(self) -> bytes:
        """The 32-byte key for secret settings. Raises ValueError, with a message
        that says what to set, when it is missing, malformed or kept in the data
        folder (a copy of the data folder must not carry its own key)."""
        raw = self.SECRETS_KEY.strip()
        if not raw and self.SECRETS_KEY_FILE:
            path = Path(self.SECRETS_KEY_FILE).resolve()
            data_dir = Path(self.DATA_DIR).resolve()
            if path == data_dir or data_dir in path.parents:
                raise ValueError("SECRETS_KEY_FILE is inside the data folder. Keep the key outside it, "
                                 "so a copy of the data folder does not carry its own key.")
            try:
                raw = path.read_text().strip()
            except OSError as e:
                raise ValueError(f"SECRETS_KEY_FILE could not be read: {e.strerror}") from None
        if not raw:
            raise ValueError("SECRETS_KEY is not set. Set it, or SECRETS_KEY_FILE, to base64 of 32 random "
                             "bytes (openssl rand -base64 32). See docs/upgrading.md.")
        try:
            key = base64.b64decode(raw, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("SECRETS_KEY is not valid base64.") from None
        if len(key) != 32:
            raise ValueError("SECRETS_KEY must be base64 of exactly 32 bytes.")
        return key

    def model_post_init(self, __context):
        """Derive default paths from DATA_DIR and ensure all directories exist."""
        if not self.DATABASE_URL:
            self.DATABASE_URL = f"sqlite:///{self.DATA_DIR / 'drone_unit_manager.db'}"
        if not self.TELEMETRY_DATABASE_URL:
            self.TELEMETRY_DATABASE_URL = f"sqlite:///{self.DATA_DIR / 'telemetry.db'}"
        if not self.UPLOAD_DIR or str(self.UPLOAD_DIR) == ".":
            self.UPLOAD_DIR = self.DATA_DIR / "uploads"
        if not self.MEDIA_CACHE_DIR or str(self.MEDIA_CACHE_DIR) == ".":
            self.MEDIA_CACHE_DIR = self.DATA_DIR / "media_cache"
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.MEDIA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self._resolve_secret_key()

    def _resolve_secret_key(self) -> None:
        """Resolve the signing key without failing open.

        Order of precedence:
        1. SECRET_KEY from the environment (set by entrypoint.sh in prod) — used
           as-is. The "change-me-in-production" placeholder is treated as unset.
        2. A persisted key file at DATA_DIR/.secret_key (shared with
           entrypoint.sh) — read it so the key is stable across restarts.
        3. Generate a key and persist it to that file (dev convenience). Unlike
           the old per-process random default, this stays stable across restarts
           and is shared by any worker reading the same DATA_DIR.
        """
        if self.SECRET_KEY and self.SECRET_KEY != "change-me-in-production":
            return

        key_file = self.DATA_DIR / ".secret_key"
        if key_file.exists():
            try:
                stored = key_file.read_text().strip()
                if stored:
                    self.SECRET_KEY = stored
                    return
            except OSError:
                pass

        generated = secrets.token_hex(32)
        try:
            key_file.write_text(generated + "\n")
        except OSError:
            # Read-only data dir: still better than a per-process key that
            # diverges across workers. Use the generated key for this process.
            pass
        self.SECRET_KEY = generated


settings = Settings()
