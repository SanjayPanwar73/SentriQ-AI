"""Persist a reviewed execution plan, dispatch it, and record observed evidence."""
import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .config import redis_broker_url
from .contracts import checks, redact
from .quality_models import Bug, Endpoint, TestCase, TestResult, TestRun, now, uid
from .run_alerts import queue_run_alerts
from .transport import execute_request, stored_response, target as resolve_target
from .variables import expand_variables

pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sentriq-contract")
log = logging.getLogger(__name__)


def public(row, exclude=()):
    return {col.name: getattr(row, col.name) for col in row.__table__.columns if col.name not in exclude}


def run_view(db, run, details=False):
    result = public(run, {"plan"})
    result["results"] = []
    if details:
        results = db.scalars(select(TestResult).where(TestResult.run_id == run.id).order_by(TestResult.created_at))
        result["results"] = [public(x) for x in results]
    return result


def expire_stalled(db, project_id):
    # A crashed single-process worker cannot resume its in-flight HTTP request.
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=25)).isoformat()
    expired = db.scalars(update(TestRun).where(TestRun.project_id == project_id, TestRun.created_at < cutoff,
        TestRun.status.in_(["running", "queued"])).values(status="error", finished_at=now(),
        error="The worker did not finish within the execution budget.").returning(TestRun.id)).all()
    for run_id in expired:
        queue_run_alerts(db, run_id, project_id)


def start_run(db, project, test_ids=None):
    if str(project.environment).lower() == "production":
        raise HTTPException(403, "Automatic runs are disabled in production environments.")
    resolve_target(project.base_url)
    expire_stalled(db, project.id)
    if db.scalar(select(TestRun.id).where(TestRun.project_id == project.id, TestRun.status.in_(["queued", "running"])).limit(1)):
        raise HTTPException(409, "This project already has an active run.")
    statement = select(TestCase, Endpoint).join(Endpoint, TestCase.endpoint_id == Endpoint.id).where(
        TestCase.project_id == project.id, TestCase.status == "approved", Endpoint.active.is_(True),
        Endpoint.eligibility_reason == "")
    if test_ids is not None:
        statement = statement.where(TestCase.id.in_(test_ids))
    rows = db.execute(statement.order_by(TestCase.created_at, TestCase.id).limit(61)).all()
    if not rows or len(rows) > 60 or (test_ids is not None and {t.id for t, _ in rows} != set(test_ids)):
        raise HTTPException(422, "Select between one and sixty active, approved test cases from this project.")
    plan = [{"test_id": test.id, "name": test.name, "request": test.request, "expected_status": test.expected_status,
             "assertions": test.assertions, "endpoint": public(endpoint), "environment": project.environment}
            for test, endpoint in rows]
    run = TestRun(project_id=project.id, total=len(plan), target=project.base_url, plan=plan)
    db.add(run)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This project already has an active run.") from exc
    run_id = run.id
    try:
        if redis_broker_url():
            from .quality_worker import run_contracts
            run_contracts.apply_async(args=[run_id], retry=False, expires=1500)
        else:
            pool.submit(work, run_id, sessionmaker(bind=db.get_bind(), expire_on_commit=False))
    except Exception as exc:
        changed = db.execute(update(TestRun).where(TestRun.id == run_id, TestRun.status == "queued").values(
            status="error", finished_at=now(), error="The execution queue is unavailable."))
        if changed.rowcount:
            queue_run_alerts(db, run_id, project.id)
        db.commit()
        raise HTTPException(503, "The execution queue is unavailable.") from exc
    return run


def store_bug(db, project_id, result, failed, evidence):
    signature_parts = [result.method, result.path, failed["type"], failed.get("field"), failed["expected"]]
    signature = hashlib.sha256(json.dumps(signature_parts, sort_keys=True).encode()).hexdigest()
    query = select(Bug).where(Bug.project_id == project_id, Bug.signature == signature)
    bug = db.scalar(query)
    created = bug is None
    if not bug:
        bug = Bug(id=uid(), project_id=project_id, signature=signature, title=f"{result.name} · {failed['type']} mismatch"[:240],
                  method=result.method, path=result.path, severity="high" if (result.actual_status or 0) >= 500 else "medium",
                  status="open", occurrences=0)
        db.add(bug)
    elif bug.status in {"resolved", "closed"}:
        bug.status = "open"
    bug.occurrences += 1
    bug.expected, bug.actual = failed["expected"], failed["actual"]
    bug.evidence = {"run_id": result.run_id, "result_id": result.id, "test_id": result.test_id,
                    "failed_assertion": failed, "request": result.request, "response": evidence}
    return bug.id if created else None


def work(run_id, sessions):
    try:
        with sessions.begin() as db:
            claimed = db.execute(update(TestRun).where(TestRun.id == run_id, TestRun.status == "queued")
                                 .values(status="running", started_at=now()))
            if not claimed.rowcount:
                return
            run = db.get(TestRun, run_id)
            project_id, target, plan = run.project_id, run.target, run.plan
        started = time.monotonic()
        for item in plan:
            endpoint = SimpleNamespace(**item["endpoint"])
            try:
                with sessions() as db:
                    if db.scalar(select(TestRun.status).where(TestRun.id == run_id)) != "running":
                        return
                    project_snapshot = SimpleNamespace(id=project_id, base_url=target, environment=item.get("environment", "local"))
                    request = expand_variables(db, project_snapshot, item["request"])
                actual = execute_request(target, endpoint, request)
                assertions = redact(checks(item["expected_status"], endpoint.response_schema, actual, item["assertions"]))
                evidence = stored_response(actual)
                status = "passed" if all(a["passed"] for a in assertions) else "failed"
            except HTTPException as exc:
                assertions, evidence, status = [], {"error": exc.detail}, "error"
            with sessions.begin() as db:
                updated = db.execute(update(TestRun).where(TestRun.id == run_id, TestRun.status == "running")
                    .values(passed=TestRun.passed + int(status == "passed"), failed=TestRun.failed + int(status != "passed"),
                            duration_ms=round((time.monotonic() - started) * 1000, 1)))
                if not updated.rowcount:
                    return
                result = TestResult(project_id=project_id, run_id=run_id, test_id=item["test_id"], name=item["name"],
                    method=endpoint.method, path=endpoint.path, status=status, expected_status=item["expected_status"],
                    actual_status=evidence.get("status_code"), duration_ms=evidence.get("duration_ms", 0),
                    request=redact(item["request"]), response=evidence, assertions=assertions)
                db.add(result)
                db.flush()
                new_findings = []
                for failed in (a for a in assertions if not a["passed"]):
                    finding_id = store_bug(db, project_id, result, failed, evidence)
                    if finding_id:
                        new_findings.append(finding_id)
                if new_findings:
                    queue_run_alerts(db, run_id, project_id, new_findings)
        with sessions.begin() as db:
            run = db.get(TestRun, run_id)
            if run:
                any_errors = db.scalar(select(TestResult.id).where(TestResult.run_id == run_id, TestResult.status == "error").limit(1))
                outcome = "error" if any_errors else "failed" if run.failed else "passed"
                changed = db.execute(update(TestRun).where(TestRun.id == run_id, TestRun.status == "running").values(
                    status=outcome, finished_at=now(),
                    duration_ms=round((time.monotonic() - started) * 1000, 1)))
                if changed.rowcount and outcome != "passed":
                    queue_run_alerts(db, run_id, run.project_id)
    except Exception:
        log.exception("Contract worker failed for run %s", run_id)
        with sessions.begin() as db:
            failed_project = db.scalar(update(TestRun).where(TestRun.id == run_id, TestRun.status.in_(["queued", "running"]))
                .values(status="error", finished_at=now(), error="The execution worker failed before completion.")
                .returning(TestRun.project_id))
            if failed_project:
                queue_run_alerts(db, run_id, failed_project)
