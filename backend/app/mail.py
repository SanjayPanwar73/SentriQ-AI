"""Deliver SentriQ email through SMTP or the development outbox."""

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate
from hashlib import sha256
from uuid import uuid4

from . import config

log = logging.getLogger("sentriq.mail")


def write_outbox(message: EmailMessage, key: str) -> None:
    outbox = config.STATE_DIR / "outbox"
    outbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = outbox / f".mail-{uuid4().hex}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(message.as_bytes())
        try:
            os.link(temporary, outbox / f"{key}.eml")
        except FileExistsError:
            pass  # A previous attempt already published this message.
    finally:
        temporary.unlink(missing_ok=True)


def send_email(address: str, subject: str, body: str, *, purpose: str, delivery_id: str | None = None) -> bool:
    key = sha256(delivery_id.encode()).hexdigest() if delivery_id else uuid4().hex
    stage = "message"
    accepted = False
    try:
        message = EmailMessage()
        message["From"] = os.getenv("SMTP_FROM") or "SentriQ <noreply@localhost>"
        message["To"] = address
        message["Subject"] = subject
        message["Date"] = formatdate(usegmt=True)
        message["Message-ID"] = f"<{key}@sentriq.local>"
        message.set_content(body)

        host = os.getenv("SMTP_HOST", "").strip()
        if not host:
            if config.PRODUCTION:
                log.error("%s delivery needs SMTP configuration", purpose)
                return False
            stage = "outbox"
            write_outbox(message, key)
            return True

        stage = "connect"
        port = int(os.getenv("SMTP_PORT") or 587)
        if not 1 <= port <= 65535:
            raise ValueError("Invalid SMTP port")
        context = ssl.create_default_context()
        connection = (smtplib.SMTP_SSL(host, port, timeout=10, context=context) if port == 465
                      else smtplib.SMTP(host, port, timeout=10))
        with connection as smtp:
            if port != 465:
                stage = "STARTTLS"
                smtp.starttls(context=context)
            username = os.getenv("SMTP_USERNAME", "").strip()
            if username:
                stage = "login"
                password = os.environ["SMTP_PASSWORD"]
                if host.lower() == "smtp.gmail.com":
                    password = password.replace(" ", "")
                smtp.login(username, password)
            stage = "send"
            accepted = not smtp.send_message(message)
            stage = "close"
        return accepted
    except smtplib.SMTPResponseException as error:
        log.error("%s delivery failed during %s (SMTP status %s)", purpose, stage, error.smtp_code)
    except (OSError, smtplib.SMTPException, KeyError, ValueError) as error:
        log.error("%s delivery failed during %s (%s)", purpose, stage, type(error).__name__)
    return accepted  # A connection close error must not retry an accepted message.
