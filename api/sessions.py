import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import Connection, func, insert, select, update

from api.db import configured_database
from api.http import ApiError, secure_cookies
from api.models import anonymous_sessions

router = APIRouter(prefix="/api")
COOKIE = "atoms_session"
SESSION_TTL = timedelta(days=30)
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}\Z")


class Session(BaseModel):
    id: UUID


def token_hash(token: str) -> str:
    secret = os.getenv("SESSION_SECRET", "")
    if len(secret) < 32 or secret.lower().startswith(("replace-", "your-", "changeme")):
        raise ApiError(503, "session_not_configured", "Configure SESSION_SECRET on the server.")
    return hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def find_session(connection: Connection, request: Request) -> UUID | None:
    token = request.cookies.get(COOKIE, "")
    if not TOKEN_FORMAT.fullmatch(token):
        return None
    return connection.scalar(
        select(anonymous_sessions.c.id).where(
            anonymous_sessions.c.token_hash == token_hash(token),
            anonymous_sessions.c.expires_at > func.now(),
        )
    )


def require_session(connection: Connection, request: Request) -> UUID:
    session_id = find_session(connection, request)
    if session_id is None:
        raise ApiError(401, "session_required", "Open the workspace to start a visitor session.")
    return session_id


@router.get("/session")
def bootstrap_session(request: Request, response: Response) -> Session:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        session_id = find_session(connection, request)
        if session_id is not None:
            connection.execute(
                update(anonymous_sessions)
                .where(anonymous_sessions.c.id == session_id)
                .values(last_seen_at=func.now())
            )
            return Session(id=session_id)

        token = secrets.token_urlsafe(32)
        session_id = uuid4()
        connection.execute(
            insert(anonymous_sessions).values(
                id=session_id,
                token_hash=token_hash(token),
                expires_at=datetime.now(timezone.utc) + SESSION_TTL,
            )
        )
    response.set_cookie(
        COOKIE, token, max_age=int(SESSION_TTL.total_seconds()),
        httponly=True, secure=secure_cookies(), samesite="lax",
    )
    return Session(id=session_id)
