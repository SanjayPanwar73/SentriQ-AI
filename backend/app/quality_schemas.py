"""Public evidence and contract response models."""
from typing import Any

from pydantic import BaseModel


class ProjectEvidence(BaseModel):
    id: str
    project_id: str
    created_at: str


class EndpointView(ProjectEvidence):
    method: str
    path: str
    summary: str
    description: str
    expected_status: int | None
    response_schema: dict | bool | None
    parameters: list[dict]
    eligibility_reason: str
    active: bool


class ImportView(BaseModel):
    count: int
    changes: dict[str, list[str]]
    endpoints: list[EndpointView]


class CaseView(ProjectEvidence):
    endpoint_id: str
    name: str
    description: str
    category: str
    priority: str
    status: str
    expected_status: int
    request: dict
    assertions: list[dict]
    source: str
    method: str
    path: str


class SuiteView(ProjectEvidence):
    name: str
    test_ids: list[str]


class ResultView(ProjectEvidence):
    run_id: str
    test_id: str
    name: str
    method: str
    path: str
    status: str
    expected_status: int
    actual_status: int | None
    duration_ms: float
    assertions: list[dict]
    request: dict
    response: dict | None


class RunView(ProjectEvidence):
    status: str
    total: int
    passed: int
    failed: int
    started_at: str | None
    finished_at: str | None
    duration_ms: float
    error: str | None
    target: str
    results: list[ResultView]


class BugView(ProjectEvidence):
    title: str
    status: str
    severity: str
    method: str
    path: str
    expected: Any
    actual: Any
    evidence: dict
    occurrences: int


class RequestView(BaseModel):
    id: str
    created_at: str
    method: str
    path: str
    status_code: int
    duration_ms: float
    headers: dict[str, str]
    body: Any
