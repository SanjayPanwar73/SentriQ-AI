"""Bounded, project-scoped source retrieval. Uploaded paths never become filesystem paths."""

import ast
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import PurePosixPath
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, bindparam, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.types import UserDefinedType

from .db import Base

DIMENSIONS = 256
EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rb", ".rs"}
EXCLUDED = {"node_modules", "dist", "build", "target", "vendor", "coverage", "__pycache__", "migrations"}
SECRET = re.compile(
    r"(?i)(?:-----BEGIN [\w ]*PRIVATE KEY|(?:api[_-]?key|password|passwd|secret|token|authorization)"
    r"\s*[:=]\s*['\"][^'\"]{4,}|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|AIza|AKIA)[A-Za-z0-9_-]{12,}"
    r"|(?:https?|postgres(?:ql)?|redis)://[^/\s:]+:[^/\s@]+@|bearer\s+[A-Za-z0-9._-]{8,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.ey[A-Za-z0-9_-]{8,}\.)"
)


class PgVector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return f"VECTOR({DIMENSIONS})"

    def bind_processor(self, dialect):
        return json.dumps

    def result_processor(self, dialect, coltype):
        return lambda value: json.loads(value) if isinstance(value, str) else value


class SourceFile(Base):
    __tablename__ = "repository_files"
    __table_args__ = (UniqueConstraint("project_id", "path"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(300))
    revision: Mapped[str] = mapped_column(String(100))
    digest: Mapped[str] = mapped_column(String(64))
    lines: Mapped[int] = mapped_column(Integer)


class Chunk(Base):
    __tablename__ = "code_embeddings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    file_id: Mapped[str] = mapped_column(ForeignKey("repository_files.id", ondelete="CASCADE"), index=True)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list] = mapped_column(JSON().with_variant(PgVector(), "postgresql"))


class FileInput(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=64_000)


def allowed_path(path: str) -> bool:
    parsed = PurePosixPath(path)
    return (not parsed.is_absolute() and parsed.suffix.lower() in EXTENSIONS
            and all(re.fullmatch(r"[A-Za-z0-9_@+ -][A-Za-z0-9_.@+ -]*", p) and p.lower() not in EXCLUDED
                    for p in path.split("/"))
            and not re.search(r"(?i)(?:secret|credential|private[_-]?key|\.min\.)", path))


def tokens(text: str) -> list[str]:
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return re.findall(r"[a-z]{2,}|\d+", expanded.lower())


def embed(text: str) -> list[float]:
    """Stable feature hashing keeps local search reproducible without a model download."""
    vector = [0.0] * DIMENSIONS
    for token, count in Counter(tokens(text)).items():
        digest = hashlib.blake2s(token.encode(), digest_size=4).digest()
        vector[int.from_bytes(digest, "big") % DIMENSIONS] += 1.0 + math.log(count)
    norm = math.sqrt(sum(x * x for x in vector)) or 1
    return [round(x / norm, 7) for x in vector]


def chunks(file: FileInput):
    lines = file.content.splitlines()
    boundaries = {0, len(lines)}
    if file.path.endswith(".py"):
        try:
            for node in ast.parse(file.content).body:
                boundaries.add(min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1)
        except (SyntaxError, RecursionError, ValueError):
            pass
    ordered = sorted(boundaries)
    for start, end in zip(ordered, ordered[1:]):
        for low in range(start, end, 36):
            high = min(low + 36, end)
            excerpt = "\n".join(lines[low:high])[:6000]
            if excerpt.strip():
                yield low + 1, high, excerpt


def index_files(db: Session, project_id: str, files: list[FileInput], revision: str, replace=False):
    if len({f.path for f in files}) != len(files) or sum(len(f.content) for f in files) > 512_000:
        raise HTTPException(422, "Supply unique paths and at most 512 KB per import.")
    existing = {f.path: f for f in db.scalars(select(SourceFile).where(SourceFile.project_id == project_id))}
    if len(set(existing) | {f.path for f in files}) > 256 and not replace:
        raise HTTPException(422, "A project can index up to 256 source files.")
    result = {"indexed": 0, "unchanged": 0, "excluded": 0, "removed": 0}
    retained = set()
    for file in files:
        current = existing.get(file.path)
        if not allowed_path(file.path) or "\x00" in file.content or SECRET.search(file.content):
            result["excluded"] += 1
            if current is not None:
                db.delete(current)
            continue
        retained.add(file.path)
        digest = hashlib.sha256(file.content.encode()).hexdigest()
        if current is not None and current.digest == digest:
            current.revision = revision
            result["unchanged"] += 1
            continue
        if current is None:
            current = SourceFile(project_id=project_id, path=file.path)
            db.add(current)
        else:
            db.execute(delete(Chunk).where(Chunk.file_id == current.id))
        current.digest, current.revision, current.lines = digest, revision, len(file.content.splitlines())
        db.flush()
        for low, high, excerpt in chunks(file):
            db.add(Chunk(file_id=current.id, start_line=low, end_line=high, content=excerpt,
                         embedding=embed(file.path + "\n" + excerpt)))
        result["indexed"] += 1
    if replace:
        for path, current in existing.items():
            if path not in retained and current not in db.deleted:
                db.delete(current)
                result["removed"] += 1
    db.flush()
    return result


def search(db: Session, project_id: str, query: str, limit: int = 5, *, path: str | None = None):
    vector = embed(query)
    statement = (select(SourceFile, Chunk).join(Chunk, Chunk.file_id == SourceFile.id)
                 .where(SourceFile.project_id == project_id))
    if path is not None:
        statement = statement.where(SourceFile.path == path)
    if db.bind.dialect.name == "postgresql":
        distance = Chunk.embedding.op("<=>", return_type=Float)(bindparam("query_vector", vector, type_=PgVector()))
        statement = statement.order_by(distance).limit(limit)
    scored = []
    query_tokens = set(tokens(query))
    for file, chunk in db.execute(statement):
        if not query_tokens.intersection(tokens(file.path + " " + chunk.content)):
            continue
        score = sum(a*b for a, b in zip(vector, chunk.embedding))
        scored.append({"path": file.path, "start_line": chunk.start_line, "end_line": chunk.end_line,
                       "excerpt": chunk.content, "score": round(score, 4), "revision": file.revision})
    return sorted(scored, key=lambda item: (-item["score"], item["path"], item["start_line"]))[:limit]
