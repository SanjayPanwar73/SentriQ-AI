from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from backend.app import ai_limits, intelligence, providers
from backend.app.accounts import Member, Project, User, Workspace
from backend.app.db import Base, build_engine, get_db
from backend.app.quality_models import Bug, Endpoint


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_limits, "time", lambda: 6015)
    engine = build_engine("sqlite:///" + (tmp_path / "ai.db").as_posix())
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def test_budget_validation(monkeypatch):
    name = "AI_USER_REQUESTS_PER_MINUTE"
    for value in ("", "0", "-5", "1.5", "100001", "unlimited"):
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match=name):
            ai_limits._limit(name, 6)
    monkeypatch.setenv(name, "42")
    assert ai_limits._limit(name, 6) == 42


def test_reservations_across_sessions_and_minute_boundary(database, monkeypatch):
    monkeypatch.setattr(ai_limits, "USER_LIMIT", 1)
    monkeypatch.setattr(ai_limits, "GLOBAL_LIMIT", 2)

    def attempt(user_id):
        with Session(database) as db:
            try:
                ai_limits.reserve_ai_request(db, user_id)
            except HTTPException as exc:
                assert exc.status_code == 429
                assert exc.headers["Retry-After"] == "45"
                return False
            return True

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(attempt, ["one"] * 5)) == 1
        # Denied attempts by the first user must not exhaust the global allowance.
        assert sum(pool.map(attempt, ["two", "three", "four"])) == 1
    assert not attempt("five")
    monkeypatch.setattr(ai_limits, "time", lambda: 6060)
    assert attempt("one")


def test_only_authorized_model_requests_consume_the_shared_user_budget(database, monkeypatch):
    monkeypatch.setattr(ai_limits, "USER_LIMIT", 1)
    monkeypatch.setattr(providers, "configuration", lambda: {"configured": False})
    attempts = []

    def provider(*args):
        attempts.append(args[0])
        raise providers.ProviderUnavailable("Fixture provider unavailable")

    monkeypatch.setattr(providers, "structured", provider)
    with Session(database) as db:
        db.add_all([Workspace(id="team", name="Team"),
                    User(id="actor", name="Member", email="member@example.com", password_hash="unused")])
        db.flush()
        db.add_all([Member(workspace_id="team", user_id="actor", role="owner"),
                    Project(id="catalog", name="Catalog", workspace_id="team"),
                    Project(id="empty", name="Empty", workspace_id="team")])
        db.flush()
        db.add_all([Endpoint(project_id="catalog", path="/products", method="GET", summary="Products",
                             description="", parameters=[], expected_status=200),
                    Bug(id="finding", project_id="catalog", signature="fixture", title="Products error",
                        path="/products", method="GET", evidence={})])
        db.commit()

    def session():
        with Session(database, expire_on_commit=False) as db:
            yield db

    app = FastAPI()
    app.include_router(intelligence.router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[intelligence.current_user] = lambda: User(id="actor")
    draft = {"project_id": "catalog", "instruction": "Check products"}
    chat = {"project_id": "empty", "message": "Summarize the API"}
    with TestClient(app) as client:
        assert client.post("/ai/chat", json=chat).is_success
        monkeypatch.setattr(providers, "configuration", lambda: {"configured": True})
        assert client.post("/ai/chat", json={**chat, "project_id": "missing"}).status_code == 404
        assert client.post("/ai/natural-language-test", json={**draft, "project_id": "empty"}).is_success
        assert client.post("/bugs/finding/recommend-fix").status_code == 409
        assert client.post("/repositories/index", json={"project_id": "catalog", "files": [
            {"path": "products.py", "content": "def products(): return []"},
        ]}).is_success
        assert not attempts

        # Generation still falls back on provider failure, which counts as one attempt.
        generated = client.post("/ai/natural-language-test", json=draft)
        assert generated.is_success and generated.json()["source"] == "contract"
        for response in (client.post("/ai/chat", json=chat),
                         client.post("/bugs/finding/recommend-fix"),
                         client.post("/ai/natural-language-test", json=draft)):
            assert response.status_code == 429
            assert response.headers["Retry-After"] == "45"
        assert len(attempts) == 1
        assert client.get("/ai/status").is_success
        assert client.get("/ai/chat", params={"project_id": "empty"}).is_success
        assert client.get("/ai/agent-runs", params={"project_id": "catalog"}).is_success
