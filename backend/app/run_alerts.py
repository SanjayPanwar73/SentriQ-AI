"""Deliver one email per run to subscribed members of its workspace."""
from datetime import timedelta

from sqlalchemy import select, update

from . import config
from .accounts import Member, Project, RunAlertSubscription, User, Workspace
from .db import SessionLocal, utcnow
from .mail import send_email
from .quality_models import RunAlertDelivery, TestRun

MAX_ATTEMPTS = 3
RETRY_DELAY = timedelta(minutes=2)
TERMINAL = ("failed", "error", "passed", "cancelled")


def queue_run_alerts(db, run_id: str, project_id: str, finding_ids: list[str] | None = None) -> None:
    recipients = db.scalars(select(RunAlertSubscription.user_id)
        .join(Member, Member.user_id == RunAlertSubscription.user_id)
        .join(Project, Project.workspace_id == Member.workspace_id)
        .where(Project.id == project_id)).all()
    if not recipients:
        return

    existing = {row.user_id: row for row in db.scalars(
        select(RunAlertDelivery).where(RunAlertDelivery.run_id == run_id))}
    for user_id in recipients:
        row = existing.get(user_id)
        if row is None:
            db.add(RunAlertDelivery(run_id=run_id, user_id=user_id, finding_ids=finding_ids or []))
        elif finding_ids:
            row.finding_ids = list(dict.fromkeys([*row.finding_ids, *finding_ids]))


def deliver_run_alerts(sessions=SessionLocal) -> None:
    moment = utcnow()
    pending = (RunAlertDelivery.status == "pending", RunAlertDelivery.available_at <= moment)
    with sessions.begin() as db:
        db.execute(update(RunAlertDelivery).where(*pending, RunAlertDelivery.attempts >= MAX_ATTEMPTS)
                   .values(status="failed"))
        due = db.scalars(select(RunAlertDelivery.id).join(TestRun)
            .where(*pending, TestRun.status.in_(TERMINAL))
            .order_by(RunAlertDelivery.available_at, RunAlertDelivery.id).limit(5)).all()

    for delivery_id in due:
        with sessions.begin() as db:
            attempt = db.scalar(update(RunAlertDelivery).where(RunAlertDelivery.id == delivery_id, *pending)
                .values(attempts=RunAlertDelivery.attempts + 1, available_at=utcnow() + RETRY_DELAY)
                .returning(RunAlertDelivery.attempts))
        if attempt is None:
            continue

        with sessions() as db:
            # Recheck both subscription and access, which can change while a delivery is pending.
            recipient = db.execute(select(User.email, Workspace.name, Project.name, TestRun, RunAlertDelivery.finding_ids)
                .select_from(RunAlertDelivery).join(TestRun).join(Project, Project.id == TestRun.project_id)
                .join(Workspace, Workspace.id == Project.workspace_id)
                .join(Member, (Member.workspace_id == Workspace.id) & (Member.user_id == RunAlertDelivery.user_id))
                .join(User, User.id == Member.user_id)
                .join(RunAlertSubscription, RunAlertSubscription.user_id == User.id)
                .where(RunAlertDelivery.id == delivery_id)).one_or_none()
            if recipient is not None:
                email, workspace, project, run, finding_ids = recipient
                body = (f"Test run {run.id[:8]} for {project} in {workspace} finished with status: {run.status}.\n"
                        f"Results: {run.passed} passed, {run.failed} failed.\n"
                        f"New bug reports: {len(finding_ids)}.\n\n"
                        f"Open SentriQ: {config.FRONTEND_URL.rstrip('/')}/\n"
                        "You can change this preference in Settings > Profile.\n")
                subject = "SentriQ: new bug reports" if finding_ids else f"SentriQ: test run {run.status}"

        status = "skipped"
        if recipient is not None:
            sent = send_email(email, subject, body, purpose="Run alert", delivery_id=delivery_id)
            status = "sent" if sent else "failed" if attempt == MAX_ATTEMPTS else "pending"
        with sessions.begin() as db:
            db.execute(update(RunAlertDelivery).where(RunAlertDelivery.id == delivery_id,
                       RunAlertDelivery.attempts == attempt).values(status=status))
