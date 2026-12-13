"""Project environment variables are encrypted and bound to one API target."""

import re
from datetime import datetime
from typing import Annotated

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, HTTPException, Path
from pydantic import Field
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .authentication import Actor, Db, Input, audit
from .config import encryption_cipher
from .db import Base, uid, utcnow
from .identity import require_project, require_workspace

router = APIRouter(tags=["Environment variables"])
IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_]{0,63}"
VariableName = Annotated[str, Path(pattern=f"^{IDENTIFIER}$")]
TEMPLATE = re.compile(r"\{\{(" + IDENTIFIER + r")\}\}")


class Variable(Base):
    __tablename__ = "environment_variables"
    __table_args__ = (UniqueConstraint("project_id", "environment", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    environment: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(2048))
    name: Mapped[str] = mapped_column(String(64))
    secret: Mapped[bool]
    ciphertext: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class VariableValue(Input):
    value: str = Field(min_length=1, max_length=512)
    secret: bool = True


def metadata(row):
    return {"name": row.name, "secret": row.secret, "environment": row.environment, "target": row.target,
            "updated_at": row.updated_at}


def variable_query(project):
    return select(Variable).where(Variable.project_id == project.id, Variable.environment == project.environment)


@router.get("/projects/{project_id}/variables")
def list_variables(project_id: str, user: Actor, db: Db):
    project = require_project(db, user, project_id)
    return [metadata(row) for row in db.scalars(variable_query(project).order_by(Variable.name))]


@router.put("/projects/{project_id}/variables/{name}")
def put_variable(project_id: str, name: VariableName, data: VariableValue, user: Actor, db: Db):
    project = require_project(db, user, project_id, write=True)
    require_workspace(db, user, project.workspace_id, {"owner", "admin"})
    if any(ord(char) < 32 or ord(char) == 127 for char in data.value):
        raise HTTPException(422, "Variable values must fit on one line")
    row = db.scalar(variable_query(project).where(Variable.name == name))
    if row is None:
        row = Variable(project_id=project.id, name=name, environment=project.environment)
        db.add(row)
    row.secret = data.secret
    row.target = project.base_url
    row.ciphertext = encryption_cipher().encrypt(data.value.encode()).decode("ascii")
    audit(db, user, "environment.variable_updated", project.workspace_id, project.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The variable was changed concurrently. Refresh and retry.") from None
    return metadata(row)


@router.delete("/projects/{project_id}/variables/{name}", status_code=204)
def remove_variable(project_id: str, name: VariableName, user: Actor, db: Db):
    project = require_project(db, user, project_id, write=True)
    require_workspace(db, user, project.workspace_id, {"owner", "admin"})
    row = db.scalar(variable_query(project).where(Variable.name == name))
    if row is None:
        raise HTTPException(404, "Variable not found")
    db.delete(row)
    audit(db, user, "environment.variable_deleted", project.workspace_id, project.id)
    db.commit()


def expand_variables(db, project, inputs: dict):
    """Expand only non-sensitive values in parameter fields. Persistence keeps the templates."""
    output = dict(inputs)
    cipher = None
    for section in ("params", "path_params", "headers"):
        if section not in inputs:
            continue
        result = {}
        for name, value in inputs[section].items():
            match = TEMPLATE.fullmatch(value) if isinstance(value, str) else None
            if match:
                row = db.scalar(variable_query(project).where(Variable.name == match.group(1),
                                Variable.target == project.base_url))
                if not row:
                    raise HTTPException(422, "Variable is unavailable for this environment and target")
                if row.secret:
                    raise HTTPException(422, "Secret variables cannot be interpolated into request fields")
                cipher = cipher or encryption_cipher()
                try:
                    value = cipher.decrypt(row.ciphertext).decode()
                except InvalidToken:
                    raise HTTPException(503, "The configured key cannot decrypt this environment's variables") from None
            elif isinstance(value, str) and ("{{" in value or "}}" in value):
                raise HTTPException(422, "A variable reference must occupy an entire field")
            result[name] = value
        output[section] = result
    return output
