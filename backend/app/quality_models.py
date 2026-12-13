from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text

from .db import Base, utcnow


def uid():
    return str(uuid4())


def now():
    return datetime.now(timezone.utc).isoformat()


class ProjectRecord:
    id = Column(String(36), primary_key=True, default=uid)
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    created_at = Column(String(40), nullable=False, default=now)


class Endpoint(ProjectRecord, Base):
    __tablename__ = "api_endpoints"
    __table_args__ = (UniqueConstraint("project_id", "method", "path"),)
    method = Column(String(8), nullable=False)
    path = Column(String(512), nullable=False)
    summary = Column(String(180), nullable=False)
    description = Column(Text, nullable=False)
    expected_status = Column(Integer)
    response_schema = Column(JSON)
    parameters = Column(JSON, nullable=False)
    eligibility_reason = Column(Text, default="", nullable=False)
    active = Column(Boolean, default=True, nullable=False)


class TestCase(ProjectRecord, Base):
    __tablename__ = "test_cases"
    endpoint_id = Column(String(36), ForeignKey("api_endpoints.id", ondelete="CASCADE"), index=True, nullable=False)
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    category = Column(String(40), default="contract", nullable=False)
    priority = Column(String(16), default="medium", nullable=False)
    status = Column(String(16), default="draft", nullable=False)
    request = Column(JSON, nullable=False)
    expected_status = Column(Integer, nullable=False)
    assertions = Column(JSON, default=list, nullable=False)
    source = Column(String(120), nullable=False)
    method = Column(String(8), nullable=False)
    path = Column(String(512), nullable=False)


class TestSuite(ProjectRecord, Base):
    __tablename__ = "test_suites"
    name = Column(String(160), nullable=False)
    test_ids = Column(JSON, nullable=False)


class TestRun(ProjectRecord, Base):
    __tablename__ = "test_runs"
    __table_args__ = (Index("uq_project_active_run", "project_id", unique=True,
                            sqlite_where=text("status IN ('queued', 'running')"),
                            postgresql_where=text("status IN ('queued', 'running')")),)
    status = Column(String(16), nullable=False, default="queued", index=True)
    total = Column(Integer, nullable=False)
    passed = Column(Integer, default=0, nullable=False)
    failed = Column(Integer, default=0, nullable=False)
    started_at = Column(String(40))
    finished_at = Column(String(40))
    duration_ms = Column(Float, default=0, nullable=False)
    error = Column(Text)
    target = Column(String(1024), nullable=False)
    plan = Column(JSON, nullable=False)


class RunAlertDelivery(Base):
    __tablename__ = "run_alert_deliveries"
    __table_args__ = (UniqueConstraint("run_id", "user_id"), Index("ix_run_alert_deliveries_pending", "status", "available_at"))
    id = Column(String(36), primary_key=True, default=uid)
    run_id = Column(String(36), ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    finding_ids = Column(JSON, nullable=False, default=list)
    available_at = Column(DateTime, nullable=False, default=utcnow)
    attempts = Column(Integer, nullable=False, default=0)
    status = Column(String(12), nullable=False, default="pending")


class TestResult(ProjectRecord, Base):
    __tablename__ = "test_results"
    run_id = Column(String(36), ForeignKey("test_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    test_id = Column(String(36), nullable=False)
    name = Column(String(160), nullable=False)
    method = Column(String(8), nullable=False)
    path = Column(String(512), nullable=False)
    status = Column(String(16), nullable=False)
    expected_status = Column(Integer, nullable=False)
    actual_status = Column(Integer)
    duration_ms = Column(Float, nullable=False)
    assertions = Column(JSON, nullable=False)
    request = Column(JSON, nullable=False)
    response = Column(JSON)


class Bug(ProjectRecord, Base):
    __tablename__ = "bug_reports"
    __table_args__ = (UniqueConstraint("project_id", "signature"),)
    signature = Column(String(64), nullable=False)
    title = Column(String(240), nullable=False)
    status = Column(String(32), default="open", nullable=False)
    severity = Column(String(16), default="medium", nullable=False)
    method = Column(String(8), nullable=False)
    path = Column(String(512), nullable=False)
    expected = Column(JSON)
    actual = Column(JSON)
    evidence = Column(JSON, nullable=False)
    occurrences = Column(Integer, default=1, nullable=False)


class History(ProjectRecord, Base):
    __tablename__ = "request_history"
    evidence = Column(JSON, nullable=False)


class Specification(ProjectRecord, Base):
    __tablename__ = "api_specifications"
    digest = Column(String(64), nullable=False)
    changes = Column(JSON, nullable=False)
