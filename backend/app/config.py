"""Runtime configuration shared by the HTTP service and workers."""

import logging
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
STATE_DIR = Path(os.getenv("SENTRIQ_STATE_DIR", ROOT / ".sentriq")).resolve()
PRODUCTION = os.getenv("APP_ENV", "development").lower() == "production"
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(STATE_DIR / 'sentriq.db').as_posix()}"
FRONTEND_URL = os.getenv("FRONTEND_URL") or "http://localhost:5173"
ACCESS_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES") or 15)
REFRESH_DAYS = int(os.getenv("JWT_REFRESH_TOKEN_EXPIRE_DAYS") or 7)
if not (1 <= ACCESS_MINUTES <= 1440 and 1 <= REFRESH_DAYS <= 90):
    raise ValueError("Invalid access or refresh token lifetime")


def signing_key() -> str:
    value = os.getenv("JWT_SECRET_KEY")
    if value:
        if len(value.encode()) < 32:
            raise RuntimeError("JWT_SECRET_KEY must be at least 32 bytes")
        return value
    if PRODUCTION:
        raise RuntimeError("Set a strong JWT_SECRET_KEY for production")
    return persist_local_key()


def persist_local_key(filename: str = "jwt.key", generate=None) -> str:
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = STATE_DIR / filename
    if not path.exists():
        # Publish a complete key atomically when concurrent processes start.
        tmp = STATE_DIR / f".key-{secrets.token_hex(10)}"
        descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as handle:
                handle.write(generate() if generate else secrets.token_urlsafe(48))
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32:
        raise RuntimeError("Local signing key is damaged")
    return key


def encryption_cipher() -> Fernet:
    value = os.getenv("ENCRYPTION_KEY")
    if not value:
        if PRODUCTION:
            raise RuntimeError("Supply a Fernet ENCRYPTION_KEY in production")
        value = persist_local_key("encryption.key", lambda: Fernet.generate_key().decode("ascii"))
    try:
        return Fernet(value.encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("ENCRYPTION_KEY must be a URL-safe base64-encoded 32-byte key") from exc


def redis_broker_url() -> str | None:
    value = os.getenv("REDIS_URL", "").strip()
    if not value or any(character.isspace() for character in value):
        return None
    try:
        for server in value.split(";"):
            scheme, delimiter, _ = server.partition("://")
            if not delimiter or scheme not in {"redis", "rediss", "redis+socket", "sentinel"}:
                return None
            parsed = urlsplit(server)
            if parsed.port == 0 or parsed.fragment or (scheme == "redis+socket" and not parsed.path):
                return None
    except ValueError:
        return None
    return value


def validate_settings() -> None:
    signing_key()
    encryption_cipher()
    if PRODUCTION and urlsplit(FRONTEND_URL).scheme != "https":
        raise RuntimeError("FRONTEND_URL must use HTTPS in production")
    if PRODUCTION and not os.getenv("DATABASE_URL"):
        raise RuntimeError("Supply DATABASE_URL in production")
    if os.getenv("REDIS_URL", "").strip() and redis_broker_url() is None:
        if PRODUCTION:
            raise RuntimeError("REDIS_URL must be a Redis broker URL")
        logging.getLogger("sentriq").warning(
            "REDIS_URL is not a Redis broker URL. Test runs and workflows will use the local worker."
        )
