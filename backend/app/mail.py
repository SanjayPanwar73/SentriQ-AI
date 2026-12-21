"""Deliver SentriQ email through the Gmail API, SMTP or the development outbox."""

import base64
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from hashlib import sha256
from uuid import uuid4

import httpx

from . import config

log = logging.getLogger("sentriq.mail")


def send_gmail(message: EmailMessage, purpose: str) -> bool:
    """Use the sender's offline grant. Never log Google responses or retry an uncertain send."""
    stage = "OAuth refresh"
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            response = client.post("https://oauth2.googleapis.com/token", data={
                "grant_type": "refresh_token",
                "client_id": os.environ["GMAIL_CLIENT_ID"].strip(),
                "client_secret": os.environ["GMAIL_CLIENT_SECRET"].strip(),
                "refresh_token": os.environ["GMAIL_REFRESH_TOKEN"].strip(),
            })
            response.raise_for_status()
            token = response.json()["access_token"]
            if not isinstance(token, str) or not token.strip():
                raise ValueError("Missing Gmail access token")
            stage = "message submission"
            raw = base64.urlsafe_b64encode(message.as_bytes(policy=SMTP)).decode("ascii")
            response = client.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                                   headers={"Authorization": f"Bearer {token}"}, json={"raw": raw})
            response.raise_for_status()
            if not response.json()["id"]:
                raise ValueError("Missing Gmail message ID")
            return True
    except httpx.HTTPStatusError as error:
        log.error("%s Gmail API failed during %s (HTTP %s)", purpose, stage, error.response.status_code)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        log.error("%s Gmail API failed during %s (%s)", purpose, stage, type(error).__name__)
    return False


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

        provider = config.mail_provider()
        if not provider:
            log.error("%s delivery needs email configuration", purpose)
            return False
        if provider == "gmail_api":
            return send_gmail(message, purpose)
        if provider == "outbox":
            stage = "outbox"
            write_outbox(message, key)
            return True

        stage = "connect"
        host = os.environ["SMTP_HOST"].strip()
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
