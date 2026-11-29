import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from anyio import create_task_group, to_thread
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import RowMapping, func, insert, select, text, update
from sqlalchemy.engine import Engine
from starlette.requests import ClientDisconnect
from starlette.types import Receive, Scope, Send

from api.db import configured_database
from api.http import ApiError, BoundedBodyRoute, require_origin
from api.models import anonymous_sessions, generation_runs, messages, projects
from api.projects import current_files, owned_project
from api.provider import ChatMessage, GenerationError, generate_files
from api.run_status import expire_runs, stage_entry, stage_history
from api.sessions import require_session
from api.versions import append_version

router = APIRouter(prefix="/api/projects/{project_id}", route_class=BoundedBodyRoute)
logger = logging.getLogger(__name__)
RunStatus = Literal["queued", "planning", "generating", "validating", "persisting", "ready", "failed"]


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
    mode: Literal["create", "modify"]


class RunError(BaseModel):
    code: str
    message: str


class Run(BaseModel):
    id: UUID
    project_id: UUID
    status: RunStatus
    version_id: UUID | None = None
    error: RunError | None = None


class LatestRun(BaseModel):
    run: Run | None


class Message(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime


class MessageList(BaseModel):
    messages: list[Message]


@dataclass(frozen=True)
class RunInput:
    run: Run
    user_message: str
    files: dict[str, str] | None
    conversation: list[ChatMessage]


def to_run(row: RowMapping) -> Run:
    error = (
        RunError(code=row.error_code, message=row.safe_error_message)
        if row.error_code else None
    )
    return Run(id=row.id, project_id=row.project_id, status=row.status, version_id=row.version_id, error=error)


def begin_run(engine: Engine, request: Request, project_id: UUID, body: GenerateRequest) -> RunInput:
    try:
        limit = int(os.getenv("MAX_PROMPTS_PER_SESSION_PER_HOUR", "10"))
        if not 1 <= limit <= 100:
            raise ValueError
    except ValueError:
        raise ApiError(503, "generation_not_configured", "Check the server generation settings.") from None

    with engine.begin() as connection:
        session_id = require_session(connection, request)
        # Serialize the hourly quota across this visitor's projects.
        connection.execute(select(anonymous_sessions.c.id).where(
            anonymous_sessions.c.id == session_id,
        ).with_for_update())
        project = owned_project(connection, session_id, project_id, lock=True)
        expire_runs(connection, project_id)
        active = connection.scalar(select(generation_runs.c.id).where(
            generation_runs.c.project_id == project_id, generation_runs.c.finished_at.is_(None),
        ))
        if active is not None:
            raise ApiError(409, "generation_in_progress", "A generation is already running for this project.")
        if (project.current_version_id is None) != (body.mode == "create"):
            raise ApiError(409, "stale_project", "Refresh the project and submit your request again.")
        attempts = connection.scalar(select(func.count()).select_from(
            generation_runs.join(projects, generation_runs.c.project_id == projects.c.id),
        ).where(
            projects.c.session_id == session_id,
            generation_runs.c.created_at > func.now() - text("INTERVAL '1 hour'"),
        ))
        if attempts >= limit:
            raise ApiError(429, "generation_limit", "This session has reached its hourly generation limit.")

        history = connection.execute(select(messages.c.role, messages.c.content).where(
            messages.c.project_id == project_id,
            messages.c.role.in_(("user", "assistant")),
        ).order_by(messages.c.created_at.desc(), messages.c.id.desc()).limit(6)).all()
        run = Run(id=uuid4(), project_id=project_id, status="queued")
        connection.execute(insert(generation_runs).values(
            id=run.id, project_id=project_id, status=run.status, stage_history=stage_entry(run.status),
        ))
        connection.execute(insert(messages).values(
            id=uuid4(), project_id=project_id, generation_run_id=run.id,
            role="user", content=body.user_message,
        ))
        return RunInput(
            run, body.user_message, current_files(connection, project) if body.mode == "modify" else None,
            [ChatMessage(role=role, content=content) for role, content in reversed(history)],
        )


def set_run_stage(engine: Engine, run: Run, status: RunStatus) -> Run:
    with engine.begin() as connection:
        changed = connection.execute(update(generation_runs).where(
            generation_runs.c.id == run.id, generation_runs.c.finished_at.is_(None),
        ).values(status=status, updated_at=func.now(), stage_history=stage_history(status))
            .returning(generation_runs.c.id)).scalar_one_or_none()
    if changed is None:
        raise GenerationError("run_interrupted", "Generation was interrupted. Try again.")
    return run.model_copy(update={"status": status})


def run_generation(engine: Engine, item: RunInput, publish: Callable[[Run], None]) -> Run:
    run = item.run

    def advance(status: RunStatus) -> None:
        publish(set_run_stage(engine, run, status))

    try:
        advance("planning")
        app = generate_files(
            user_message=item.user_message, current_files=item.files,
            conversation=item.conversation, on_stage=advance,
        )
        advance("persisting")
        with engine.begin() as connection:
            connection.execute(select(projects.c.id).where(projects.c.id == run.project_id).with_for_update())
            active = connection.execute(select(generation_runs.c.id).where(
                generation_runs.c.id == run.id, generation_runs.c.finished_at.is_(None),
            ).with_for_update()).scalar_one_or_none()
            if active is None:
                raise GenerationError("run_interrupted", "Generation was interrupted. Try again.")
            version_id = append_version(connection, run.project_id, app.files, app.summary)
            connection.execute(insert(messages).values(
                id=uuid4(), project_id=run.project_id, generation_run_id=run.id,
                role="assistant", content=app.summary, metadata={"notes": app.notes},
            ))
            connection.execute(update(generation_runs).where(generation_runs.c.id == run.id).values(
                status="ready", version_id=version_id, finished_at=func.now(), updated_at=func.now(),
                stage_history=stage_history("ready"),
                metadata={"model": app.model_name, "token_usage": app.token_usage},
            ))
        return run.model_copy(update={"status": "ready", "version_id": version_id})
    except Exception as error:
        if isinstance(error, GenerationError):
            failure = RunError(code=error.code, message=error.message)
        else:
            logger.warning("Generation run %s failed (%s)", run.id, type(error).__name__)
            failure = RunError(code="generation_failed", message="Generation could not finish. Try again.")
        try:
            with engine.begin() as connection:
                connection.execute(update(generation_runs).where(
                    generation_runs.c.id == run.id, generation_runs.c.finished_at.is_(None),
                ).values(
                    status="failed", finished_at=func.now(), updated_at=func.now(),
                    stage_history=stage_history("failed"),
                    error_code=failure.code, safe_error_message=failure.message,
                ))
        except Exception as persist_error:
            logger.warning("Could not record failure for run %s (%s)", run.id, type(persist_error).__name__)
        return run.model_copy(update={"status": "failed", "error": failure})


class GenerationStream(StreamingResponse):
    def __init__(self, engine: Engine, item: RunInput) -> None:
        self.engine = engine
        self.item = item
        self.queue: asyncio.Queue[Run] = asyncio.Queue()
        super().__init__(self.events(), media_type="text/event-stream",
                         headers={"Cache-Control": "no-store, no-transform"})

    async def events(self) -> AsyncIterator[str]:
        while True:
            try:
                state = await asyncio.wait_for(self.queue.get(), timeout=12)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if state.status in {"ready", "failed"}:
                event = "complete" if state.status == "ready" else "failed"
                yield f"event: {event}\ndata: {state.model_dump_json()}\n\n"
                return
            yield f"event: stage\ndata: {state.model_dump_json()}\n\n"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        loop = asyncio.get_running_loop()

        def publish(state: Run) -> None:
            loop.call_soon_threadsafe(self.queue.put_nowait, state)

        def work() -> None:
            publish(run_generation(self.engine, self.item, publish))

        self.queue.put_nowait(self.item.run)
        # Keep the task group outside the iterator so an ASGI disconnect can close
        # the iterator without unwinding this scope from another task.
        async with create_task_group() as group:
            group.start_soon(to_thread.run_sync, work)
            try:
                await super().__call__(scope, receive, send)
            except ClientDisconnect:
                pass


@router.post("/generate", dependencies=[Depends(require_origin)], response_model=None)
def generate(project_id: UUID, body: GenerateRequest, request: Request, response: Response) -> Run | StreamingResponse:
    engine = configured_database()
    item = begin_run(engine, request, project_id, body)
    if "text/event-stream" in request.headers.get("accept", ""):
        return GenerationStream(engine, item)
    response.headers["Cache-Control"] = "no-store"
    return run_generation(engine, item, lambda _: None)


@router.get("/runs/latest")
def latest_run(project_id: UUID, request: Request, response: Response) -> LatestRun:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        owned_project(connection, require_session(connection, request), project_id)
        expire_runs(connection, project_id)
        row = connection.execute(select(generation_runs).where(
            generation_runs.c.project_id == project_id,
        ).order_by(generation_runs.c.created_at.desc(), generation_runs.c.id.desc()).limit(1)).mappings().one_or_none()
        return LatestRun(run=to_run(row) if row is not None else None)


@router.get("/messages")
def list_messages(project_id: UUID, request: Request, response: Response) -> MessageList:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        owned_project(connection, require_session(connection, request), project_id)
        rows = connection.execute(select(messages).where(
            messages.c.project_id == project_id,
        ).order_by(messages.c.created_at, messages.c.id)).mappings()
        return MessageList(messages=[
            Message(id=row.id, role=row.role, content=row.content, created_at=row.created_at)
            for row in rows
        ])
