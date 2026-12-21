"""Account, workspace and project APIs and shared permission checks."""

import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config
from .accounts import AuditLog, Invitation, Member, Project, User, Workspace
from .authentication import Actor, Db, Input, Name, audit, digest
from .authentication import current_user as current_user
from .authentication import router as accounts_router
from .db import utcnow

router = APIRouter()
router.include_router(accounts_router)
Roles = Literal["admin", "developer", "viewer"]
Environment = Literal["development", "local", "staging", "production"]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


class WorkspaceInput(Input):
    name: Name


class WorkspaceView(BaseModel):
    id: str
    name: str
    role: str
    created_at: datetime


class Invite(Input):
    email: EmailStr
    role: Roles = "developer"


class Accept(Input):
    token: str = Field(min_length=16, max_length=256)


class RoleInput(Input):
    role: Roles


def validate_base_url(value: str):
    if value in {"demo://faulty", "demo://corrected"}:
        if config.PRODUCTION:
            raise ValueError("Enter an API base URL. Bundled demo targets are for local workspaces only.")
        return value
    try:
        parsed = urlsplit(value)
        port = parsed.port
        if (parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None
                and not parsed.query and not parsed.fragment and port != 0
                and not any(char.isspace() or ord(char) < 32 or char == chr(92) for char in value)):
            return value.rstrip("/")
    except ValueError:
        pass
    raise ValueError("Enter a demo target or an HTTP(S) API base URL without credentials, query parameters or a fragment")


BaseURL = Annotated[str, Field(min_length=1, max_length=2048), AfterValidator(validate_base_url)]


class ProjectCreate(Input):
    workspace_id: str
    name: Name
    description: str = Field(default="", max_length=4000)
    base_url: BaseURL = Field(default="demo://faulty", validate_default=True)
    environment: Environment = "local"


class ProjectPatch(Input):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=4000)
    base_url: BaseURL | None = None
    environment: Environment | None = None


class ProjectView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    name: str
    description: str
    base_url: str
    environment: Environment
    created_at: datetime
    updated_at: datetime


def require_workspace(db: Session, user: User, workspace_id: str, roles: set[str] | None = None):
    member = db.get(Member, (workspace_id, user.id))
    if not member:
        raise HTTPException(404, "Workspace not found")
    if roles is not None and member.role not in roles:
        raise HTTPException(403, "Your workspace role does not permit this action")
    return member


def require_project(db: Session, user: User, project_id: str, write: bool = False) -> Project:
    pair = db.execute(select(Project, Member.role).join(Member, Project.workspace_id == Member.workspace_id)
                      .where(Project.id == project_id, Member.user_id == user.id)).first()
    if not pair:
        raise HTTPException(404, "Project not found")
    project, role = pair
    if write and role == "viewer":
        raise HTTPException(403, "Viewer access is read-only")
    return project


def workspace_view(workspace: Workspace, role: str):
    return WorkspaceView(id=workspace.id, name=workspace.name, role=role, created_at=workspace.created_at)


@router.get("/workspaces", response_model=list[WorkspaceView], tags=["Workspaces"])
def list_workspaces(user: Actor, db: Db, limit: Limit = 100, offset: Offset = 0):
    rows = db.execute(select(Workspace, Member.role).join(Member).where(Member.user_id == user.id)
                      .order_by(Workspace.created_at, Workspace.id).offset(offset).limit(limit))
    return [workspace_view(workspace, role) for workspace, role in rows]


@router.post("/workspaces", response_model=WorkspaceView, status_code=201, tags=["Workspaces"])
def create_workspace(data: WorkspaceInput, user: Actor, db: Db):
    workspace = Workspace(name=data.name)
    db.add(workspace)
    db.flush()
    db.add(Member(workspace_id=workspace.id, user_id=user.id, role="owner"))
    audit(db, user, "workspace.created", workspace.id, workspace.id)
    db.commit()
    return workspace_view(workspace, "owner")


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceView, tags=["Workspaces"])
def get_workspace(workspace_id: str, user: Actor, db: Db):
    member = require_workspace(db, user, workspace_id)
    return workspace_view(db.get(Workspace, workspace_id), member.role)


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceView, tags=["Workspaces"])
def rename_workspace(workspace_id: str, data: WorkspaceInput, user: Actor, db: Db):
    member = require_workspace(db, user, workspace_id, {"owner", "admin"})
    workspace = db.get(Workspace, workspace_id)
    workspace.name = data.name
    audit(db, user, "workspace.renamed", workspace.id, workspace.id)
    db.commit()
    return workspace_view(workspace, member.role)


@router.delete("/workspaces/{workspace_id}", status_code=204, tags=["Workspaces"])
def remove_workspace(workspace_id: str, user: Actor, db: Db):
    require_workspace(db, user, workspace_id, {"owner"})
    audit(db, user, "workspace.deleted", resource_id=workspace_id)
    db.delete(db.get(Workspace, workspace_id))
    db.commit()


@router.get("/workspaces/{workspace_id}/members", tags=["Team"])
def list_members(workspace_id: str, user: Actor, db: Db, limit: Limit = 100, offset: Offset = 0):
    require_workspace(db, user, workspace_id)
    rows = db.execute(select(User, Member.role).join(Member).where(Member.workspace_id == workspace_id)
                      .order_by(User.name, User.id).offset(offset).limit(limit))
    return [{"user_id": row.id, "name": row.name, "email": row.email, "role": role} for row, role in rows]


def manageable_role(actor_role, target_role):
    if target_role == "owner" or (actor_role == "admin" and target_role == "admin"):
        raise HTTPException(403, "This role can only be managed by the workspace owner")


@router.post("/workspaces/{workspace_id}/invite", status_code=201, tags=["Team"])
def invite(workspace_id: str, data: Invite, user: Actor, db: Db):
    actor = require_workspace(db, user, workspace_id, {"owner", "admin"})
    manageable_role(actor.role, data.role)
    email = str(data.email).casefold()
    existing = db.scalar(select(Member).join(User).where(Member.workspace_id == workspace_id, User.email == email))
    if existing:
        raise HTTPException(409, "This account is already a member")
    db.execute(delete(Invitation).where(Invitation.workspace_id == workspace_id, Invitation.email == email))
    token = secrets.token_urlsafe(32)
    row = Invitation(workspace_id=workspace_id, email=email, role=data.role, digest=digest(token),
                     expires_at=utcnow() + timedelta(days=7))
    db.add(row)
    db.flush()
    audit(db, user, "team.invited", workspace_id, row.id)
    db.commit()
    return {"id": row.id, "token": token, "email": email, "role": row.role, "expires_at": row.expires_at}


@router.get("/workspaces/{workspace_id}/invitations", tags=["Team"])
def invitations(workspace_id: str, user: Actor, db: Db, limit: Limit = 100, offset: Offset = 0):
    require_workspace(db, user, workspace_id, {"owner", "admin"})
    rows = db.scalars(select(Invitation).where(Invitation.workspace_id == workspace_id, Invitation.expires_at > utcnow())
                      .order_by(Invitation.expires_at.desc(), Invitation.id).offset(offset).limit(limit))
    return [{"id": row.id, "email": row.email, "role": row.role, "expires_at": row.expires_at} for row in rows]


@router.delete("/workspaces/{workspace_id}/invitations/{invite_id}", status_code=204, tags=["Team"])
def cancel_invite(workspace_id: str, invite_id: str, user: Actor, db: Db):
    actor = require_workspace(db, user, workspace_id, {"owner", "admin"})
    row = db.get(Invitation, invite_id)
    if not row or row.workspace_id != workspace_id:
        raise HTTPException(404, "Invitation not found")
    manageable_role(actor.role, row.role)
    db.delete(row)
    audit(db, user, "team.invitation_cancelled", workspace_id, row.id)
    db.commit()


@router.post("/invitations/accept", response_model=WorkspaceView, tags=["Team"])
def accept_invite(data: Accept, user: Actor, db: Db):
    record = db.execute(delete(Invitation).where(Invitation.digest == digest(data.token),
                        Invitation.email == user.email, Invitation.expires_at > utcnow())
                        .returning(Invitation.workspace_id, Invitation.role)).first()
    if not record:
        raise HTTPException(400, "Invitation is invalid, expired, or belongs to another email")
    workspace_id, role = record
    membership = db.get(Member, (workspace_id, user.id))
    if membership:
        role = membership.role
    else:
        db.add(Member(workspace_id=workspace_id, user_id=user.id, role=role))
    audit(db, user, "team.joined", workspace_id, user.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Membership was changed concurrently") from None
    return workspace_view(db.get(Workspace, workspace_id), role)


def managed_member(db, user, workspace_id, user_id):
    actor = require_workspace(db, user, workspace_id, {"owner", "admin"})
    member = db.get(Member, (workspace_id, user_id))
    if not member:
        raise HTTPException(404, "Member not found")
    manageable_role(actor.role, member.role)
    return actor, member


@router.patch("/workspaces/{workspace_id}/members/{user_id}", tags=["Team"])
def change_role(workspace_id: str, user_id: str, data: RoleInput, user: Actor, db: Db):
    actor, member = managed_member(db, user, workspace_id, user_id)
    manageable_role(actor.role, data.role)
    member.role = data.role
    audit(db, user, "team.role_changed", workspace_id, user_id)
    db.commit()
    return {"user_id": user_id, "role": member.role}


@router.delete("/workspaces/{workspace_id}/members/{user_id}", status_code=204, tags=["Team"])
def remove_member(workspace_id: str, user_id: str, user: Actor, db: Db):
    _, member = managed_member(db, user, workspace_id, user_id)
    db.delete(member)
    audit(db, user, "team.member_removed", workspace_id, user_id)
    db.commit()


@router.get("/workspaces/{workspace_id}/audit", tags=["Workspaces"])
def audit_log(workspace_id: str, user: Actor, db: Db, limit: Limit = 100, offset: Offset = 0):
    require_workspace(db, user, workspace_id, {"owner", "admin"})
    rows = db.scalars(select(AuditLog).where(AuditLog.workspace_id == workspace_id)
                      .order_by(AuditLog.created_at.desc(), AuditLog.id).offset(offset).limit(limit))
    return [{"id": row.id, "action": row.action, "actor_id": row.actor_id,
             "resource_id": row.resource_id, "created_at": row.created_at} for row in rows]


def save_project(db: Session):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Project name is already in use in this workspace") from None


@router.get("/projects", response_model=list[ProjectView], tags=["Projects"])
def list_projects(user: Actor, db: Db, workspace_id: str | None = None, limit: Limit = 100, offset: Offset = 0):
    stmt = select(Project).join(Member, Project.workspace_id == Member.workspace_id).where(Member.user_id == user.id)
    if workspace_id is not None:
        require_workspace(db, user, workspace_id)
        stmt = stmt.where(Project.workspace_id == workspace_id)
    return db.scalars(stmt.order_by(Project.created_at, Project.id).offset(offset).limit(limit)).all()


@router.post("/projects", response_model=ProjectView, status_code=201, tags=["Projects"])
def create_project(data: ProjectCreate, user: Actor, db: Db):
    require_workspace(db, user, data.workspace_id, {"owner", "admin", "developer"})
    project = Project(**data.model_dump())
    db.add(project)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Project name is already in use in this workspace") from None
    audit(db, user, "project.created", project.workspace_id, project.id)
    save_project(db)
    return project


@router.get("/projects/{project_id}", response_model=ProjectView, tags=["Projects"])
def get_project(project_id: str, user: Actor, db: Db):
    return require_project(db, user, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectView, tags=["Projects"])
def update_project(project_id: str, data: ProjectPatch, user: Actor, db: Db):
    project = require_project(db, user, project_id, write=True)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    audit(db, user, "project.updated", project.workspace_id, project.id)
    save_project(db)
    return project


@router.delete("/projects/{project_id}", status_code=204, tags=["Projects"])
def remove_project(project_id: str, user: Actor, db: Db):
    project = require_project(db, user, project_id, write=True)
    require_workspace(db, user, project.workspace_id, {"owner", "admin"})
    audit(db, user, "project.deleted", project.workspace_id, project.id)
    db.delete(project)
    db.commit()
