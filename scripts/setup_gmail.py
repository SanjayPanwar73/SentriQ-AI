"""Authorize a local SentriQ Gmail sender in the default browser."""

from argparse import ArgumentParser
import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import dotenv_values
from email_validator import validate_email
from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "https://www.googleapis.com/auth/gmail.send"


def credential(value: str) -> str:
    if not isinstance(value, str) or not value or not value.isprintable() or " " in value or "${" in value:
        raise ValueError
    return value


def read_client(path: Path) -> dict[str, str]:
    desktop = json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
    if desktop["auth_uri"] not in (
        "https://accounts.google.com/o/oauth2/auth",
        "https://accounts.google.com/o/oauth2/v2/auth",
    ) or desktop["token_uri"] != "https://oauth2.googleapis.com/token":
        raise ValueError
    return {
        "client_id": credential(desktop["client_id"]),
        "client_secret": credential(desktop["client_secret"]),
        "auth_uri": desktop["auth_uri"],
        "token_uri": desktop["token_uri"],
    }


def authorize(client: dict[str, str], address: str) -> str:
    # OAuth debug logs and the loopback request log can include credentials.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        flow = InstalledAppFlow.from_client_config(
            {"installed": client}, scopes=[SCOPE], autogenerate_code_verifier=True
        )
        credentials = flow.run_local_server(
            host="127.0.0.1", port=0, timeout_seconds=300,
            access_type="offline", prompt="consent", login_hint=address,
            authorization_prompt_message="Approve Gmail sending in the browser within five minutes.",
            success_message="Return to the SentriQ terminal to check the result.",
        )
        if credentials.granted_scopes is not None and set(credentials.granted_scopes) != {SCOPE}:
            raise ValueError
        return credential(credentials.refresh_token)
    finally:
        logging.disable(previous)


def save(destination: Path, values: dict[str, str]) -> None:
    destination.parent.mkdir(mode=0o700, exist_ok=True)
    # Link only a complete file, even if two setup commands run concurrently.
    with TemporaryDirectory(dir=destination.parent) as directory:
        temporary = Path(directory) / "gmail.env"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            for key, value in values.items():
                output.write(f"{key}={json.dumps(value, ensure_ascii=False)}\n")
        os.link(temporary, destination)


def main(argv=None):
    directory = ROOT / ".sentriq"
    destination = directory / "gmail.env"
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path, nargs="?", default=directory / "gmail-client.json",
                        help="Google Desktop app JSON (default .sentriq/gmail-client.json)")
    parser.add_argument("--sender", help="Sender address (defaults to SMTP_FROM in the project .env)")
    options = parser.parse_args(argv)
    conflict = "Move the existing .sentriq/gmail.env before authorizing again.\n"
    if os.path.lexists(destination):
        parser.exit(1, conflict)
    try:
        sender = options.sender
        if sender is None:
            sender = dotenv_values(ROOT / ".env", interpolate=False).get("SMTP_FROM")
        if not sender or not sender.isprintable() or "${" in sender:
            raise ValueError
        address = validate_email(sender, allow_display_name=True, check_deliverability=False)
    except (OSError, ValueError):
        parser.exit(1, "Supply a valid --sender or set SMTP_FROM in the project .env.\n")
    try:
        client = read_client(options.client)
    except (OSError, KeyError, TypeError, ValueError):
        parser.exit(1, "Provide a Google Desktop app JSON file as an argument or at .sentriq/gmail-client.json.\n")
    try:
        refresh_token = authorize(client, address.normalized)
    except (Exception, KeyboardInterrupt):
        parser.exit(1, "Could not obtain Gmail send permission and a refresh token. Retry setup.\n")
    try:
        save(destination, {
            "MAIL_PROVIDER": "gmail_api",
            "SMTP_FROM": sender,
            "GMAIL_CLIENT_ID": client["client_id"],
            "GMAIL_CLIENT_SECRET": client["client_secret"],
            "GMAIL_REFRESH_TOKEN": refresh_token,
        })
    except FileExistsError:
        parser.exit(1, conflict)
    except OSError:
        parser.exit(1, "Could not save .sentriq/gmail.env. Check directory permissions.\n")
    print("Saved .sentriq/gmail.env. Set these five variables on the hosting service and redeploy.")


if __name__ == "__main__":
    main()
