import hashlib
import os
import secrets
import time
from datetime import timedelta, timezone
from functools import lru_cache
from typing import Annotated, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StringConstraints
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config
from .accounts import AuditLog, AuthLimit, AuthSession, PasswordReset, RefreshToken, RunAlertSubscription, User
from .db import get_db, uid, utcnow
from .mail import send_email

router = APIRouter(tags=["Accounts"])
passwords = PasswordHasher()
token_scheme = HTTPBearer(auto_error=False)
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Password = Annotated[str, Field(min_length=8, max_length=256)]
Db = Annotated[Session, Depends(get_db)]
COOKIE = "sentriq_refresh"
COOKIE_PATH = "/api/v1/auth"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(Input):
    email: EmailStr
    password: Password
    name: Name | None = None


class Credentials(Input):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class ResetRequest(Input):
    email: EmailStr


class ResetPassword(Input):
    token: str = Field(min_length=16, max_length=256)
    password: Password


class ProfileUpdate(Input):
    name: Name | None = None
    theme: Literal["system", "dark", "light"] | None = None
    email_notifications: bool | None = None
    run_alert_emails: StrictBool | None = None


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    email: str
    theme: str
    email_notifications: bool
    run_alert_emails: bool


class AuthResult(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: Profile


def digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def key() -> str:
    return config.signing_key()


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    return passwords.hash(secrets.token_hex(32))


def audit(db: Session, user: User, action: str, workspace_id=None, resource_id=None) -> None:
    db.add(AuditLog(actor_id=user.id, action=action, workspace_id=workspace_id, resource_id=resource_id))


def limit(db: Session, request: Request, purpose: str, max_count: int) -> None:
    peer = request.client.host if request.client else "unknown"
    window = int(time.time() // 60)
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(AuthLimit).values(key=digest(f"{purpose}|{peer}"), window=window, count=1)
    statement = statement.on_conflict_do_update(
        index_elements=[AuthLimit.key, AuthLimit.window], set_={"count": AuthLimit.count + 1}
    ).returning(AuthLimit.count)
    db.execute(delete(AuthLimit).where(AuthLimit.window < window - 1))
    count = db.scalar(statement)
    db.commit()
    if count > max_count:
        raise HTTPException(429, "Too many attempts. Try again in one minute.", headers={"Retry-After": "60"})


def unauthorized():
    return HTTPException(401, "A valid session is required", headers={"WWW-Authenticate": "Bearer"})


def session_claims(credential: HTTPAuthorizationCredentials | None):
    if not credential:
        raise unauthorized()
    try:
        claims = jwt.decode(
            credential.credentials, key(), algorithms=["HS256"], issuer="SentriQ", audience="sentriq-api",
            options={"require": ["exp", "iat", "sub"]},
        )
        if claims.get("kind") != "access" or not isinstance(claims.get("sid"), str):
            raise unauthorized()
        return claims
    except InvalidTokenError:
        raise unauthorized() from None


def current_user(db: Db, credential: Annotated[HTTPAuthorizationCredentials | None, Depends(token_scheme)]) -> User:
    claims = session_claims(credential)
    user = db.scalar(select(User).join(AuthSession).where(
        AuthSession.id == claims["sid"], AuthSession.revoked.is_(False),
        AuthSession.expires_at > utcnow(), User.id == claims["sub"],
    ))
    if user is None:
        raise unauthorized()
    return user


Actor = Annotated[User, Depends(current_user)]


def issue_tokens(db: Session, response: Response, user: User, session: AuthSession | None = None):
    when = utcnow()
    if session is None:
        session = AuthSession(user_id=user.id, expires_at=when + timedelta(days=config.REFRESH_DAYS))
        db.add(session)
        db.flush()
    raw = secrets.token_urlsafe(40)
    db.add(RefreshToken(digest=digest(raw), session_id=session.id))
    expires = min(when + timedelta(minutes=config.ACCESS_MINUTES), session.expires_at)
    token = jwt.encode({
        "iss": "SentriQ", "aud": "sentriq-api", "sub": user.id, "sid": session.id, "kind": "access",
        "jti": uid(), "iat": when.replace(tzinfo=timezone.utc), "exp": expires.replace(tzinfo=timezone.utc),
    }, key(), algorithm="HS256")
    db.commit()
    response.set_cookie(COOKIE, raw, max_age=int((session.expires_at - when).total_seconds()),
                        path=COOKIE_PATH, httponly=True, secure=config.PRODUCTION, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return AuthResult(access_token=token, user=Profile.model_validate(user))


def verify_origin(request: Request):
    origin = request.headers.get("origin")
    allowed = {config.FRONTEND_URL.rstrip("/")}
    if not config.PRODUCTION:
        allowed.add(str(request.base_url).rstrip("/"))
    if origin and origin not in allowed:
        raise HTTPException(403, "Origin is not permitted")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site session request is not permitted")


@router.post("/auth/register", response_model=AuthResult, status_code=201)
def register(data: Register, request: Request, response: Response, db: Db):
    verify_origin(request)
    limit(db, request, "registration", 15)
    email = str(data.email).casefold()
    user = User(email=email, name=data.name or email.split("@")[0][:100], password_hash=passwords.hash(data.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from None
    audit(db, user, "account.registered")
    return issue_tokens(db, response, user)


@router.post("/auth/login", response_model=AuthResult)
def login(data: Credentials, request: Request, response: Response, db: Db):
    verify_origin(request)
    limit(db, request, "login", 25)
    user = db.scalar(select(User).where(User.email == str(data.email).casefold()))
    try:
        passwords.verify(user.password_hash if user else dummy_hash(), data.password)
    except VerificationError:
        raise HTTPException(401, "Incorrect email or password") from None
    if not user:
        raise HTTPException(401, "Incorrect email or password")
    if passwords.check_needs_rehash(user.password_hash):
        user.password_hash = passwords.hash(data.password)
    audit(db, user, "session.started")
    return issue_tokens(db, response, user)


@router.post("/auth/refresh", response_model=AuthResult)
def refresh(request: Request, response: Response, db: Db):
    verify_origin(request)
    raw = request.cookies.get(COOKIE, "")
    if not raw or len(raw) > 256:
        raise unauthorized()
    token = db.get(RefreshToken, digest(raw))
    session = db.get(AuthSession, token.session_id) if token else None
    if not session or session.revoked or session.expires_at <= utcnow():
        raise unauthorized()
    changed = db.execute(update(RefreshToken).where(
        RefreshToken.digest == token.digest, RefreshToken.consumed.is_(False)
    ).values(consumed=True)).rowcount
    if not changed:
        session.revoked = True
        db.commit()
        raise unauthorized()
    return issue_tokens(db, response, db.get(User, session.user_id), session)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Db,
           credential: Annotated[HTTPAuthorizationCredentials | None, Depends(token_scheme)]):
    verify_origin(request)
    token = db.get(RefreshToken, digest(request.cookies.get(COOKIE, "")))
    ids = {token.session_id} if token else set()
    if credential:
        try:
            ids.add(session_claims(credential)["sid"])
        except HTTPException:
            pass
    if ids:
        db.execute(update(AuthSession).where(AuthSession.id.in_(ids)).values(revoked=True))
        db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH, httponly=True, secure=config.PRODUCTION, samesite="strict")


def deliver_reset(address: str, token: str) -> None:
    send_email(
        address,
        "Reset your SentriQ password",
        f"Enter this single-use code in SentriQ within 30 minutes to reset your password.\n\n{token}\n",
        purpose="Password reset",
    )


@router.post("/auth/forgot-password", status_code=202)
def forgot_password(data: ResetRequest, request: Request, tasks: BackgroundTasks, db: Db):
    limit(db, request, "reset", 10)
    smtp_configured = bool(os.getenv("SMTP_HOST", "").strip())
    if config.PRODUCTION and not smtp_configured:
        raise HTTPException(503, "Password recovery needs SMTP configuration")
    user = db.scalar(select(User).where(User.email == str(data.email).casefold()))
    if user:
        raw = secrets.token_urlsafe(32)
        db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
        db.add(PasswordReset(digest=digest(raw), user_id=user.id, expires_at=utcnow() + timedelta(minutes=30)))
        db.commit()
        tasks.add_task(deliver_reset, user.email, raw)
    instruction = ("check your inbox and spam folder for the reset code" if smtp_configured
                   else "check the local development outbox at .sentriq/outbox")
    return {"message": f"If this email belongs to a SentriQ account, {instruction}."}


@router.post("/auth/reset-password", status_code=204)
def reset_password(data: ResetPassword, request: Request, db: Db):
    limit(db, request, "reset-confirm", 15)
    user_id = db.scalar(delete(PasswordReset).where(
        PasswordReset.digest == digest(data.token), PasswordReset.expires_at > utcnow()
    ).returning(PasswordReset.user_id))
    if not user_id:
        raise HTTPException(400, "Reset code is invalid or expired")
    user = db.get(User, user_id)
    user.password_hash = passwords.hash(data.password)
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user_id))
    db.execute(update(AuthSession).where(AuthSession.user_id == user_id).values(revoked=True))
    audit(db, user, "account.password_reset")
    db.commit()


@router.get("/auth/me", response_model=Profile)
def profile(user: Actor):
    return user


@router.patch("/auth/me", response_model=Profile)
def update_profile(data: ProfileUpdate, user: Actor, db: Db):
    for field, value in data.model_dump(exclude_none=True, exclude={"run_alert_emails"}).items():
        setattr(user, field, value)
    if data.run_alert_emails is True:
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        db.execute(insert(RunAlertSubscription).values(user_id=user.id).on_conflict_do_nothing())
    elif data.run_alert_emails is False:
        db.execute(delete(RunAlertSubscription).where(RunAlertSubscription.user_id == user.id))
    audit(db, user, "account.profile_updated")
    db.commit()
    if data.run_alert_emails is not None:
        db.expire(user, ["_run_alert_subscription"])
    return user


@router.get("/auth/sessions")
def sessions(user: Actor, db: Db):
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id,
                      AuthSession.revoked.is_(False), AuthSession.expires_at > utcnow())
                      .order_by(AuthSession.created_at.desc()).limit(100))
    return [{"id": row.id, "created_at": row.created_at, "expires_at": row.expires_at} for row in rows]


@router.delete("/auth/sessions/{session_id}", status_code=204)
def end_session(session_id: str, user: Actor, db: Db):
    changed = db.execute(update(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user.id)
                         .values(revoked=True)).rowcount
    if not changed:
        raise HTTPException(404, "Session not found")
    audit(db, user, "session.revoked", resource_id=session_id)
    db.commit()
