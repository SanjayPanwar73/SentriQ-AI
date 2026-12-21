"""ASGI entry point. Run from the repository root with uvicorn backend.app.main:app."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config, identity, intelligence, quality, variables
from .db import create_dev_schema, engine
from .preview import compare_storefronts

logger = logging.getLogger("sentriq")
MAX_BODY = 2 * 1024 * 1024
STATIC_ROOT = (config.ROOT / "frontend" / "dist").resolve()


@asynccontextmanager
async def lifespan(_app):
    config.validate_settings()
    if not config.PRODUCTION:
        await run_in_threadpool(create_dev_schema)
    # The bundled contract is immutable for the lifetime of the process.
    _app.state.preview = await compare_storefronts()
    yield


app = FastAPI(title="SentriQ", version="1.0.0", lifespan=lifespan,
              description="Workspace-scoped API contract testing and evidence-based regression analysis.")
if config.PRODUCTION:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[
        urlsplit(config.FRONTEND_URL).hostname, "localhost", "127.0.0.1",
    ], www_redirect=False)
app.add_middleware(CORSMiddleware, allow_origins=[config.FRONTEND_URL.rstrip("/")], allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type", "Accept", "Last-Event-ID"])
for routes in (identity.router, quality.router, intelligence.router, variables.router):
    app.include_router(routes, prefix="/api/v1")


class BodyLimit:
    """Check the actual body size, including chunked transfers, before JSON parsing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PATCH", "PUT", "DELETE"}:
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        try:
            size = int(headers.get(b"content-length", b"0"))
        except ValueError:
            return await JSONResponse({"detail": "Invalid Content-Length"}, 400)(scope, receive, send)
        if size > MAX_BODY:
            return await JSONResponse({"detail": "Request exceeds 2 MiB"}, 413)(scope, receive, send)
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            if len(body) + len(event["body"]) > MAX_BODY:
                return await JSONResponse({"detail": "Request exceeds 2 MiB"}, 413)(scope, receive, send)
            body.extend(event["body"])
            if not event.get("more_body"):
                break
        consumed = False

        async def replay():
            nonlocal consumed
            if consumed:
                return await receive()
            consumed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        return await self.app(scope, replay, send)


app.add_middleware(BodyLimit)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if config.PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, error: RequestValidationError):
    # Pydantic includes input values in its detailed error objects; passwords,
    # headers and invitation tokens must never be echoed in a validation error.
    return JSONResponse({"detail": [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                                    for item in error.errors()]}, status_code=422)


@app.get("/api/v1/capabilities", tags=["Service"])
def capabilities():
    return {"workspace_demo": not config.PRODUCTION}


@app.get("/api/v1/demo/preview", tags=["Service"])
def demo_preview(request: Request):
    return request.app.state.preview


@app.get("/health", include_in_schema=False)
@app.get("/api/v1/health", tags=["Service"])
def health():
    with engine.connect() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok", "service": "SentriQ"}


@app.get("/{requested:path}", include_in_schema=False)
def frontend(requested: str):
    if requested == "api" or requested.startswith("api/"):
        raise HTTPException(404, "Unknown API route")
    candidate = (STATIC_ROOT / requested).resolve()
    if not candidate.is_relative_to(STATIC_ROOT):
        raise HTTPException(404, "File not found")
    if candidate.is_file():
        return FileResponse(candidate)
    index = STATIC_ROOT / "index.html"
    if index.is_file() and not Path(requested).suffix:
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    if not requested and not index.exists():
        return {"service": "SentriQ", "docs": "/docs", "frontend": "Run the Vite development server or build frontend/dist."}
    raise HTTPException(404, "File not found")
