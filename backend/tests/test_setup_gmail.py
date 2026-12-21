import json
import logging
import os
import stat
from types import SimpleNamespace
from unittest.mock import patch

from dotenv import dotenv_values
import pytest

from scripts import setup_gmail

SCOPE = "https://www.googleapis.com/auth/gmail.send"
CLIENT = {
    "client_id": "desktop.apps.googleusercontent.com",
    "client_secret": "client-secret",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(setup_gmail, "ROOT", tmp_path)
    directory = tmp_path / ".sentriq"
    directory.mkdir()
    client = directory / "gmail-client.json"
    client.write_text(json.dumps({"installed": CLIENT}))
    with patch.object(setup_gmail.InstalledAppFlow, "run_local_server", autospec=True) as run:
        run.return_value = SimpleNamespace(refresh_token="refresh-secret", granted_scopes=[SCOPE])
        yield client, directory / "gmail.env", run


def test_authorizes_only_gmail_send(tmp_path, setup, capsys):
    client, destination, run = setup
    sender = "SentriQ O'Neil <sender@example.com>"
    env = tmp_path / ".env"
    env.write_text(f"SMTP_FROM={sender}\n")
    setup_gmail.main([])

    (flow,), options = run.call_args
    assert flow.client_type == "installed"
    assert flow.oauth2session.scope == [SCOPE]
    assert flow.autogenerate_code_verifier
    assert options["host"] == "127.0.0.1" and options["port"] == 0
    assert options["timeout_seconds"] == 300
    assert options["prompt"] == "consent" and options["access_type"] == "offline"
    assert options["login_hint"] == "sender@example.com"
    assert "{url}" not in options["authorization_prompt_message"]
    assert dotenv_values(destination) == {
        "MAIL_PROVIDER": "gmail_api",
        "SMTP_FROM": sender,
        "GMAIL_CLIENT_ID": CLIENT["client_id"],
        "GMAIL_CLIENT_SECRET": CLIENT["client_secret"],
        "GMAIL_REFRESH_TOKEN": "refresh-secret",
    }
    assert env.read_text() == f"SMTP_FROM={sender}\n"
    assert json.loads(client.read_text()) == {"installed": CLIENT}
    if os.name != "nt":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    out, err = capsys.readouterr()
    assert "secret" not in out + err


def test_explicit_client_and_sender(tmp_path, setup):
    client, destination, run = setup
    custom = client.rename(tmp_path / "desktop.json")
    (tmp_path / ".env").write_text("SMTP_FROM=old@example.com\n")
    setup_gmail.main([str(custom), "--sender", "new@example.com"])
    assert dotenv_values(destination)["SMTP_FROM"] == "new@example.com"
    assert run.call_args.kwargs["login_hint"] == "new@example.com"


@pytest.mark.parametrize("config", [
    {"web": CLIENT},
    {"installed": {**CLIENT, "client_secret": ""}},
    {"installed": {**CLIENT, "auth_uri": "https://accounts.google.com.example.com/auth"}},
    {"installed": {**CLIENT, "token_uri": "https://example.com/token"}},
])
def test_invalid_client_never_starts_authorization(setup, config, capsys):
    client, destination, run = setup
    client.write_text(json.dumps(config))
    with pytest.raises(SystemExit, match="1"):
        setup_gmail.main(["--sender", "sender@example.com"])
    run.assert_not_called()
    assert not destination.exists()
    assert "client-secret" not in capsys.readouterr().err


@pytest.mark.parametrize("args", [[], ["--sender", "a@example.com\nBcc: b@example.com"]])
def test_requires_valid_sender(setup, args):
    _, destination, run = setup
    with pytest.raises(SystemExit, match="1"):
        setup_gmail.main(args)
    run.assert_not_called()
    assert not destination.exists()


@pytest.mark.parametrize("failure", ["exception", "no_refresh", "extra_scope"])
def test_failed_authorization_is_private(setup, failure, capsys, caplog):
    _, destination, run = setup

    def fail(flow, **options):
        logging.warning("callback-secret")
        raise RuntimeError("oauth-secret")

    if failure == "exception":
        run.side_effect = fail
    elif failure == "no_refresh":
        run.return_value.refresh_token = None
    else:
        run.return_value.granted_scopes.append("https://mail.google.com/")
    with pytest.raises(SystemExit, match="1"):
        setup_gmail.main(["--sender", "sender@example.com"])
    assert not destination.exists()
    out, err = capsys.readouterr()
    assert "secret" not in out + err + caplog.text


@pytest.mark.parametrize("concurrent", [False, True])
def test_preserves_existing_file(setup, concurrent):
    client, destination, run = setup

    def finish(flow, **options):
        destination.write_bytes(b"original")
        return run.return_value

    if concurrent:
        run.side_effect = finish
    else:
        destination.write_bytes(b"original")
    with pytest.raises(SystemExit, match="1"):
        setup_gmail.main(["--sender", "sender@example.com"])
    assert run.called == concurrent
    assert destination.read_bytes() == b"original"
    assert set(destination.parent.iterdir()) == {client, destination}


def test_publish_failure_removes_temporary_credentials(setup, capsys):
    client, destination, _ = setup
    with patch.object(os, "link", side_effect=PermissionError("filesystem-secret")):
        with pytest.raises(SystemExit, match="1"):
            setup_gmail.main(["--sender", "sender@example.com"])
    assert set(destination.parent.iterdir()) == {client}
    assert "secret" not in capsys.readouterr().err
