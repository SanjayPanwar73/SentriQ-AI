from email import message_from_bytes
import secrets
import time

import jwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import authentication, config, identity
from backend.app.authentication import COOKIE, deliver_reset
from backend.app.db import Base, build_engine, get_db


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setattr(config, "PRODUCTION", False)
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
