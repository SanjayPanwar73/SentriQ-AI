"""Project intelligence: retrieve facts, draft constrained proposals, then await human review."""

import difflib
import re
from datetime import datetime, timezone
from typing import Literal, TypedDict
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import automation, providers
from .ai_limits import reserve_ai_request
from .contracts import example_request
from .db import Base, get_db
from .github_source import GitHubImport, fetch_snapshot
from .identity import User, current_user, require_project
from .quality import Bug, Endpoint, TestCase, create_proposal
from .source_index import FileInput, SourceFile, index_files, search, tokens

router = APIRouter(tags=["Intelligence"])
router.include_router(automation.router)


def now():
    return datetime.now(timezone.utc)


def uid():
    return str(uuid4())


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(40))
    steps: Mapped[list] = mapped_column(JSON)
    usage: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Message(Base):
    __tablename__ = "ai_messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Repository(Base):
    __tablename__ = "repositories"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), unique=True)
    repository: Mapped[str] = mapped_column(String(202))
    branch: Mapped[str] = mapped_column(String(128))
    revision: Mapped[str] = mapped_column(String(100))


class ProjectRequest(BaseModel):
    project_id: str


class IndexRequest(ProjectRequest):
    files: list[FileInput] = Field(min_length=1, max_length=64)


class SearchRequest(ProjectRequest):
    query: str = Field(min_length=2, max_length=2000)
    path: str | None = Field(default=None, max_length=300)


class ChatRequest(ProjectRequest):
    message: str = Field(min_length=2, max_length=2000)


class GenerationRequest(ProjectRequest):
    instruction: str = Field(min_length=3, max_length=1500)


class Proposal(BaseModel):
    endpoint_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)
    priority: Literal["high", "medium", "low"]


class Plan(BaseModel):
    cases: list[Proposal] = Field(max_length=8)


class Answer(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)


class Edit(BaseModel):
    source_number: int = Field(ge=1, le=5)
    original: str = Field(min_length=1, max_length=1500)
    replacement: str = Field(max_length=2000)
    reasoning: str = Field(min_length=1, max_length=800)


class Generation(TypedDict, total=False):
    instruction: str
    catalog: list[dict]
    proposals: list[dict]
    source: str
    usage: dict
    notice: str


def shortlist(state: Generation):
    wanted = set(tokens(state["instruction"])) - {"get", "the", "test", "check", "api", "verify", "response", "schema"}
    def rank(item):
        return len(wanted & set(tokens(item["path"] + " " + item["summary"])))
    return {"catalog": sorted(state["catalog"], key=rank, reverse=True)[:60]}


def draft(state: Generation):
    records = state["catalog"]
    if not records:
        return {"proposals": [], "source": "contract", "usage": {}}
    notice = ""
    if providers.configuration()["configured"]:
        try:
            plan, usage = providers.structured(
                "Select documented GET endpoints relevant to the objective. Propose names and descriptions for "
                "their specified success-status and schema checks. Return an empty list if none match.",
                {"instruction": providers.clean(state["instruction"]), "contracts": records}, Plan)
            return {"proposals": [item.model_dump() for item in plan.cases], "source": usage["provider"], "usage": usage}
        except (providers.ProviderUnavailable, providers.ProviderInputError) as error:
            notice = f"{error.detail} SentriQ matched the objective against the imported contracts."
    wanted = set(tokens(state["instruction"])) - {"get", "the", "test", "tests", "check", "api", "verify", "response", "schema"}
    general = bool(wanted & {"all", "every", "each"})
    proposals = [
        {"endpoint_id": row["id"], "name": ("Verify " + row["path"] + " contract")[:120],
         "description": "Check the success status and response schema declared by the imported specification.", "priority": "medium"}
        for row in records if general or wanted.intersection(tokens(row["path"] + " " + row["summary"]))
    ]
    return {"proposals": proposals[:8], "source": "contract", "usage": {}, "notice": notice}


def validate(state: Generation):
    ids = {row["id"] for row in state["catalog"]}
    seen = set()
    result = []
    for item in state["proposals"]:
        if item["endpoint_id"] not in ids:
            raise HTTPException(502, "The provider referenced an endpoint outside the selected contracts.")
        if item["endpoint_id"] not in seen:
            result.append(item)
            seen.add(item["endpoint_id"])
    return {"proposals": result}


builder = StateGraph(Generation)
for name, node in [("discover", shortlist), ("draft", draft), ("validate", validate)]:
    builder.add_node(name, node)
builder.add_edge(START, "discover")
builder.add_edge("discover", "draft")
builder.add_edge("draft", "validate")
builder.add_edge("validate", END)
generation_graph = builder.compile()


def record(db, project_id, kind, source, steps, usage=None):
    db.add(AgentRun(project_id=project_id, kind=kind, source=source, steps=steps, usage=usage or {}))


@router.get("/ai/status")
def status(user: User = Depends(current_user)):
    return providers.configuration()


@router.post("/ai/natural-language-test")
def generate(body: GenerationRequest, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = require_project(db, user, body.project_id, write=True)
    endpoints = db.scalars(select(Endpoint).where(Endpoint.project_id == project.id, Endpoint.method == "GET",
                                                  Endpoint.active.is_(True), Endpoint.eligibility_reason == "")
                           .order_by(Endpoint.path).limit(400)).all()
    catalog = [{"id": row.id, "path": row.path[:200], "summary": providers.clean(row.summary or "")[:120],
                "expected_status": row.expected_status} for row in endpoints if row.expected_status and example_request(row) is not None]
    if catalog and providers.configuration()["configured"]:
        reserve_ai_request(db, user.id)
    result = generation_graph.invoke({"instruction": body.instruction, "catalog": catalog}, {"recursion_limit": 6})
    cases = []
    for item in result["proposals"]:
        case = create_proposal(db, project, **item, source=result["source"])
        cases.append({"id": case.id, "name": case.name, "status": case.status, "endpoint_id": case.endpoint_id})
    record(db, project.id, "test_generation", result["source"], ["discover", "draft", "validate", "await_review"], result["usage"])
    db.commit()
    return {"cases": cases, "source": result["source"], "notice": result.get("notice", "")}


@router.get("/ai/agent-runs")
def agent_runs(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    return db.scalars(select(AgentRun).where(AgentRun.project_id == project_id).order_by(AgentRun.created_at.desc()).limit(100)).all()


@router.get("/repositories/files")
def files(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    return db.scalars(select(SourceFile).where(SourceFile.project_id == project_id).order_by(SourceFile.path)).all()


@router.post("/repositories/index")
def index(body: IndexRequest, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, body.project_id, write=True)
    result = index_files(db, body.project_id, body.files, "uploaded")
    db.commit()
    return result


@router.post("/repositories/search")
def lookup(body: SearchRequest, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, body.project_id)
    return search(db, body.project_id, body.query, path=body.path)


@router.post("/repositories/connect")
def github(body: GitHubImport, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, body.project_id, write=True)
    revision, source_files, omitted = fetch_snapshot(body)
    result = index_files(db, body.project_id, source_files, revision, replace=True)
    row = db.scalar(select(Repository).where(Repository.project_id == body.project_id))
    if row is None:
        row = Repository(project_id=body.project_id)
        db.add(row)
    row.repository, row.branch, row.revision = body.repository, body.branch, revision
    db.commit()
    return {**result, "repository": row.repository, "branch": row.branch, "revision": row.revision, "omitted": omitted}


@router.get("/ai/chat")
def messages(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, project_id)
    rows = db.scalars(select(Message).where(Message.project_id == project_id, Message.user_id == user.id)
                      .order_by(Message.created_at.desc(), Message.id.desc()).limit(60)).all()
    return list(reversed(rows))


def context(db, project_id, question):
    active_endpoints = (Endpoint.project_id == project_id, Endpoint.active.is_(True))
    endpoints = db.scalars(select(Endpoint).where(*active_endpoints).order_by(Endpoint.path, Endpoint.method).limit(100)).all()
    bugs = db.scalars(select(Bug).where(Bug.project_id == project_id).order_by(Bug.created_at.desc()).limit(15)).all()
    snippets = search(db, project_id, question, 3)
    facts = {"endpoint_count": db.scalar(select(func.count()).select_from(Endpoint).where(*active_endpoints)),
             "test_count": db.scalar(select(func.count()).select_from(TestCase).where(TestCase.project_id == project_id)),
             "recent_bugs": [{"title": providers.clean(b.title), "status": b.status, "path": b.path} for b in bugs],
             "endpoints": [{"method": e.method, "path": e.path} for e in endpoints]}
    sources = ["Project API explorer", "Test cases"]
    if bugs:
        sources.append("Bug reports")
    for snippet in snippets:
        sources.append(f"{snippet['path']}:{snippet['start_line']}-{snippet['end_line']}")
    return facts, snippets, sources


@router.post("/ai/chat")
def chat(body: ChatRequest, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, user, body.project_id)
    question = providers.clean(body.message)
    facts, snippets, sources = context(db, body.project_id, question)
    usage = {}
    provider_issue = ""
    answer = ""
    if providers.configuration()["configured"]:
        reserve_ai_request(db, user.id)
        try:
            reply, usage = providers.structured("Answer using only project facts and relevant code. Cite the provided sources.",
                {"question": question, "facts": facts, "sources": sources, "code": [s["excerpt"][:1200] for s in snippets]}, Answer)
            answer = reply.answer
        except (providers.ProviderUnavailable, providers.ProviderInputError) as error:
            provider_issue = error.detail
    if not answer:
        answer = f"This project has {facts['endpoint_count']} imported endpoints and {facts['test_count']} test cases."
        if facts["recent_bugs"]:
            answer += "\nRecent findings:\n" + "\n".join(f"• {b['title']} ({b['status']})" for b in facts["recent_bugs"][:5])
        if snippets:
            answer += "\nMatching source locations:\n" + "\n".join(s for s in sources if ":" in s)
        footer = provider_issue or "Configure a model for conversational analysis."
        answer += f"\nThis summary uses stored project records. {footer}"
    db.add(Message(project_id=body.project_id, user_id=user.id, role="user", content=question, sources=[]))
    db.flush()
    db.add(Message(project_id=body.project_id, user_id=user.id, role="assistant", content=answer, sources=sources))
    record(db, body.project_id, "investigation", usage.get("provider", "records"), ["retrieve", "report"], usage)
    db.commit()
    return {"answer": answer, "sources": sources}


def get_bug(db, user, bug_id):
    bug = db.get(Bug, bug_id)
    if bug is None:
        raise HTTPException(404, "Finding not found.")
    require_project(db, user, bug.project_id)
    return bug


@router.post("/bugs/{bug_id}/analyze")
def analyze(bug_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bug = get_bug(db, user, bug_id)
    matches = search(db, bug.project_id, bug.path + " " + bug.title)
    return {"finding": bug.title, "evidence": bug.evidence, "references": matches,
            "hypothesis": "Review the handler for this endpoint against its imported response contract.",
            "confidence": "Source matches are candidates for review."}


@router.post("/bugs/{bug_id}/recommend-fix")
def fix(bug_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bug = get_bug(db, user, bug_id)
    require_project(db, user, bug.project_id, write=True)
    matches = search(db, bug.project_id, bug.path + " " + bug.title)
    if not matches:
        raise HTTPException(409, "Index the relevant project source before requesting a patch.")
    if providers.configuration()["configured"]:
        reserve_ai_request(db, user.id)
    edit, usage = providers.structured(
        "Draft one minimal replacement within one source excerpt to address the observed contract discrepancy. "
        "Copy original text verbatim and label reasoning as a hypothesis.",
        {"finding": bug.title, "path": bug.path, "expected": str(bug.expected)[:500], "actual": str(bug.actual)[:500],
         "sources": [{"source_number": i, "path": s["path"], "excerpt": s["excerpt"][:3000]} for i, s in enumerate(matches, 1)]}, Edit)
    if edit.source_number > len(matches):
        raise HTTPException(502, "Patch source was not present in the evidence.")
    ref = matches[edit.source_number - 1]
    before = ref["excerpt"]
    if before.count(edit.original) != 1 or edit.original == edit.replacement:
        raise HTTPException(502, "The suggested edit did not match a unique source span.")
    after = before.replace(edit.original, edit.replacement, 1)
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), "a/"+ref["path"], "b/"+ref["path"], lineterm=""))
    def offset(match):
        return f"@@ -{int(match[1]) + ref['start_line'] - 1}{match[2]} +{int(match[3]) + ref['start_line'] - 1}{match[4]} @@"
    lines = [re.sub(r"^@@ -(\d+)(,\d+|) \+(\d+)(,\d+|) @@", offset, line) if line.startswith("@@") else line for line in lines]
    record(db, bug.project_id, "fix_recommendation", usage["provider"], ["retrieve", "propose", "verify_source"], usage)
    db.commit()
    return {"diff": "\n".join(lines)+"\n", "reasoning": edit.reasoning, "path": ref["path"], "revision": ref["revision"]}
