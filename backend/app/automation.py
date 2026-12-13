"""Approved contract workflows, opt-in regression schedules and comparisons."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Literal
import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, FiniteFloat, model_validator
from sqlalchemy import Boolean, Column, ForeignKey, Integer, JSON, String, select, update
from sqlalchemy.orm import Session, sessionmaker

from .config import redis_broker_url
from .contracts import PRIVATE, checks, redact
from .db import Base, SessionLocal, get_db
from .identity import Project, User, current_user, require_project
from .quality_engine import public, start_run
from .quality_models import Endpoint, TestCase, TestResult, TestRun
from .transport import execute_request, stored_response
from .variables import expand_variables

router = APIRouter(tags=["Workflows and regression"])
pool = ThreadPoolExecutor(max_workers=2)
log = logging.getLogger(__name__)


def utc():
    return datetime.now(timezone.utc)


class ProjectItem:
    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)


class Workflow(ProjectItem, Base):
    __tablename__ = "workflows"
    name = Column(String(120), nullable=False)
    steps = Column(JSON, nullable=False)


class WorkflowRun(ProjectItem, Base):
    __tablename__ = "workflow_runs"
    workflow_id = Column(String(36), ForeignKey("workflows.id", ondelete="CASCADE"), index=True, nullable=False)
    status = Column(String(20), nullable=False)
    results = Column(JSON, nullable=False)
    created_at = Column(String(45), default=lambda: utc().isoformat(), nullable=False)


class Schedule(ProjectItem, Base):
    __tablename__ = "scheduled_jobs"
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(120), nullable=False)
    test_ids = Column(JSON, nullable=False)
    interval_minutes = Column(Integer, nullable=False)
    enabled = Column(Boolean, default=True, nullable=False)
    next_at = Column(String(45), index=True, nullable=False)
    last_run_id = Column(String(36))
    last_error = Column(String(300))


class Binding(BaseModel):
    from_step: str
    field: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    section: Literal["params", "path_params"]
    parameter: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")


class Position(BaseModel):
    x: FiniteFloat
    y: FiniteFloat


class Step(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
    test_id: str
    depends_on: list[str] = Field(default_factory=list, max_length=16)
    when: Literal["passed", "failed", "always"] = "passed"
    bindings: list[Binding] = Field(default_factory=list, max_length=8)
    position: Position | None = None


class GraphInput(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=120)
    test_ids: list[str] = Field(default_factory=list, max_length=16)
    steps: list[Step] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def validate_graph(self):
        if not self.steps:
            self.steps = [Step(key=f"step{i+1}", test_id=test_id, depends_on=[f"step{i}"] if i else [])
                          for i, test_id in enumerate(self.test_ids)]
        elif self.test_ids:
            raise ValueError("Supply either test_ids or steps.")
        if not self.steps:
            raise ValueError("Select at least one step.")
        known = set()
        for step in self.steps:
            deps = set(step.depends_on)
            if step.key in known or not deps.issubset(known):
                raise ValueError("Use unique keys and list dependencies before their consumers.")
            for bind in step.bindings:
                if bind.from_step not in deps or PRIVATE.search(bind.field) or PRIVATE.search(bind.parameter):
                    raise ValueError("Bindings must use non-sensitive fields from declared dependencies.")
            known.add(step.key)
        return self


class TimerInput(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=120)
    test_ids: list[str] = Field(min_length=1, max_length=60)
    interval_minutes: int = Field(ge=15, le=43200)


def reviewed(db, project, ids):
    if project.environment.lower() == "production":
        raise HTTPException(403, "Workflows and schedules require a non-production project.")
    rows = db.execute(select(TestCase, Endpoint).join(Endpoint, Endpoint.id == TestCase.endpoint_id)
                      .where(TestCase.id.in_(ids), TestCase.status == "approved", Endpoint.active.is_(True),
                             Endpoint.eligibility_reason == "", Endpoint.project_id == project.id,
                             TestCase.project_id == project.id)).all()
    if {test.id for test, _ in rows} != set(ids):
        raise HTTPException(422, "Select approved, active tests from this project.")
    return {test.id: (test, endpoint) for test, endpoint in rows}


@router.get("/workflows")
def workflows(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    return db.scalars(select(Workflow).where(Workflow.project_id == project_id).order_by(Workflow.name).limit(100)).all()


@router.post("/workflows", status_code=201)
def save_workflow(body: GraphInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = require_project(db, user, body.project_id, write=True)
    reviewed(db, project, [s.test_id for s in body.steps])
    graph = Workflow(project_id=project.id, name=body.name, steps=[s.model_dump() for s in body.steps])
    db.add(graph)
    db.commit()
    return graph


def run_step(step, assertions, endpoint, inputs, expected_status, target, earlier):
    deps = [earlier[key]["status"] for key in step.depends_on]
    if deps and step.when != "always":
        allow = all(s == "passed" for s in deps) if step.when == "passed" else "failed" in deps
        if not allow:
            return {"key": step.key, "test_id": step.test_id, "status": "skipped"}
    try:
        for bind in step.bindings:
            value = earlier[bind.from_step]["response"]["body"]
            for part in bind.field.split("."):
                value = value[int(part)] if isinstance(value, list) and part.isdecimal() else value[part]
            if not isinstance(value, (str, int, float, bool)) or len(str(value)) > 128 or value == "[redacted]":
                raise ValueError
            inputs.setdefault(bind.section, {})[bind.parameter] = str(value)
        actual = execute_request(target, SimpleNamespace(**endpoint), inputs)
        evidence = checks(expected_status, endpoint["response_schema"], actual, assertions)
        return {"key": step.key, "test_id": step.test_id, "status": "passed" if all(a["passed"] for a in evidence) else "failed",
                "assertions": redact(evidence), "response": stored_response(actual)}
    except (HTTPException, KeyError, IndexError, TypeError, ValueError) as exc:
        return {"key": step.key, "test_id": step.test_id, "status": "error",
                "error": str(exc.detail) if isinstance(exc, HTTPException) else "A workflow variable could not be extracted."}


def run_graph(run_id, session_factory=SessionLocal):
    previous = {}
    try:
        with session_factory.begin() as db:
            claimed = db.execute(update(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.status == "queued")
                                 .values(status="running"))
            if claimed.rowcount != 1:
                return
            run = db.get(WorkflowRun, run_id)
            workflow = db.get(Workflow, run.workflow_id)
            project = db.get(Project, run.project_id)
            steps = [Step(**s) for s in workflow.steps]
            selected = reviewed(db, project, [s.test_id for s in steps])
            plans = {s.key: (s, selected[s.test_id][0].assertions, public(selected[s.test_id][1]),
                             expand_variables(db, project, selected[s.test_id][0].request),
                             selected[s.test_id][0].expected_status, project.base_url) for s in steps}
        with ThreadPoolExecutor(max_workers=2) as executor:
            while plans:
                ready = [key for key, plan in plans.items() if set(plan[0].depends_on).issubset(previous)]
                futures = {key: executor.submit(run_step, *plans.pop(key), previous.copy()) for key in ready}
                for key, future in futures.items():
                    previous[key] = future.result()
                    with session_factory.begin() as db:
                        db.execute(update(WorkflowRun).where(WorkflowRun.id == run_id).values(results=list(previous.values())))
        states = [row["status"] for row in previous.values()]
        final = "error" if "error" in states else "failed" if "failed" in states else "passed"
    except Exception:
        log.exception("Workflow execution failed for %s", run_id)
        final = "error"
    with session_factory.begin() as db:
        db.execute(update(WorkflowRun).where(WorkflowRun.id == run_id).values(status=final))


@router.post("/workflows/{workflow_id}/execute", status_code=202)
def execute(workflow_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    graph = db.get(Workflow, workflow_id)
    if not graph:
        raise HTTPException(404, "Workflow not found.")
    project = require_project(db, user, graph.project_id, write=True)
    reviewed(db, project, [s["test_id"] for s in graph.steps])
    # Acquire the project write lock on SQLite as well as PostgreSQL.
    db.execute(update(Project).where(Project.id == project.id).values(updated_at=Project.updated_at))
    db.execute(update(WorkflowRun).where(WorkflowRun.project_id == project.id, WorkflowRun.status.in_(["queued", "running"]),
               WorkflowRun.created_at < (utc()-timedelta(minutes=15)).isoformat()).values(status="error"))
    if db.scalar(select(WorkflowRun.id).where(WorkflowRun.project_id == project.id, WorkflowRun.status.in_(["queued", "running"]))):
        raise HTTPException(409, "A workflow is already running in this project.")
    run = WorkflowRun(workflow_id=graph.id, project_id=project.id, status="queued", results=[])
    db.add(run)
    db.commit()
    run_id = run.id
    try:
        if redis_broker_url():
            from .quality_worker import celery_app
            celery_app.send_task("sentriq.workflow", args=[run_id], retry=False, expires=900)
        else:
            pool.submit(run_graph, run_id, sessionmaker(bind=db.get_bind(), expire_on_commit=False))
    except Exception:
        db.execute(update(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.status == "queued").values(status="error"))
        db.commit()
        raise HTTPException(503, "The workflow queue is unavailable.") from None
    return run


@router.get("/workflow-runs")
def workflow_runs(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    return db.scalars(select(WorkflowRun).where(WorkflowRun.project_id == project_id)
                      .order_by(WorkflowRun.created_at.desc()).limit(50)).all()


@router.get("/schedules")
def schedules(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    return db.scalars(select(Schedule).where(Schedule.project_id == project_id).limit(100)).all()


@router.post("/schedules", status_code=201)
def schedule(body: TimerInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = require_project(db, user, body.project_id, write=True)
    reviewed(db, project, body.test_ids)
    row = Schedule(**body.model_dump(), user_id=user.id, next_at=(utc()+timedelta(minutes=body.interval_minutes)).isoformat())
    db.add(row)
    db.commit()
    return row


@router.delete("/schedules/{schedule_id}", status_code=204)
def unschedule(schedule_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.get(Schedule, schedule_id)
    if not row:
        raise HTTPException(404, "Schedule not found.")
    require_project(db, user, row.project_id, write=True)
    db.delete(row)
    db.commit()


def tick(sessions=SessionLocal):
    moment = utc()
    with sessions() as db:
        due = db.execute(select(Schedule.id, Schedule.next_at, Schedule.interval_minutes)
                         .where(Schedule.enabled.is_(True), Schedule.next_at <= moment.isoformat()).limit(50)).all()
    for id_, old_due, interval in due:
        with sessions() as db:
            claim = db.execute(update(Schedule).where(Schedule.id == id_, Schedule.next_at == old_due,
                Schedule.enabled.is_(True)).values(next_at=(moment+timedelta(minutes=interval)).isoformat()))
            db.commit()
            if not claim.rowcount:
                continue
            row = db.get(Schedule, id_)
            if not row:
                continue
            try:
                owner = db.get(User, row.user_id)
                if not owner:
                    continue
                project = require_project(db, owner, row.project_id, write=True)
                run = start_run(db, project, row.test_ids)
                row.last_error, row.last_run_id = None, run.id
            except HTTPException as exc:
                row.last_error = str(exc.detail)[:300]
                if exc.status_code in (403, 404, 422):
                    row.enabled = False
            db.commit()


@router.get("/test-runs/{run_id}/compare")
def comparison(run_id: str, baseline: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run, other = db.get(TestRun, run_id), db.get(TestRun, baseline)
    if not run or not other or run.project_id != other.project_id:
        raise HTTPException(404, "Both runs must belong to the same project.")
    require_project(db, user, run.project_id)
    def results(id_):
        return {r.test_id: r for r in db.scalars(select(TestResult).where(TestResult.run_id == id_))}
    previous, current = results(other.id), results(run.id)
    changes = []
    for id_ in sorted(set(previous) | set(current)):
        before = previous[id_].status if id_ in previous else None
        after = current[id_].status if id_ in current else None
        label = ("added" if before is None else "omitted" if after is None else "new_failure" if before == "passed" and after != "passed"
                 else "recovered" if after == "passed" and before != "passed" else "known_failure" if after != "passed" else "stable")
        changes.append({"test_id": id_, "name": (current.get(id_) or previous[id_]).name,
                        "before": before, "after": after, "change": label})
    return {"baseline": baseline, "run_id": run_id, "changes": changes}
