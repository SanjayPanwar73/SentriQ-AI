"""Workspace-scoped API discovery, contract review, execution and evidence."""
import asyncio
import hashlib
import json
from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from .authentication import audit, limit as rate_limit
from .contracts import PRIVATE, READ_METHODS, bind_path, discover, example_request, invalid, redact
from .db import get_db
from .identity import User, current_user, require_project
from .postman import collection_as_openapi
from .quality_engine import public, run_view, start_run
from .quality_models import Bug, Endpoint, History, Specification, TestCase, TestResult, TestRun, TestSuite, now
from .quality_schemas import BugView, CaseView, EndpointView, ImportView, RequestView, ResultView, RunView, SuiteView
from .transport import SAFE_HEADERS, exchange, execute_request, stored_response
from .variables import expand_variables

router = APIRouter(tags=["API contract testing"])
Db = Annotated[Session, Depends(get_db)]
Actor = Annotated[User, Depends(current_user)]
IdList = Annotated[list[str], Field(min_length=1, max_length=60)]
Name = Annotated[str, Field(min_length=1, max_length=160)]
Priority = Literal["low", "medium", "high"]
InputMap = Annotated[dict[str, str | int | float | bool], Field(max_length=32)]
ACTIVE = {"queued", "running"}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ImportBody(Payload):
    content: str | None = Field(default=None, max_length=800_000)
    demo: bool = False
    format: Literal["openapi", "postman"] = "openapi"

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.content) == self.demo:
            raise ValueError("Select exactly one specification source.")
        return self


class Inputs(Payload):
    params: InputMap = Field(default_factory=dict)
    path_params: InputMap = Field(default_factory=dict)
    headers: InputMap = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded_inputs(self):
        for mapping in (self.params, self.path_params, self.headers):
            if any(len(key) > 80 or PRIVATE.search(key) or len(str(value)) > 512 for key, value in mapping.items()):
                raise ValueError("Inputs must contain short, non-sensitive values.")
        if set(key.lower() for key in self.headers) - SAFE_HEADERS:
            raise ValueError("Use Accept, Accept-Language or If-None-Match headers.")
        return self


class PlaygroundBody(Inputs):
    project_id: str
    endpoint_id: str


class ProjectBody(Payload):
    project_id: str


class GenerateBody(ProjectBody):
    endpoint_ids: IdList | None = None


class Assertion(Payload):
    type: Literal["response_time", "header", "field_exists", "field_equals", "array_length"]
    field: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    expected: str | int | float | bool | None = None

    @model_validator(mode="after")
    def check_expected(self):
        if self.type != "response_time" and (not self.field or PRIVATE.search(self.field)):
            raise ValueError("This assertion requires a non-sensitive field.")
        if self.type == "response_time" and (
            type(self.expected) not in (int, float) or not 0 < self.expected <= 20_000
        ):
            raise ValueError("Enter a response time between 0 and 20,000 ms.")
        if self.type == "array_length" and (type(self.expected) is not int or not 0 <= self.expected <= 20000):
            raise ValueError("Enter an array length between 0 and 20,000.")
        if isinstance(self.expected, str) and len(self.expected) > 512:
            raise ValueError("Expected values must be 512 characters or shorter.")
        return self


class CasePatch(Payload):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=1200)
    priority: Priority | None = None
    expected_status: int | None = Field(default=None, ge=100, le=599)
    request: Inputs | None = None
    assertions: list[Assertion] | None = Field(default=None, max_length=16)
    status: Literal["draft", "rejected"] | None = None


class CaseBody(CasePatch):
    project_id: str
    endpoint_id: str
    name: Name


class RunBody(ProjectBody):
    test_ids: IdList | None = None


class SuiteBody(ProjectBody):
    name: Name
    test_ids: IdList


class BugPatch(Payload):
    status: Literal["open", "in_progress", "resolved", "false_positive", "closed"]


class ManualParameter(Payload):
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,80}$")
    location: Literal["path", "query"]
    required: bool = False
    example: str | int | float | bool | None = None

    def to_openapi(self):
        row = {"name": self.name, "in": self.location, "required": self.location == "path" or self.required}
        if self.example is not None:
            row["example"] = self.example
        return row


class ManualEndpoint(Payload):
    project_id: str
    method: Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    path: str = Field(max_length=512)
    summary: Name
    description: str = Field(default="", max_length=1200)
    expected_status: int = Field(default=200, ge=200, le=299)
    response_schema: dict | bool | None = None
    parameters: list[ManualParameter] = Field(default_factory=list, max_length=32)
    authentication_required: bool = False


def scoped_record(db, user, model, row_id, write=False):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(404, "Record not found.")
    project = require_project(db, user, row.project_id, write)
    return row, project


def project_endpoint(db, project_id, endpoint_id):
    endpoint = db.scalar(select(Endpoint).where(Endpoint.project_id == project_id,
                                              Endpoint.id == endpoint_id, Endpoint.active.is_(True)))
    if endpoint is None:
        raise HTTPException(404, "Endpoint not found in this project.")
    return endpoint


def page(db, model, project_id, limit, offset, *criteria):
    return db.scalars(select(model).where(model.project_id == project_id, *criteria)
                      .order_by(model.created_at.desc(), model.id).limit(limit).offset(offset)).all()


def lock_project(db, project):
    cls = type(project)
    result = db.execute(update(cls).where(cls.id == project.id)
                        .values(name=cls.name, updated_at=cls.updated_at).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise HTTPException(404, "Project not found.")


@router.post("/projects/{project_id}/specifications/import", response_model=ImportView)
def import_spec(project_id: str, body: ImportBody, db: Db, user: Actor):
    project = require_project(db, user, project_id, write=True)
    if body.demo:
        data = exchange("demo://corrected", "GET", "/openapi.json", limit=800_000)
        if data["status_code"] != 200 or not isinstance(data["body"], dict):
            raise HTTPException(502, "The demo did not provide an OpenAPI document.")
        content = json.dumps(data["body"], sort_keys=True)
    else:
        content = body.content
    imported = discover(collection_as_openapi(content) if body.format == "postman" and not body.demo else content)
    # Serialize imports before determining which cases need renewed review.
    lock_project(db, project)
    existing = {(e.method, e.path): e for e in db.scalars(select(Endpoint).where(Endpoint.project_id == project_id))}
    changes = {"added": [], "removed": [], "changed": []}
    refreshed = []
    for spec in imported:
        key = spec["method"], spec["path"]
        previous = existing.pop(key, None)
        if previous is None:
            previous = Endpoint(project_id=project_id, **spec)
            db.add(previous)
            changes["added"].append(" ".join(key))
        else:
            details = ("expected_status", "response_schema", "parameters", "eligibility_reason")
            if not previous.active or any(getattr(previous, k) != spec[k] for k in details):
                changes["changed"].append(" ".join(key))
                db.execute(update(TestCase).where(TestCase.endpoint_id == previous.id,
                           TestCase.status == "approved").values(status="draft"))
            for field, value in spec.items():
                setattr(previous, field, value)
            previous.active = True
        refreshed.append(previous)
    for key, previous in existing.items():
        if previous.active:
            changes["removed"].append(" ".join(key))
            previous.active = False
            db.execute(update(TestCase).where(TestCase.endpoint_id == previous.id,
                       TestCase.status == "approved").values(status="draft"))
    digest = hashlib.sha256(content.encode()).hexdigest()
    latest = db.scalar(select(Specification).where(Specification.project_id == project.id)
                       .order_by(Specification.created_at.desc()).limit(1))
    if latest is None or latest.digest != digest:
        db.add(Specification(project_id=project.id, digest=digest, changes=changes))
        audit(db, user, "specification.imported", project.workspace_id, project.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The project changed during import. Refresh and retry.") from None
    return {"count": len(refreshed), "changes": changes, "endpoints": [public(row) for row in refreshed]}


@router.get("/projects/{project_id}/specifications")
def specifications(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)
    return [public(r) for r in page(db, Specification, project_id, 50, 0)]


@router.get("/projects/{project_id}/endpoints", response_model=list[EndpointView])
def list_endpoints(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)
    return [public(e) for e in db.scalars(select(Endpoint)
            .where(Endpoint.project_id == project_id, Endpoint.active.is_(True)).order_by(Endpoint.path, Endpoint.method))]


@router.get("/endpoints/{endpoint_id}", response_model=EndpointView)
def get_endpoint(endpoint_id: str, db: Db, user: Actor):
    return public(scoped_record(db, user, Endpoint, endpoint_id)[0])


@router.post("/endpoints", status_code=201, response_model=EndpointView)
def create_endpoint(body: ManualEndpoint, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    response = {"description": "Documented success response"}
    if body.response_schema is not None:
        response["content"] = {"application/json": {"schema": body.response_schema}}
    operation = {"summary": body.summary, "description": body.description,
                 "parameters": [p.to_openapi() for p in body.parameters],
                 "responses": {str(body.expected_status): response}}
    if body.authentication_required:
        operation["security"] = [{"manual": []}]
    specification = {"openapi": "3.1.0", "paths": {body.path: {body.method.lower(): operation}}}
    spec = discover(json.dumps(specification))[0]
    lock_project(db, project)
    if db.scalar(select(Endpoint.id).where(Endpoint.project_id == project.id,
                                          Endpoint.path == body.path, Endpoint.method == body.method)):
        raise HTTPException(409, "An endpoint with this method and path already exists.")
    row = Endpoint(project_id=project.id, **spec)
    db.add(row)
    db.commit()
    return public(row)


@router.post("/requests/execute", response_model=RequestView)
def playground(body: PlaygroundBody, request: Request, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    endpoint = project_endpoint(db, project.id, body.endpoint_id)
    rate_limit(db, request, f"contract-playground:{project.id}", 30)
    inputs = expand_variables(db, project, body.model_dump(exclude={"project_id", "endpoint_id"}))
    result = execute_request(project.base_url, endpoint, inputs)
    row = History(project_id=project.id, evidence=stored_response(result))
    db.add(row)
    db.commit()
    return {**redact(result), "id": row.id, "created_at": row.created_at}


@router.get("/requests/history", response_model=list[RequestView])
def history(project_id: str, db: Db, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    require_project(db, user, project_id)
    return [{**row.evidence, "id": row.id, "created_at": row.created_at}
            for row in page(db, History, project_id, limit, offset)]


def validate_request(endpoint, inputs):
    if endpoint.eligibility_reason or endpoint.method not in READ_METHODS:
        invalid(endpoint.eligibility_reason or "Only documented read-only operations are eligible.")
    bind_path(endpoint.path, inputs.get("path_params", {}))
    names = {p["name"] for p in endpoint.parameters if p["in"] == "query"}
    if set(inputs.get("params", {})) - names:
        invalid("Use query parameters defined in the endpoint contract.")


def create_proposal(db, project, endpoint_id, name, description, priority="medium", source="ai"):
    endpoint = project_endpoint(db, project.id, endpoint_id)
    inputs = example_request(endpoint)
    if inputs is None or endpoint.expected_status is None:
        invalid("Add documented parameter examples or create a manual test case.")
    validate_request(endpoint, inputs)
    row = TestCase(project_id=project.id, endpoint_id=endpoint.id, name=name, description=description, priority=priority,
                   request=inputs, expected_status=endpoint.expected_status, method=endpoint.method, path=endpoint.path,
                   source=source)
    db.add(row)
    db.flush()
    return row


@router.post("/tests/generate", response_model=list[CaseView])
def generate(body: GenerateBody, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    lock_project(db, project)
    query = select(Endpoint).where(Endpoint.project_id == project.id, Endpoint.active.is_(True))
    if body.endpoint_ids:
        query = query.where(Endpoint.id.in_(body.endpoint_ids))
    endpoints = db.scalars(query.order_by(Endpoint.path, Endpoint.method).limit(400)).all()
    if body.endpoint_ids and {e.id for e in endpoints} != set(body.endpoint_ids):
        raise HTTPException(404, "One or more endpoints were not found in this project.")
    existing = {row.endpoint_id: row for row in db.scalars(select(TestCase).where(
        TestCase.project_id == project.id, TestCase.source == "openapi").order_by(TestCase.created_at))}
    proposals = []
    for endpoint in endpoints:
        if endpoint.eligibility_reason or example_request(endpoint) is None or endpoint.expected_status is None:
            continue
        row = existing.get(endpoint.id) or create_proposal(db, project, endpoint.id, f"Check {endpoint.method} {endpoint.path}"[:160],
            "Verify the documented success status and response schema using the published parameter examples.", source="openapi")
        proposals.append(row)
    if not proposals:
        invalid("No available operations have an executable contract and documented parameter examples.")
    audit(db, user, "tests.generated", project.workspace_id, project.id)
    db.commit()
    return [public(row) for row in proposals]


@router.post("/tests", status_code=201, response_model=CaseView)
def create_test(body: CaseBody, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    endpoint = project_endpoint(db, project.id, body.endpoint_id)
    inputs = body.request.model_dump() if body.request else example_request(endpoint)
    expected = body.expected_status or endpoint.expected_status
    if inputs is None or expected is None:
        invalid("Supply request values and an expected status.")
    validate_request(endpoint, expand_variables(db, project, inputs))
    row = TestCase(project_id=project.id, endpoint_id=endpoint.id, method=endpoint.method, path=endpoint.path,
                   name=body.name, description=body.description or "", priority=body.priority or "medium",
                   expected_status=expected, request=inputs, source="manual",
                   assertions=[item.model_dump() for item in body.assertions or []])
    db.add(row)
    db.commit()
    return public(row)


@router.get("/tests", response_model=list[CaseView])
def list_tests(project_id: str, db: Db, user: Actor, limit: int = Query(100, ge=1, le=400), offset: int = Query(0, ge=0)):
    require_project(db, user, project_id)
    return [public(r) for r in page(db, TestCase, project_id, limit, offset)]


@router.get("/tests/{case_id}", response_model=CaseView)
def get_test(case_id: str, db: Db, user: Actor):
    return public(scoped_record(db, user, TestCase, case_id)[0])


@router.patch("/tests/{case_id}", response_model=CaseView)
def edit_test(case_id: str, body: CasePatch, db: Db, user: Actor):
    row, project = scoped_record(db, user, TestCase, case_id, write=True)
    fields = body.model_dump(exclude_unset=True, exclude_none=True)
    if "request" in fields:
        validate_request(project_endpoint(db, project.id, row.endpoint_id), expand_variables(db, project, fields["request"]))
    if any(key != "status" for key in fields):
        fields.setdefault("status", "draft")
    for key, value in fields.items():
        setattr(row, key, value)
    db.commit()
    return public(row)


@router.delete("/tests/{case_id}", status_code=204)
def delete_test(case_id: str, db: Db, user: Actor):
    row, project = scoped_record(db, user, TestCase, case_id, write=True)
    for suite in db.scalars(select(TestSuite).where(TestSuite.project_id == project.id)):
        if row.id in suite.test_ids:
            suite.test_ids = [item for item in suite.test_ids if item != row.id]
    db.delete(row)
    db.commit()


@router.post("/tests/{case_id}/approve", response_model=CaseView)
def approve_test(case_id: str, db: Db, user: Actor):
    row, project = scoped_record(db, user, TestCase, case_id, write=True)
    validate_request(project_endpoint(db, project.id, row.endpoint_id), expand_variables(db, project, row.request))
    row.status = "approved"
    audit(db, user, "test.approved", project.workspace_id, case_id)
    db.commit()
    return public(row)


@router.post("/tests/{case_id}/execute", status_code=202, response_model=RunView)
def execute_test(case_id: str, db: Db, user: Actor):
    row, project = scoped_record(db, user, TestCase, case_id, write=True)
    return run_view(db, start_run(db, project, [row.id]))


@router.post("/test-suites", status_code=201, response_model=SuiteView)
def create_suite(body: SuiteBody, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    ids = list(dict.fromkeys(body.test_ids))
    matched = db.scalars(select(TestCase.id).where(TestCase.project_id == project.id,
                        TestCase.id.in_(ids), TestCase.status == "approved")).all()
    if set(matched) != set(ids):
        invalid("Choose approved test cases from this project.")
    row = TestSuite(project_id=project.id, name=body.name, test_ids=ids)
    db.add(row)
    db.commit()
    return public(row)


@router.get("/test-suites", response_model=list[SuiteView])
def list_suites(project_id: str, db: Db, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    require_project(db, user, project_id)
    return [public(r) for r in page(db, TestSuite, project_id, limit, offset)]


@router.post("/test-suites/{suite_id}/execute", status_code=202, response_model=RunView)
def execute_suite(suite_id: str, db: Db, user: Actor):
    suite, project = scoped_record(db, user, TestSuite, suite_id, write=True)
    return run_view(db, start_run(db, project, suite.test_ids))


@router.post("/test-runs", status_code=202, response_model=RunView)
def execute_run(body: RunBody, db: Db, user: Actor):
    project = require_project(db, user, body.project_id, write=True)
    return run_view(db, start_run(db, project, body.test_ids))


@router.get("/test-runs", response_model=list[RunView])
def list_runs(project_id: str, db: Db, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    require_project(db, user, project_id)
    return [run_view(db, r) for r in page(db, TestRun, project_id, limit, offset)]


@router.get("/test-runs/{run_id}", response_model=RunView)
def get_run(run_id: str, db: Db, user: Actor):
    row, _ = scoped_record(db, user, TestRun, run_id)
    return run_view(db, row, details=True)


@router.get("/test-runs/{run_id}/results", response_model=list[ResultView])
def get_results(run_id: str, db: Db, user: Actor):
    return get_run(run_id, db, user)["results"]


@router.get("/test-runs/{run_id}/events")
def events(run_id: str, request: Request, db: Db, user: Actor):
    run, _ = scoped_record(db, user, TestRun, run_id)
    project_id, user_id = run.project_id, user.id
    sessions = sessionmaker(bind=db.get_bind())

    def snapshot():
        with sessions() as conn:
            actor = conn.get(User, user_id)
            row = conn.get(TestRun, run_id)
            if not actor or not row:
                return None
            try:
                require_project(conn, actor, project_id)
            except HTTPException:
                return None
            return run_view(conn, row)

    async def stream():
        previous = None
        for _ in range(70):
            if await request.is_disconnected():
                return
            record = await run_in_threadpool(snapshot)
            if record is None:
                return
            if record != previous:
                yield f"event: run\ndata: {json.dumps(record)}\n\n"
                previous = record
            if record["status"] not in ACTIVE:
                return
            await asyncio.sleep(.75)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/test-runs/{run_id}/cancel", response_model=RunView)
def cancel_run(run_id: str, db: Db, user: Actor):
    row, _ = scoped_record(db, user, TestRun, run_id, write=True)
    db.execute(update(TestRun).where(TestRun.id == run_id, TestRun.status.in_(ACTIVE))
               .values(status="cancelled", finished_at=now()))
    db.commit()
    db.refresh(row)
    return run_view(db, row, details=True)


@router.post("/test-runs/{run_id}/rerun-failed", status_code=202, response_model=RunView)
def rerun_failed(run_id: str, db: Db, user: Actor):
    row, project = scoped_record(db, user, TestRun, run_id, write=True)
    if row.status in ACTIVE:
        raise HTTPException(409, "Wait for the current run to finish.")
    ids = db.scalars(select(TestResult.test_id).where(TestResult.run_id == run_id,
                     TestResult.status.in_(["failed", "error"]))).all()
    return run_view(db, start_run(db, project, ids))


@router.get("/bugs", response_model=list[BugView])
def bugs(project_id: str, db: Db, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    require_project(db, user, project_id)
    return [public(r, {"signature"}) for r in page(db, Bug, project_id, limit, offset)]


@router.get("/bugs/{bug_id}", response_model=BugView)
def get_bug(bug_id: str, db: Db, user: Actor):
    return public(scoped_record(db, user, Bug, bug_id)[0], {"signature"})


@router.patch("/bugs/{bug_id}", response_model=BugView)
def edit_bug(bug_id: str, body: BugPatch, db: Db, user: Actor):
    row, _ = scoped_record(db, user, Bug, bug_id, write=True)
    row.status = body.status
    db.commit()
    return public(row, {"signature"})


@router.get("/analytics/overview")
def analytics(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)

    def count(model, *criteria):
        return db.scalar(select(func.count()).select_from(model).where(model.project_id == project_id, *criteria))

    result_groups = dict(db.execute(select(TestResult.status, func.count()).where(
        TestResult.project_id == project_id).group_by(TestResult.status)).all())
    passed, failed = result_groups.get("passed", 0), result_groups.get("failed", 0)
    errors = result_groups.get("error", 0)
    endpoint_count = count(Endpoint, Endpoint.active.is_(True))
    eligible_count = count(Endpoint, Endpoint.active.is_(True), Endpoint.eligibility_reason == "")
    covered = db.scalar(select(func.count(func.distinct(TestCase.endpoint_id))).join(Endpoint, TestCase.endpoint_id == Endpoint.id)
                        .where(TestCase.project_id == project_id, TestCase.status == "approved",
                               Endpoint.active.is_(True), Endpoint.eligibility_reason == ""))
    trend = defaultdict(lambda: {"passed": 0, "failed": 0})
    day = func.date(TestResult.created_at)
    for date, status, amount in db.execute(
        select(day, TestResult.status, func.count()).where(TestResult.project_id == project_id)
        .group_by(day, TestResult.status).order_by(day.desc()).limit(90)
    ):
        trend[date]["passed" if status == "passed" else "failed"] += amount
    mean_latency = db.scalar(select(func.avg(TestResult.duration_ms)).where(
        TestResult.project_id == project_id, TestResult.actual_status.is_not(None)))
    return {"endpoints": endpoint_count, "tests": count(TestCase), "runs": count(TestRun),
            "bugs": count(Bug, Bug.status.in_(["open", "in_progress"])), "passed": passed, "failed": failed + errors,
            "pass_rate": round(100*passed/(passed+failed+errors), 1) if passed+failed+errors else 0,
            "coverage": round(100*covered/eligible_count, 1) if eligible_count else 0,
            "mean_latency_ms": round(mean_latency, 1) if mean_latency is not None else None,
            "trend": [{"date": d, **values} for d, values in sorted(trend.items())][-30:]}


@router.get("/analytics/performance")
def performance(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)
    average = func.avg(TestResult.duration_ms)
    statement = (select(TestResult.method, TestResult.path, func.count(), average, func.max(TestResult.duration_ms))
                 .where(TestResult.project_id == project_id, TestResult.actual_status.is_not(None))
                 .group_by(TestResult.method, TestResult.path).order_by(average.desc()).limit(30))
    return [{"method": method, "path": path, "observations": observations, "mean_ms": round(mean, 1),
             "max_ms": round(maximum, 1)} for method, path, observations, mean, maximum in db.execute(statement)]


@router.get("/analytics/coverage")
def coverage(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)
    approved = (select(TestCase.endpoint_id, func.count().label("count"))
                .where(TestCase.project_id == project_id, TestCase.status == "approved")
                .group_by(TestCase.endpoint_id).subquery())
    statement = (select(Endpoint, func.coalesce(approved.c.count, 0)).outerjoin(approved, approved.c.endpoint_id == Endpoint.id)
                 .where(Endpoint.project_id == project_id, Endpoint.active.is_(True)).order_by(Endpoint.path, Endpoint.method))
    return [{"id": row.id, "method": row.method, "path": row.path, "eligible": not row.eligibility_reason,
             "eligibility_reason": row.eligibility_reason, "approved_cases": count} for row, count in db.execute(statement)]


@router.get("/analytics/flaky")
def flaky_candidates(project_id: str, db: Db, user: Actor):
    require_project(db, user, project_id)
    recent = page(db, TestRun, project_id, 60, 0, TestRun.status.in_(["passed", "failed"]))
    if not recent:
        return []
    plans = {run.id: (run.target, {item["test_id"]: item for item in run.plan}) for run in recent}
    statement = select(TestResult).where(TestResult.run_id.in_(plans), TestResult.status.in_(["passed", "failed"]))
    grouped = {}
    for result in db.scalars(statement):
        target, items = plans[result.run_id]
        item = items[result.test_id]
        endpoint = item["endpoint"]
        signature = json.dumps([target, item.get("environment"), endpoint.get("response_schema"),
                                item["request"], item["expected_status"], item["assertions"]], sort_keys=True)
        key = (result.test_id, hashlib.sha256(signature.encode()).hexdigest())
        candidate = grouped.setdefault(key, {"test_id": result.test_id, "name": result.name, "target": target,
                                            "passed": 0, "failed": 0})
        candidate[result.status] += 1
    return [row for row in grouped.values() if row["passed"] and row["failed"]]
