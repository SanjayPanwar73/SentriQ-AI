import secrets

from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from backend.app import config, transport
from backend.app.identity import ProjectCreate, ProjectPatch
from backend.app.main import app


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setattr(config, "PRODUCTION", True)
    monkeypatch.setattr(config, "FRONTEND_URL", "https://console.example.org")
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("DATABASE_URL", "postgresql://db/sentriq")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example.org/v1")


def test_isolated_preview_without_sign_up_or_external_network(production, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("The public preview must not use the project runner or database")

    monkeypatch.setattr(transport, "target", unexpected)
    monkeypatch.setattr("backend.app.main.engine.connect", unexpected)
    with TestClient(app, base_url="https://console.example.org") as client:
        assert client.get("/api/v1/capabilities").json() == {"workspace_demo": False}
        result = client.get("/api/v1/demo/preview")
        assert result.status_code == 200 and not result.cookies
        preview = result.json()
        assert preview["operations"] == 9 and len(preview["checks"]) == 4
        failures = {row["path"]: row["faulty"] for row in preview["checks"] if not row["faulty"]["passed"]}
        assert set(failures) == {"/products/{sku}", "/inventory/{sku}"}
        assert failures["/products/{sku}"]["status_code"] == 202
        assert "/available" in failures["/inventory/{sku}"]["failures"][0]
        assert all(row["corrected"]["passed"] and row["method"] == "GET" for row in preview["checks"])
        assert client.get("/api/v1/demo/preview?url=https://example.org").json() == preview
        assert client.post("/api/v1/demo/preview").status_code in {404, 405}
        assert client.post("/api/v1/auth/refresh", headers={"Origin": "http://console.example.org"}).status_code == 403


def test_workspace_demo_stays_local(production):
    with pytest.raises(ValidationError):
        ProjectCreate(workspace_id="team", name="No target")
    for target in ("demo://faulty", "demo://corrected"):
        with pytest.raises(ValidationError):
            ProjectPatch(base_url=target)
        with pytest.raises(HTTPException) as caught:
            transport.target(target)
        assert caught.value.status_code == 403
    assert ProjectCreate(workspace_id="team", name="API", base_url="https://api.example.org")


def test_secure_configuration(production, monkeypatch):
    config.validate_settings()
    monkeypatch.setenv("REDIS_URL", "rediss://redis.example.org:6379/0")
    assert config.redis_broker_url().endswith("?ssl_cert_reqs=required&ssl_check_hostname=true")
    for key, value in [
        ("REDIS_URL", "rediss://example.org/0?ssl_cert_reqs=none"),
        ("REDIS_URL", "rediss://example.org/0?ssl_check_hostname=false"),
        ("DATABASE_URL", " "),
        ("JWT_SECRET_KEY", ""),
        ("ENCRYPTION_KEY", ""),
        ("OPENAI_BASE_URL", "http://api.example.org/v1"),
    ]:
        with monkeypatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(RuntimeError, match=key):
                config.validate_settings()
    for url in ("https://", "http://example.org", "https://example.org/dashboard", "https://user@example.org"):
        monkeypatch.setattr(config, "FRONTEND_URL", url)
        with pytest.raises(RuntimeError, match="FRONTEND_URL"):
            config.validate_settings()
