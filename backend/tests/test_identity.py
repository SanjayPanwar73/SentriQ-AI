import base64
from email import message_from_bytes
from email.policy import default
import json
import secrets
import time
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import authentication, config, identity, mail
from backend.app.authentication import COOKIE, deliver_reset
from backend.app.db import Base, build_engine, get_db


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setattr(config, "PRODUCTION", False)
    monkeypatch.delenv("MAIL_PROVIDER", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    engine = build_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    app = FastAPI()
    app.include_router(identity.router, prefix="/api/v1")

    def session():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = session
    with TestClient(app, base_url="http://testserver/api/v1/") as client:
        yield client
    engine.dispose()


def register(client, email):
    result = client.post("auth/register", json={"name": email.split("@")[0], "email": email, "password": "Original-password1"})
    assert result.status_code == 201, result.text
    user = result.json()
    return {"Authorization": "Bearer " + user["access_token"]}, user["user"]["id"]


def test_access_token_claims(monkeypatch):
    secret = secrets.token_urlsafe(48)
    monkeypatch.setattr(authentication, "key", lambda: secret)
    now = int(time.time())
    claims = {"iss": "SentriQ", "aud": "sentriq-api", "sub": "user", "sid": "session",
              "kind": "access", "iat": now, "exp": now + 900}

    def validate(payload):
        token = jwt.encode(payload, secret, algorithm="HS256")
        return authentication.session_claims(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))

    assert validate(claims) == claims
    for required in ("exp", "iat", "sub", "iss", "aud", "sid", "kind"):
        with pytest.raises(HTTPException) as error:
            validate({k: v for k, v in claims.items() if k != required})
        assert error.value.status_code == 401
    for invalid in ({"exp": now - 1}, {"iss": "other"}, {"aud": "other"}, {"kind": "refresh"}):
        with pytest.raises(HTTPException) as error:
            validate({**claims, **invalid})
        assert error.value.status_code == 401


def test_registration_login_profile_and_logout(service):
    auth, _ = register(service, "owner@example.com")
    assert service.get("auth/me", headers=auth).json()["email"] == "owner@example.com"
    assert service.get("auth/me").status_code == 401
    assert service.get("auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert service.post("auth/login", json={"email": "owner@example.com", "password": "wrong"}).status_code == 401
    assert service.post("auth/register", json={"email":"OWNER@example.com","password":"Another-password1"}).status_code == 409
    assert service.patch("auth/me", headers=auth, json={"theme":"dark","email_notifications":False}).json()["theme"] == "dark"
    assert service.post("auth/logout", headers=auth).status_code == 204
    assert service.get("auth/me", headers=auth).status_code == 401
    assert service.post("auth/login", json={"email":"owner@example.com","password":"Original-password1"}).status_code == 200


def test_refresh_rotation_and_replay_revocation(service):
    register(service, "member@example.com")
    original = service.cookies.get(COOKIE)
    renewed = service.post("auth/refresh")
    assert renewed.status_code == 200
    assert original != service.cookies.get(COOKIE)
    assert "HttpOnly" in renewed.headers["set-cookie"]
    assert "SameSite=strict" in renewed.headers["set-cookie"]
    assert service.post("auth/refresh", headers={"Cookie": f"{COOKIE}={original}"}).status_code == 401
    assert service.get("auth/me", headers={"Authorization": "Bearer "+renewed.json()["access_token"]}).status_code == 401


def test_run_alert_email_subscription_requires_explicit_opt_in(service):
    auth, _ = register(service, "alerts@example.com")
    profile = service.get("auth/me", headers=auth).json()
    assert profile["email_notifications"] is True
    assert profile["run_alert_emails"] is False

    invalid = service.patch("auth/me", headers=auth, json={"run_alert_emails": "true"})
    assert invalid.status_code == 422
    enabled = service.patch("auth/me", headers=auth, json={"run_alert_emails": True})
    assert enabled.status_code == 200
    assert enabled.json()["run_alert_emails"] is True
    profile = service.patch("auth/me", headers=auth, json={"run_alert_emails": None}).json()
    assert profile["run_alert_emails"] is True

    disabled = service.patch("auth/me", headers=auth, json={"run_alert_emails": False})
    assert disabled.status_code == 200
    assert disabled.json()["run_alert_emails"] is False
    assert disabled.json()["email_notifications"] is True
    assert service.get("auth/me", headers=auth).json()["run_alert_emails"] is False


def test_cookie_origin_and_password_reset(service, tmp_path):
    auth, _ = register(service, "reset@example.com")
    assert service.post("auth/refresh", headers={"Origin": "https://elsewhere.example"}).status_code == 403
    payload = {"email":"reset@example.com"}
    assert service.post("auth/forgot-password", json=payload).json() == service.post(
        "auth/forgot-password", json={"email":"unknown@example.com"}).json()
    message = message_from_bytes(next((tmp_path/"outbox").glob("*.eml")).read_bytes())
    token = message.get_payload(decode=True).decode().strip().splitlines()[-1]
    reset = {"token":token, "password":"Changed-password2"}
    assert service.post("auth/reset-password", json=reset).status_code == 204
    assert service.post("auth/reset-password", json=reset).status_code == 400
    assert service.get("auth/me", headers=auth).status_code == 401
    assert service.post("auth/login", json={**payload, "password":reset["password"]}).status_code == 200


@pytest.mark.parametrize("port", [587, 465])
def test_reset_mail_uses_gmail_tls_and_app_password(monkeypatch, port):
    monkeypatch.delenv("MAIL_PROVIDER", raising=False)
    calls = []

    class Connection:
        def __init__(self, host, actual_port, **options):
            assert host == "smtp.gmail.com" and actual_port == port
            assert ("context" in options) == (port == 465)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def starttls(self, *, context):
            calls.append("STARTTLS")

        def login(self, username, password):
            assert username == "sender@example.com" and password == "abcdefghijklmnop"
            calls.append("login")

        def send_message(self, message):
            assert message["To"] == "recipient@example.com"
            assert "fixture-reset-code" in message.get_content()
            calls.append("send")

    monkeypatch.setattr("backend.app.mail.smtplib.SMTP", Connection)
    monkeypatch.setattr("backend.app.mail.smtplib.SMTP_SSL", Connection)
    for key, value in {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": str(port),
                       "SMTP_USERNAME": "sender@example.com", "SMTP_PASSWORD": "abcd efgh ijkl mnop"}.items():
        monkeypatch.setenv(key, value)
    deliver_reset("recipient@example.com", "fixture-reset-code")
    assert calls == (["STARTTLS", "login", "send"] if port == 587 else ["login", "send"])


@pytest.fixture
def gmail_api(monkeypatch):
    for key, value in {
        "MAIL_PROVIDER": "gmail_api", "SMTP_FROM": "SentriQ <sender@example.com>",
        "GMAIL_CLIENT_ID": "test-client", "GMAIL_CLIENT_SECRET": "test-secret",
        "GMAIL_REFRESH_TOKEN": "test-refresh",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setattr(mail.smtplib, "SMTP", lambda *a, **kw: pytest.fail("Unexpected SMTP"))
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", lambda *a, **kw: pytest.fail("Unexpected SMTP SSL"))
    client = httpx.Client

    def intercept(reply):
        monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(reply), **kw))

    return intercept


def test_reset_with_gmail_api(service, gmail_api, monkeypatch):
    payload = {"email": "recovery@example.com"}
    register(service, payload["email"])
    monkeypatch.setattr(config, "PRODUCTION", True)
    messages = []

    def reply(request):
        assert request.method == "POST"
        if str(request.url) == "https://oauth2.googleapis.com/token":
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["refresh_token"], "client_id": ["test-client"],
                "client_secret": ["test-secret"], "refresh_token": ["test-refresh"],
            }
            return httpx.Response(200, json={"access_token": "test-access"})
        assert str(request.url) == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
        assert request.headers["authorization"] == "Bearer test-access"
        raw = base64.urlsafe_b64decode(json.loads(request.content)["raw"])
        messages.append(message_from_bytes(raw, policy=default))
        return httpx.Response(200, json={"id": "test-message"})

    gmail_api(reply)
    result = service.post("auth/forgot-password", json=payload)
    assert result.status_code == 202 and "inbox" in result.json()["message"]
    assert result.json() == service.post("auth/forgot-password", json={"email": "unknown@example.com"}).json()
    [message] = messages
    assert message["From"] == "SentriQ <sender@example.com>"
    assert message["To"] == payload["email"] and message["Subject"] == "Reset your SentriQ password"
    code = message.get_content().strip().splitlines()[-1]
    assert code not in result.text
    change = {"token": code, "password": "Changed-password2"}
    assert service.post("auth/reset-password", json=change).status_code == 204
    assert service.post("auth/reset-password", json=change).status_code == 400


@pytest.mark.parametrize("failure", ["refresh", "redirect", "send", "timeout", "malformed"])
def test_gmail_failure_is_private_and_never_falls_back(gmail_api, monkeypatch, caplog, failure):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    calls = []

    def reply(request):
        calls.append(request.url.host)
        if request.url.host == "oauth2.googleapis.com":
            if failure == "refresh":
                return httpx.Response(400, json={"error": "test-refresh"})
            if failure == "redirect":
                return httpx.Response(307, headers={"Location": "https://unexpected.example.org"})
            return httpx.Response(200, json={"access_token": "test-access"})
        if failure == "timeout":
            raise httpx.ReadTimeout("test-access")
        if failure == "malformed":
            return httpx.Response(200, text="test-code")
        return httpx.Response(403, json={"error": "test-code"})

    gmail_api(reply)
    assert not mail.send_email("recipient@example.com", "Recovery", "test-code", purpose="Password reset")
    assert calls == (["oauth2.googleapis.com"] if failure in {"refresh", "redirect"}
                     else ["oauth2.googleapis.com", "gmail.googleapis.com"])
    assert "Gmail API failed" in caplog.text
    for value in ("test-secret", "test-refresh", "test-access", "test-code", "recipient@example.com"):
        assert value not in caplog.text


def test_incomplete_gmail_config_cannot_fall_back_to_dev_outbox(service, gmail_api, monkeypatch):
    monkeypatch.delenv("GMAIL_REFRESH_TOKEN")
    with pytest.raises(RuntimeError, match="MAIL_PROVIDER"):
        config.validate_settings()
    assert service.post("auth/forgot-password", json={"email": "unknown@example.com"}).status_code == 503


def test_cross_workspace_permissions_roles_and_invitation(service):
    owner, owner_id = register(service, "owner@example.com")
    viewer, viewer_id = register(service, "viewer@example.com")
    outsider, _ = register(service, "outsider@example.com")
    workspace = service.post("workspaces", headers=owner, json={"name":"Team"}).json()["id"]
    resource = f"workspaces/{workspace}"
    project_data = {"workspace_id": workspace, "name":"Catalog"}
    project = service.post("projects", headers=owner, json=project_data).json()["id"]
    assert service.get("projects", headers=outsider).json() == []
    assert service.get(f"projects/{project}", headers=outsider).status_code == 404
    assert service.post("projects", headers=outsider, json=project_data).status_code == 404
    invite = service.post(f"{resource}/invite", headers=owner, json={"email":"viewer@example.com","role":"viewer"})
    assert invite.status_code == 201
    token = {"token": invite.json()["token"]}
    assert service.post("invitations/accept", headers=outsider, json=token).status_code == 400
    assert service.post("invitations/accept", headers=viewer, json=token).json()["role"] == "viewer"
    assert service.post("invitations/accept", headers=viewer, json=token).status_code == 400
    assert service.get(f"projects/{project}", headers=viewer).status_code == 200
    assert service.patch(f"projects/{project}", headers=viewer, json={"name":"New"}).status_code == 403
    assert service.delete(f"{resource}/members/{owner_id}", headers=owner).status_code == 403
    assert service.get(f"{resource}/audit", headers=viewer).status_code == 403
    assert service.patch(f"{resource}/members/{viewer_id}", headers=owner, json={"role":"developer"}).status_code == 200
    assert service.patch(f"projects/{project}", headers=viewer, json={"base_url":"demo://corrected"}).json()["base_url"] == "demo://corrected"
    assert service.delete(f"projects/{project}", headers=viewer).status_code == 403
    assert service.get(f"{resource}/audit", headers=owner).json()[0]["action"] == "project.updated"
    assert service.delete(resource, headers=owner).status_code == 204
    assert service.get(f"projects/{project}", headers=viewer).status_code == 404


def test_validation_duplicate_project_and_rate_limit(service):
    auth, _ = register(service, "validate@example.com")
    workspace = service.post("workspaces", headers=auth, json={"name": "  Team  "}).json()["id"]
    data = {"name":"API", "workspace_id": workspace}
    assert service.post("projects", headers=auth, json={**data, "base_url":"https://user:secret@example.com"}).status_code == 422
    assert service.post("projects", headers=auth, json=data).status_code == 201
    assert service.post("projects", headers=auth, json=data).status_code == 409
    for _ in range(10):
        assert service.post("auth/forgot-password", json={"email":"unknown@example.com"}).status_code == 202
    assert service.post("auth/forgot-password", json={"email":"unknown@example.com"}).status_code == 429
