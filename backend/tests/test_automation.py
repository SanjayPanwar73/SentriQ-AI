import pytest
from pydantic import ValidationError

from backend.app import automation


def test_workflow_requires_earlier_explicit_dependencies():
    with pytest.raises(ValidationError, match="before their consumers"):
        automation.GraphInput(project_id="p", name="Check inventory", steps=[
            {"key": "first", "test_id": "one", "depends_on": ["later"]},
            {"key": "later", "test_id": "two"},
        ])
    graph = automation.GraphInput(project_id="p", name="Read products", test_ids=["one", "two"])
    assert graph.steps[1].depends_on == ["step1"]


def test_conditional_step_and_response_binding(monkeypatch):
    captured = []
    def request(target, endpoint, inputs):
        assert target == "demo://corrected"
        assert endpoint.path == "/products/{sku}"
        captured.append(inputs["path_params"]["sku"])
        return {"status_code": 200, "body": {"sku": "P100"}, "duration_ms": 1, "headers": {}}

    monkeypatch.setattr(automation, "execute_request", request)
    step = automation.Step(key="readProduct", test_id="case", depends_on=["list"], bindings=[
        {"from_step": "list", "field": "0.sku", "section": "path_params", "parameter": "sku"}
    ])
    args = (step, [], {"path": "/products/{sku}", "response_schema": None}, {}, 200, "demo://corrected")
    failed = automation.run_step(*args, {"list": {"status": "failed"}})
    assert failed["status"] == "skipped"
    result = automation.run_step(*args, {"list": {"status": "passed", "response": {"body": [{"sku": "P100"}]}}})
    assert result["status"] == "passed"
    assert captured == ["P100"]
