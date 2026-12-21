"""Shared, per-minute quotas for authenticated model requests."""

import os
from time import time

from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .accounts import AuthLimit
from .authentication import digest


def _limit(name: str, default: int) -> int:
    value = os.getenv(name, str(default))
    if not (value.isascii() and value.isdecimal() and len(value) <= 6 and 1 <= int(value) <= 100_000):
        raise ValueError(f"{name} must be an integer between 1 and 100000")
    return int(value)


USER_LIMIT = _limit("AI_USER_REQUESTS_PER_MINUTE", 6)
GLOBAL_LIMIT = _limit("AI_GLOBAL_REQUESTS_PER_MINUTE", 24)


def reserve_ai_request(db: Session, user_id: str) -> None:
    """Call after authorization, before writing any business data or calling a provider."""
    window, second = divmod(int(time()), 60)
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    db.execute(delete(AuthLimit).where(AuthLimit.window < window - 1))

    # Reserve both counters in one transaction. Denials consume neither budget.
    for scope, maximum in (("ai:global", GLOBAL_LIMIT), (f"ai:user:{user_id}", USER_LIMIT)):
        statement = insert(AuthLimit).values(key=digest(scope), window=window, count=1)
        statement = statement.on_conflict_do_update(
            index_elements=[AuthLimit.key, AuthLimit.window],
            set_={"count": AuthLimit.count + 1},
            where=AuthLimit.count < maximum,
        ).returning(AuthLimit.count)
        if db.scalar(statement) is None:
            db.rollback()
            retry = 60 - second
            raise HTTPException(429, f"AI request limit reached. Try again in {retry} seconds.",
                                headers={"Retry-After": str(retry)})

    # Release the shared row lock before network I/O. Failed attempts still count.
    db.commit()
