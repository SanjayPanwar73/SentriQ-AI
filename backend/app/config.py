"""Runtime configuration shared by the HTTP service and workers."""

import logging
import os
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
STATE_DIR = Path(os.getenv("SENTRIQ_STATE_DIR", ROOT / ".sentriq")).resolve()
PRODUCTION = os.getenv("APP_ENV", "development").strip().lower() == "production"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL.removeprefix("postgres://")
if not DATABASE_URL:
    if PRODUCTION:
        raise RuntimeError("Supply DATABASE_URL in production")
    DATABASE_URL = f"sqlite:///{(STATE_DIR / 'sentriq.db').as_posix()}"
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
        servers = []
        for server in value.split(";"):
            scheme, delimiter, _ = server.partition("://")
            if not delimiter or scheme not in {"redis", "rediss", "redis+socket", "sentinel"}:
                return None
            parsed = urlsplit(server)
            if parsed.port == 0 or parsed.fragment or (scheme == "redis+socket" and not parsed.path):
                return None
            if scheme != "redis+socket" and not parsed.hostname:
                return None
            if PRODUCTION and scheme == "rediss":
                options = parse_qs(parsed.query, keep_blank_values=True)
                if options.get("ssl_cert_reqs", ["required"]) not in (["required"], ["CERT_REQUIRED"]):
                    return None
                if options.get("ssl_check_hostname", ["true"]) != ["true"]:
                    return None
                for key, default in (("ssl_cert_reqs", "required"), ("ssl_check_hostname", "true")):
                    if key not in options:
                        server += ("&" if "?" in server else "?") + key + "=" + default
            servers.append(server)
    except ValueError:
        return None
    return ";".join(servers)


def _https_url(value: str, name: str, *, origin_only=False) -> None:
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.hostname and url.port != 0 and url.username is None
                and not url.query and not url.fragment and not any(c.isspace() or c == chr(92) for c in value)
                and (not origin_only or url.path in {"", "/"})):
            return
    except ValueError:
        pass
    raise RuntimeError(f"{name} must be an HTTPS {'origin' if origin_only else 'URL'} without credentials")


def mail_provider() -> str | None:
    """Choose one delivery method. Never silently fall back from Gmail to SMTP or disk."""
    selected = os.getenv("MAIL_PROVIDER", "").strip().lower()
    if selected == "gmail_api":
        required = ("SMTP_FROM", "GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN")
        return selected if all(os.getenv(name, "").strip() for name in required) else None
    if selected in ("", "smtp"):
        if os.getenv("SMTP_HOST", "").strip():
            return "smtp"
        if not PRODUCTION and not selected:
            return "outbox"
    return None


def validate_settings() -> None:
    signing_key()
    encryption_cipher()
    if os.getenv("MAIL_PROVIDER", "").strip() and not mail_provider():
        raise RuntimeError("Unknown MAIL_PROVIDER or missing credentials for the selected mail provider")
    if PRODUCTION:
        _https_url(FRONTEND_URL, "FRONTEND_URL", origin_only=True)
        if not os.getenv("DATABASE_URL", "").strip():
            raise RuntimeError("Supply DATABASE_URL in production")
        if os.getenv("LLM_PROVIDER", "").strip().lower() in {"openai", "openai-compatible"}:
            _https_url(os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"), "OPENAI_BASE_URL")
    if os.getenv("REDIS_URL", "").strip() and redis_broker_url() is None:
        if PRODUCTION:
            raise RuntimeError("Supply a valid REDIS_URL with certificate verification when using TLS")
        logging.getLogger("sentriq").warning(
            "REDIS_URL is not a Redis broker URL. Test runs and workflows will use the local worker."
        )
