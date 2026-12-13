import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.app import providers
from backend.app.accounts import Project, Workspace
from backend.app.db import Base, build_engine
from backend.app.github_source import GitHubImport, fetch_snapshot
from backend.app.intelligence import Plan, generation_graph
from backend.app.source_index import FileInput, index_files, search


def test_structured_gateway_validates_data_and_reports_tokens(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "fixture-model")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")

    def reply(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"] == "fixture-key"
        assert b"responseJsonSchema" in request.content
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": '{"cases": []}'}]}}],
            "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 8},
        })

    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        result, usage = providers.structured("Draft contract tests.", {"project": "Store"}, Plan, http)
        assert result.cases == []
        assert (usage["input_tokens"], usage["output_tokens"]) == (42, 8)
        with pytest.raises(HTTPException) as exc:
            providers.structured("Summarize", {"input": "password = 'synthetic-value'"}, Plan, http)
        assert exc.value.status_code == 422


def test_model_proposals_must_reference_a_shortlisted_contract(monkeypatch):
    monkeypatch.setattr(providers, "configuration", lambda: {"configured": True})
    monkeypatch.setattr(providers, "structured", lambda *args: (
        Plan(cases=[{"endpoint_id": "elsewhere", "name": "Check", "description": "Contract", "priority": "low"}]),
        {"provider": "fixture"},
    ))
    catalog = [{"id": "local", "path": "/products", "summary": "List products", "expected_status": 200}]
    with pytest.raises(HTTPException, match="outside the selected contracts"):
        generation_graph.invoke({"instruction": "Verify products", "catalog": catalog})


def test_contract_fallback_keeps_long_endpoint_labels_within_case_limits(monkeypatch):
    monkeypatch.setattr(providers, "configuration", lambda: {"configured": True})

    def reject_input(*args):
        raise providers.ProviderInputError()

    monkeypatch.setattr(providers, "structured", reject_input)
    catalog = [{"id": "local", "path": "/products/" + "a" * 190, "summary": "List products", "expected_status": 200}]
    result = generation_graph.invoke({"instruction": "Verify products", "catalog": catalog})
    assert result["source"] == "contract"
    assert len(result["proposals"][0]["name"]) <= 120
    assert "input budget" in result["notice"]


def test_source_index_is_incremental_and_filters_by_project(tmp_path):
    engine = build_engine(f"sqlite:///{(tmp_path / 'source.db').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        workspace = Workspace(name="Test sources")
        db.add(workspace)
        db.flush()
        projects = [Project(workspace_id=workspace.id, name=name, base_url="demo://faulty") for name in ("A", "B")]
        db.add_all(projects)
        db.flush()
        a, b = projects
        data = [FileInput(path="services/catalog.py", content='def list_catalog():\n    return ["journal"]'),
                FileInput(path="config.py", content='password = "demo-synthetic-secret"'),
                FileInput(path="../outside.py", content="raise RuntimeError()")]
        assert index_files(db, a.id, data, "r1")["indexed"] == 1
        assert index_files(db, a.id, data, "r2")["unchanged"] == 1
        db.commit()
        results = search(db, a.id, "catalog")
        assert [(r["path"], r["start_line"], r["revision"]) for r in results] == [("services/catalog.py", 1, "r2")]
        assert search(db, b.id, "catalog") == []
        index_files(db, a.id, [FileInput(path="archive.py", content="def catalog_inventory():\n    return []")], "r3")
        assert [row["path"] for row in search(db, a.id, "catalog", path="archive.py")] == ["archive.py"]
        assert search(db, b.id, "catalog", path="archive.py") == []
    engine.dispose()


def test_repository_import_uses_a_commit_and_blob_revision():
    import base64
    sha, tree, blob = ("a" * 40, "b" * 40, "c" * 40)
    code = b"def catalog():\n    return []\n"

    def reply(request):
        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == "Bearer fixture"
        path = request.url.path
        if path.endswith("/commits/main"):
            return httpx.Response(200, json={"sha": sha, "commit": {"tree": {"sha": tree}}})
        if path.endswith("/git/trees/" + tree):
            return httpx.Response(200, json={"truncated": False, "tree": [
                {"path": "catalog.py", "mode": "100644", "size": len(code), "sha": blob},
                {"path": ".env", "mode": "100644", "size": 1, "sha": blob},
            ]})
        assert path.endswith("/git/blobs/" + blob)
        return httpx.Response(200, json={"encoding": "base64", "content": base64.b64encode(code).decode()})

    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        revision, files, omitted = fetch_snapshot(GitHubImport(project_id="fixture", repository="a/b", branch="main", token="fixture"), http)
        assert revision == sha
        assert [(f.path, f.content) for f in files] == [("catalog.py", code.decode())]
        assert omitted == 0
