"""Exercise real requests against the isolated demo and persisted run evidence."""
from email import policy
from email.parser import BytesParser
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import socket
import sys
from threading import Thread
import time
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.app import config, providers
from backend.app.automation import Schedule, tick
from backend.app.db import Base, build_engine, get_db
from backend.app.main import app
from backend.app.quality_models import RunAlertDelivery
from backend.app.run_alerts import deliver_run_alerts


@pytest.fixture
def demo_server(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "demo-api" / "demo.py"
    spec = spec_from_file_location("sentriq_integration_demo", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        monkeypatch.setenv("SENTRIQ_DEMO_ORIGIN", f"http://127.0.0.1:{port}")
        server = uvicorn.Server(uvicorn.Config(module.app, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 8
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started
        try:
            yield
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setattr(config, "PRODUCTION", False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    engine = build_engine("sqlite:///" + (tmp_path / "quality.db").as_posix())
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def session():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = session
    try:
        yield TestClient(app, base_url="http://testserver/api/v1/")
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def ok(res):
    assert res.is_success, res.text
    return res.json()


def authenticate(client, email):
    identity = ok(client.post("auth/register", json={
        "name": "Contract reviewer", "email": email, "password": "Contract-test-pass1"
    }))
    return {"Authorization": "Bearer " + identity["access_token"]}


def project(client, auth, **values):
    workspace = ok(client.post("workspaces", headers=auth, json={"name": "Regression QA"}))
    return ok(client.post("projects", headers=auth,
                          json={"workspace_id": workspace["id"], "name": "Demo catalog", **values}))


def finish(client, auth, run):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        report = ok(client.get("test-runs/" + run["id"], headers=auth))
        if report["status"] not in {"queued", "running"}:
            return report
        time.sleep(.08)
    pytest.fail("Worker did not complete the demo run.")


def test_ai_features_keep_local_results_when_provider_is_rate_limited(service, demo_server, monkeypatch):
    monkeypatch.setattr(providers, "configuration", lambda: {"configured": True})

    def rate_limited(*args, **kwargs):
        raise providers.provider_http_error(429)

    monkeypatch.setattr(providers, "structured", rate_limited)
    auth = authenticate(service, "ai-fallback@example.com")
    pid = project(service, auth)["id"]
    ok(service.post(f"projects/{pid}/specifications/import", headers=auth, json={"demo": True}))
    draft = ok(service.post("ai/natural-language-test", headers=auth, json={
        "project_id": pid, "instruction": "Verify /products",
    }))
    assert draft["source"] == "contract" and draft["cases"]
    assert "rate or quota limit" in draft["notice"]
    summary = ok(service.post("ai/chat", headers=auth, json={"project_id": pid, "message": "Summarize the API"}))
    assert "9 imported endpoints" in summary["answer"]
    assert "rate or quota limit" in summary["answer"]


def test_live_catalog_quality_and_regression(service, demo_server):
    auth = authenticate(service, "catalog@example.com")
    pid = project(service, auth)["id"]
    scope = {"project_id": pid}
    spec = ok(service.post(f"projects/{pid}/specifications/import", headers=auth, json={"demo": True}))
    assert spec["count"] == 9
    product = next(row for row in spec["endpoints"] if row["path"] == "/products/{sku}")
    request = {"endpoint_id": product["id"], "path_params": {"sku": "P100"}, **scope}
    payload = ok(service.post("requests/execute", headers=auth, json=request))
    assert payload["status_code"] == 202
    assert payload["body"]["sku"] == "P100"
    assert ok(service.get("requests/history", headers=auth, params=scope))[0]["id"] == payload["id"]

    generated = ok(service.post("tests/generate", headers=auth, json=scope))
    assert len(generated) == 4
    assert service.post("test-runs", headers=auth, json=scope).status_code == 422
    assert {row["id"] for row in generated} == {
        row["id"] for row in ok(service.post("tests/generate", headers=auth, json=scope))
    }
    ids = []
    for case in generated:
        approved = ok(service.post(f"tests/{case['id']}/approve", headers=auth))
        assert approved["status"] == "approved"
        ids.append(approved["id"])
    suite = ok(service.post("test-suites", headers=auth, json={"name": "Catalog contract", "test_ids": ids, **scope}))
    first = finish(service, auth, ok(service.post(f"test-suites/{suite['id']}/execute", headers=auth)))
    assert (first["status"], first["passed"], first["failed"]) == ("failed", 2, 2)
    findings = ok(service.get("bugs", headers=auth, params=scope))
    assert {bug["evidence"]["failed_assertion"]["type"] for bug in findings} == {"json_schema", "status_code"}
    assert all(bug["evidence"]["run_id"] == first["id"] for bug in findings)

    ok(service.patch("projects/" + pid, headers=auth, json={"base_url": "demo://corrected"}))
    second = finish(service, auth, ok(service.post(f"test-runs/{first['id']}/rerun-failed", headers=auth)))
    assert (second["status"], second["passed"], second["failed"]) == ("passed", 2, 0)
    comparison = ok(service.get(f"test-runs/{second['id']}/compare", headers=auth, params={"baseline": first["id"]}))
    assert sum(row["change"] == "recovered" for row in comparison["changes"]) == 2
    analytics = ok(service.get("analytics/overview", headers=auth, params=scope))
    assert (analytics["passed"], analytics["failed"], analytics["coverage"]) == (4, 2, 100)
    assert analytics["trend"]
    assert sum(row["passed"] for row in analytics["trend"]) == 4
    assert sum(row["failed"] for row in analytics["trend"]) == 2
    performance = ok(service.get("analytics/performance", headers=auth, params=scope))
    assert len(performance) == 4 and sum(row["observations"] for row in performance) == 6
    assert sum(row["approved_cases"] for row in ok(service.get("analytics/coverage", headers=auth, params=scope))) == 4
    assert ok(service.get("analytics/flaky", headers=auth, params=scope)) == []
    stream = service.get(f"test-runs/{second['id']}/events", headers=auth)
    assert stream.status_code == 200 and stream.headers["content-type"].startswith("text/event-stream")
    assert '"status": "passed"' in stream.text


def test_workspace_permissions_and_approval_revoked_on_contract_change(service):
    owner = authenticate(service, "owner-quality@example.com")
    other = authenticate(service, "other-quality@example.com")
    pid = project(service, owner)["id"]
    scope = {"project_id": pid}
    specification = """
openapi: 3.1.0
info: {title: Example, version: 1.0}
paths:
  /products:
    get:
      responses:
        '200': {description: Products returned}
"""
    route = f"projects/{pid}/specifications/import"
    imported = ok(service.post(route, headers=owner, json={"content": specification}))
    assert imported["changes"]["added"] == ["GET /products"]
    assert service.get(f"projects/{pid}/endpoints", headers=other).status_code == 404
    assert service.post("tests/generate", json=scope, headers=other).status_code == 404
    row = ok(service.post("tests/generate", json=scope, headers=owner))[0]
    assert service.post(f"tests/{row['id']}/approve", headers=other).status_code == 404
    assert ok(service.post(f"tests/{row['id']}/approve", headers=owner))["status"] == "approved"
    revised = ok(service.post(route, headers=owner, json={"content": specification.replace("200", "201")}))
    assert revised["changes"]["changed"] == ["GET /products"]
    assert ok(service.get(f"tests/{row['id']}", headers=owner))["status"] == "draft"
    assert service.post("test-runs", json=scope, headers=owner).status_code == 422


def test_failed_run_emails_subscribed_workspace_members_once(service, demo_server, monkeypatch):
    monkeypatch.delenv("MAIL_PROVIDER", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("SMTP_FROM", "SentriQ <noreply@example.com>")
    auth = authenticate(service, "alert-owner@example.com")
    assert not ok(service.get("auth/me", headers=auth))["run_alert_emails"]
    catalog = project(service, auth)
    scope = {"project_id": catalog["id"]}
    recipients = {}
    for label in ("subscriber", "opted-out", "outsider"):
        email = f"alert-{label}@example.com"
        member = authenticate(service, email)
        recipients[label] = member
        ok(service.patch("auth/me", headers=member, json={"run_alert_emails": True}))
        if label != "outsider":
            invite = ok(service.post(f"workspaces/{catalog['workspace_id']}/invite", headers=auth,
                                     json={"email": email, "role": "viewer"}))
            ok(service.post("invitations/accept", headers=member, json={"token": invite["token"]}))

    ok(service.post(f"projects/{catalog['id']}/specifications/import", headers=auth, json={"demo": True}))
    cases = ok(service.post("tests/generate", headers=auth, json=scope))
    for case in cases:
        ok(service.post(f"tests/{case['id']}/approve", headers=auth))
    run = finish(service, auth, ok(service.post("test-runs", headers=auth, json=scope)))
    assert (run["status"], run["passed"], run["failed"]) == ("failed", 2, 2)
    ok(service.patch("auth/me", headers=recipients["opted-out"], json={"run_alert_emails": False}))

    dependency = app.dependency_overrides[get_db]()
    try:
        sessions = sessionmaker(next(dependency).get_bind(), expire_on_commit=False)
    finally:
        dependency.close()
    deliver_run_alerts(sessions)
    deliver_run_alerts(sessions)

    outbox = config.STATE_DIR / "outbox"
    [alert] = outbox.glob("*.eml")
    message = BytesParser(policy=policy.default).parsebytes(alert.read_bytes())
    assert str(message["To"]) == "alert-subscriber@example.com"
    assert str(message["Subject"]) == "SentriQ: new bug reports"
    assert run["id"][:8] in message.get_content()
    assert "Results: 2 passed, 2 failed." in message.get_content()
    assert "New bug reports: 2." in message.get_content()
    with sessions() as db:
        deliveries = db.scalars(select(RunAlertDelivery)).all()
        assert sorted((row.status, row.attempts) for row in deliveries) == [("sent", 1), ("skipped", 1)]

    repeated = finish(service, auth, ok(service.post("test-runs", headers=auth, json=scope)))
    assert repeated["status"] == "failed"
    deliver_run_alerts(sessions)
    [failed_alert] = set(outbox.glob("*.eml")) - {alert}
    message = BytesParser(policy=policy.default).parsebytes(failed_alert.read_bytes())
    assert str(message["To"]) == "alert-subscriber@example.com"
    assert str(message["Subject"]) == "SentriQ: test run failed"
    assert "New bug reports: 0." in message.get_content()


def test_postman_import_and_manual_endpoint(service, demo_server):
    auth = authenticate(service, "spec-formats@example.com")
    pid = project(service, auth, base_url="demo://corrected")["id"]
    sample = {
        "info": {"name": "Catalog", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "item": [{"name": "Catalog read", "request": {"method": "GET", "url": {
            "raw": "{{baseUrl}}/products/:sku?locale=en", "path": ["products", ":sku"],
            "variable": [{"key": "sku", "value": "P100"}], "query": [{"key": "locale", "value": "en"}]}},
            "response": [{"code": 200}]}],
    }
    route = f"projects/{pid}/specifications/import"
    endpoint = ok(service.post(route, headers=auth, json={"format": "postman", "content": json.dumps(sample)}))["endpoints"][0]
    assert endpoint["path"] == "/products/{sku}"
    assert endpoint["expected_status"] == 200
    assert all(parameter.get("example") is None for parameter in endpoint["parameters"] if parameter["in"] == "query")
    scope = {"project_id": pid}
    case = ok(service.post("tests/generate", headers=auth, json=scope))[0]
    assert case["request"]["path_params"] == {"sku": "P100"}
    response = ok(service.post("requests/execute", headers=auth, json={
        **scope, "endpoint_id": endpoint["id"], "path_params": case["request"]["path_params"]}))
    assert response["body"]["sku"] == "P100"
    manual = ok(service.post("endpoints", headers=auth, json={
        **scope, "method": "GET", "path": "/store", "summary": "Store details",
        "response_schema": {"type": "object", "required": ["currency"]}}))
    assert manual["response_schema"]["required"] == ["currency"]
    duplicates = service.post("endpoints", headers=auth, json={
        **scope, "method": "GET", "path": "/store", "summary": "Store details"})
    assert duplicates.status_code == 409


def test_workflow_and_due_schedule_share_reviewed_contracts(service, demo_server, monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis-cli -u redis://127.0.0.1:6379/0")
    auth = authenticate(service, "automation-quality@example.com")
    pid = project(service, auth, base_url="demo://corrected")["id"]
    scope = {"project_id": pid}
    ok(service.post(f"projects/{pid}/specifications/import", headers=auth, json={"demo": True}))
    cases = ok(service.post("tests/generate", headers=auth, json=scope))
    catalog = next(case for case in cases if case["path"] == "/products")
    product = next(case for case in cases if case["path"] == "/products/{sku}")
    ids = [case["id"] for case in (catalog, product)]
    for case_id in ids:
        ok(service.post(f"tests/{case_id}/approve", headers=auth))
    workflow = ok(service.post("workflows", headers=auth, json={
        **scope, "name": "First catalog item",
        "steps": [
            {"key": "catalog", "test_id": catalog["id"]},
            {"key": "detail", "test_id": product["id"], "depends_on": ["catalog"], "bindings": [
                {"from_step": "catalog", "field": "0.sku", "section": "path_params", "parameter": "sku"}
            ]},
        ],
    }))
    run = ok(service.post(f"workflows/{workflow['id']}/execute", headers=auth))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        row = next(item for item in ok(service.get("workflow-runs", headers=auth, params=scope)) if item["id"] == run["id"])
        if row["status"] not in ("queued", "running"):
            break
        time.sleep(.08)
    assert row["status"] == "passed"
    assert row["results"][1]["response"]["body"]["sku"] == "P100"

    schedule = ok(service.post("schedules", headers=auth, json={
        **scope, "name": "Catalog schedule", "interval_minutes": 15, "test_ids": ids,
    }))
    dependency = app.dependency_overrides[get_db]()
    db = next(dependency)
    sessions = sessionmaker(db.get_bind(), expire_on_commit=False)
    db.get(Schedule, schedule["id"]).next_at = "2000-01-01T00:00:00+00:00"
    db.commit()
    dependency.close()
    tick(sessions)
    updated = ok(service.get("schedules", headers=auth, params=scope))[0]
    assert updated["enabled"]
    report = finish(service, auth, {"id": updated["last_run_id"]})
    assert (report["status"], report["passed"], report["failed"]) == ("passed", 2, 0)


def test_failed_broker_dispatch_does_not_leave_runs_queued(service, demo_server, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("fixture broker unavailable")

    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setitem(sys.modules, "backend.app.quality_worker", SimpleNamespace(
        run_contracts=SimpleNamespace(apply_async=unavailable),
        celery_app=SimpleNamespace(send_task=unavailable),
    ))
    auth = authenticate(service, "dispatch-quality@example.com")
    pid = project(service, auth)["id"]
    scope = {"project_id": pid}
    ok(service.post("endpoints", headers=auth, json={
        **scope, "method": "GET", "path": "/products", "summary": "List products",
    }))
    case = ok(service.post("tests/generate", headers=auth, json=scope))[0]
    ok(service.post(f"tests/{case['id']}/approve", headers=auth))
    workflow = ok(service.post("workflows", headers=auth, json={
        **scope, "name": "Single contract check", "test_ids": [case["id"]],
    }))

    assert service.post("test-runs", headers=auth, json=scope).status_code == 503
    assert [row["status"] for row in ok(service.get("test-runs", headers=auth, params=scope))] == ["error"]
    assert service.post(f"workflows/{workflow['id']}/execute", headers=auth).status_code == 503
    assert [row["status"] for row in ok(service.get("workflow-runs", headers=auth, params=scope))] == ["error"]
