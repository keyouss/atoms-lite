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
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Connection, RowMapping, func, insert, select, text, update
from sqlalchemy.engine import Engine
from starlette.requests import ClientDisconnect
from starlette.types import Receive, Scope, Send

from api.db import configured_database
from api.file_tools import MAX_FILE_OPERATIONS, FileOperation, FileToolError, apply_file_operations
from api.http import ApiError, BoundedBodyRoute, FileBodyRoute, require_origin
from api.models import anonymous_sessions, generation_candidates, generation_runs, messages, projects
from api.preview_candidates import Candidate, PreviewDiagnostic, PreviewObservation, read_candidate
from api.projects import current_files, owned_project
from api.provider import ChatMessage, GenerationError, generate_files
from api.run_status import expire_runs, stage_entry, stage_history
from api.sessions import require_session
from api.versions import append_version
from api.workspace_agent import AgentActivity, AgentPlan, execute_workspace_agent, execute_workspace_repair

router = APIRouter(prefix="/api/projects/{project_id}", route_class=BoundedBodyRoute)
repair_router = APIRouter(prefix="/api/projects/{project_id}", route_class=FileBodyRoute)
logger = logging.getLogger(__name__)
MAX_REPAIR_ATTEMPTS = 3
RunStatus = Literal[
    "queued", "planning", "generating", "validating", "awaiting_preview", "repairing", "persisting", "ready", "failed",
]


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
    mode: Literal["create", "modify"]
    workspace: bool = False
    base_version_id: UUID | None = None


class RunError(BaseModel):
    code: str
    message: str


class RepairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    base_version_id: UUID | None
    operations: list[FileOperation] = Field(default_factory=list, max_length=MAX_FILE_OPERATIONS)
    diagnostic: PreviewDiagnostic | None = None
    failed_run_id: UUID | None = None

    @model_validator(mode="after")
    def select_source(self) -> "RepairRequest":
        if self.failed_run_id and (self.diagnostic or self.operations):
            raise ValueError("Select the failed candidate or supply a workspace diagnostic.")
        if not self.failed_run_id and (not self.diagnostic or self.diagnostic.kind == "unavailable"):
            raise ValueError("A compile or runtime diagnostic is required.")
        return self


class Run(BaseModel):
    id: UUID
    project_id: UUID
    status: RunStatus
    version_id: UUID | None = None
    error: RunError | None = None
    plan: AgentPlan | None = None
    activity: list[AgentActivity] = Field(default_factory=list)
    candidate_id: UUID | None = None
    preview_diagnostic: PreviewDiagnostic | None = None
    repair_count: int = 0
    manual_repair: bool = False
    failed_candidate: bool = False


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
    workspace: bool = False
    base_version_id: UUID | None = None
    repair_diagnostic: PreviewDiagnostic | None = None
    replace_candidate: bool = False


def to_run(row: RowMapping) -> Run:
    error = (
        RunError(code=row.error_code, message=row.safe_error_message)
        if row.error_code else None
    )
    metadata = row.metadata or {}
    return Run(id=row.id, project_id=row.project_id, status=row.status, version_id=row.version_id, error=error,
               plan=metadata.get("plan"), activity=metadata.get("activity", []),
               candidate_id=metadata.get("candidate_id") if row.status == "awaiting_preview" else None,
               preview_diagnostic=metadata.get("preview_diagnostic"), repair_count=metadata.get("repair_count", 0),
               manual_repair=metadata.get("manual_repair", False),
               failed_candidate=metadata.get("failed_candidate", False))


def begin_run(
    engine: Engine, request: Request, project_id: UUID, body: GenerateRequest, repair: RepairRequest | None = None,
) -> RunInput:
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
        if body.workspace and project.current_version_id != body.base_version_id:
            raise ApiError(409, "stale_project", "The saved version changed. Refresh activity and submit again.")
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
        files = current_files(connection, project) if body.mode == "modify" else None
        diagnostic = None
        if repair:
            if repair.failed_run_id:
                prior = read_run(connection, project_id, repair.failed_run_id)
                failed = read_candidate(connection, repair.failed_run_id)
                if prior.status != "failed" or failed.base_version_id != project.current_version_id or not failed.diagnostic:
                    raise ApiError(409, "stale_candidate", "This failed candidate can no longer be repaired.")
                diagnostic = PreviewDiagnostic.model_validate(failed.diagnostic)
                files = failed.files
            else:
                diagnostic = repair.diagnostic
                if repair.operations:
                    try:
                        files = apply_file_operations(files or {}, repair.operations)
                    except FileToolError as error:
                        raise ApiError(422, "invalid_file_changes", str(error)) from None
            if not files or not diagnostic or diagnostic.kind == "unavailable":
                raise ApiError(422, "repair_unavailable", "A source draft and a code diagnostic are required for repair.")

        run = Run(id=uuid4(), project_id=project_id, status="queued", manual_repair=repair is not None,
                  repair_count=1 if repair else 0, preview_diagnostic=diagnostic)
        connection.execute(insert(generation_runs).values(
            id=run.id, project_id=project_id, status=run.status, stage_history=stage_entry(run.status),
            metadata=agent_metadata(run) if repair else None,
        ))
        connection.execute(insert(messages).values(
            id=uuid4(), project_id=project_id, generation_run_id=run.id,
            role="user", content=body.user_message,
        ))
        return RunInput(
            run, body.user_message, files,
            [ChatMessage(role=role, content=content) for role, content in reversed(history)],
            workspace=body.workspace, base_version_id=project.current_version_id, repair_diagnostic=diagnostic,
        )


def set_run_stage(engine: Engine, run: Run, status: RunStatus) -> Run:
    values = {"status": status, "updated_at": func.now()}
    if run.status != status:
        values["stage_history"] = stage_history(status)
    if run.activity or run.repair_count:
        values["metadata"] = agent_metadata(run)
    with engine.begin() as connection:
        changed = connection.execute(update(generation_runs).where(
            generation_runs.c.id == run.id, generation_runs.c.finished_at.is_(None),
        ).values(**values).returning(generation_runs.c.id)).scalar_one_or_none()
    if changed is None:
        raise GenerationError("run_interrupted", "Generation was interrupted. Try again.")
    return run.model_copy(update={"status": status})


def agent_metadata(run: Run) -> dict:
    return run.model_dump(mode="json", include={
        "plan", "activity", "preview_diagnostic", "repair_count", "manual_repair", "failed_candidate",
    })


def finish_run(
    connection: Connection, run: Run, *, version_id: UUID | None, summary: str, notes: list[str], metadata: dict,
) -> Run:
    if metadata.get("preview_diagnostic"):
        metadata = {**metadata, "last_repair_diagnostic": metadata["preview_diagnostic"], "preview_diagnostic": None}
    connection.execute(insert(messages).values(
        id=uuid4(), project_id=run.project_id, generation_run_id=run.id,
        role="assistant", content=summary, metadata={"notes": notes},
    ))
    connection.execute(update(generation_runs).where(generation_runs.c.id == run.id).values(
        status="ready", version_id=version_id, finished_at=func.now(), updated_at=func.now(),
        stage_history=stage_history("ready"), metadata=metadata,
    ))
    return run.model_copy(update={
        "status": "ready", "version_id": version_id, "candidate_id": None, "preview_diagnostic": None,
        "failed_candidate": False,
    })


def fail_run(connection: Connection, run_id: UUID, failure: RunError) -> None:
    connection.execute(update(generation_runs).where(
        generation_runs.c.id == run_id, generation_runs.c.finished_at.is_(None),
    ).values(
        status="failed", finished_at=func.now(), updated_at=func.now(), stage_history=stage_history("failed"),
        error_code=failure.code, safe_error_message=failure.message,
    ))


def run_generation(engine: Engine, item: RunInput, publish: Callable[[Run], None]) -> Run:
    run = item.run

    def advance(status: RunStatus) -> None:
        nonlocal run
        run = set_run_stage(engine, run, status)
        publish(run)

    def report(status: RunStatus, plan: AgentPlan | None, activity: list[AgentActivity]) -> None:
        nonlocal run
        run = run.model_copy(update={"plan": plan or run.plan, "activity": item.run.activity + activity})
        advance("repairing" if item.repair_diagnostic else status)

    try:
        if item.repair_diagnostic:
            advance("repairing")
            app = execute_workspace_repair(item.user_message, item.files or {}, item.conversation, report,
                                           item.repair_diagnostic)
        elif item.workspace:
            advance("planning")
            app = execute_workspace_agent(item.user_message, item.files or {}, item.conversation, report)
        else:
            advance("planning")
            app = generate_files(
                user_message=item.user_message, current_files=item.files,
                conversation=item.conversation, on_stage=advance,
            )
        if not item.workspace:
            advance("persisting")
        with engine.begin() as connection:
            connection.execute(select(projects.c.id).where(projects.c.id == run.project_id).with_for_update())
            active = connection.execute(select(generation_runs.c.id).where(
                generation_runs.c.id == run.id, generation_runs.c.finished_at.is_(None),
            ).with_for_update()).scalar_one_or_none()
            if active is None:
                raise GenerationError("run_interrupted", "Generation was interrupted. Try again.")
            metadata = {**agent_metadata(run), "model": app.model_name, "token_usage": app.token_usage}
            if item.workspace and app.files != item.files:
                candidate_id = uuid4()
                values = dict(id=candidate_id, base_version_id=item.base_version_id, files=app.files,
                              summary=app.summary, notes=app.notes, diagnostic=None, repair_count=run.repair_count)
                if item.replace_candidate:
                    connection.execute(update(generation_candidates).where(generation_candidates.c.run_id == run.id)
                                       .values(**values))
                else:
                    connection.execute(insert(generation_candidates).values(run_id=run.id, **values))
                connection.execute(update(generation_runs).where(generation_runs.c.id == run.id).values(
                    status="awaiting_preview", updated_at=func.now(), stage_history=stage_history("awaiting_preview"),
                    metadata={**metadata, "candidate_id": str(candidate_id), "failed_candidate": False},
                ))
                return run.model_copy(update={
                    "status": "awaiting_preview", "candidate_id": candidate_id, "failed_candidate": False,
                })
            version_id = item.base_version_id if item.workspace else append_version(
                connection, run.project_id, app.files, app.summary,
            )
            return finish_run(connection, run, version_id=version_id, summary=app.summary, notes=app.notes,
                              metadata=metadata)
    except Exception as error:
        if isinstance(error, GenerationError):
            failure = RunError(code=error.code, message=error.message)
        else:
            logger.warning("Generation run %s failed (%s)", run.id, type(error).__name__)
            failure = RunError(code="generation_failed", message="Generation could not finish. Try again.")
        try:
            with engine.begin() as connection:
                fail_run(connection, run.id, failure)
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
            terminal_events = {"ready": "complete", "failed": "failed", "awaiting_preview": "preview"}
            if state.status in terminal_events:
                event = terminal_events[state.status]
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
    return run_response(engine, item, request, response)


@repair_router.post("/repair", dependencies=[Depends(require_origin)], response_model=None)
def repair_project(project_id: UUID, body: RepairRequest, request: Request, response: Response) -> Run | StreamingResponse:
    engine = configured_database()
    generation = GenerateRequest(
        user_message="Repair the preview error and preserve the app’s intended behavior.",
        mode="modify" if body.base_version_id else "create", workspace=True, base_version_id=body.base_version_id,
    )
    item = begin_run(engine, request, project_id, generation, body)
    return run_response(engine, item, request, response)


def run_response(engine: Engine, item: RunInput, request: Request, response: Response) -> Run | StreamingResponse:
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


def read_run(connection: Connection, project_id: UUID, run_id: UUID, *, lock: bool = False) -> RowMapping:
    statement = select(generation_runs).where(generation_runs.c.project_id == project_id, generation_runs.c.id == run_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "run_not_found", "Generation run not found.")
    return row


@router.get("/runs/{run_id}/candidate")
def preview_candidate(project_id: UUID, run_id: UUID, request: Request, response: Response) -> Candidate:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        owned_project(connection, require_session(connection, request), project_id)
        read_run(connection, project_id, run_id)
        return Candidate.model_validate(read_candidate(connection, run_id))


@router.post("/runs/{run_id}/preview", dependencies=[Depends(require_origin)])
def observe_preview(
    project_id: UUID, run_id: UUID, payload: PreviewObservation, request: Request, response: Response,
) -> Run:
    response.headers["Cache-Control"] = "no-store"
    engine = configured_database()
    with engine.begin() as connection:
        project = owned_project(connection, require_session(connection, request), project_id, lock=True)
        expire_runs(connection, project_id)
        row = read_run(connection, project_id, run_id, lock=True)
        candidate = read_candidate(connection, run_id, lock=True)
        if candidate.id != payload.candidate_id:
            raise ApiError(409, "stale_candidate", "The preview candidate changed. Refresh activity.")
        run = to_run(row)
        if run.status in {"ready", "failed", "repairing"}:
            return run
        if run.status != "awaiting_preview" or project.current_version_id != candidate.base_version_id:
            raise ApiError(409, "stale_candidate", "The preview no longer applies to the current version.")

        if not payload.diagnostic:
            version_id = append_version(connection, project_id, candidate.files, candidate.summary, candidate.base_version_id)
            return finish_run(connection, run, version_id=version_id, summary=candidate.summary, notes=candidate.notes,
                              metadata=row.metadata or {})

        diagnostic = payload.diagnostic
        can_repair = diagnostic.kind != "unavailable"
        replace = can_repair and candidate.repair_count < MAX_REPAIR_ATTEMPTS
        count = candidate.repair_count + int(replace)
        run = run.model_copy(update={
            "candidate_id": None, "preview_diagnostic": diagnostic, "repair_count": count, "failed_candidate": can_repair,
        })
        connection.execute(update(generation_candidates).where(generation_candidates.c.run_id == run.id).values(
            diagnostic=diagnostic.model_dump(mode="json"), repair_count=count,
        ))
        metadata = {**(row.metadata or {}), **agent_metadata(run)}
        if not replace:
            failure = (RunError(code="repair_limit", message="Repair stopped after three attempts. The saved version is unchanged.")
                       if can_repair else RunError(code="preview_unavailable", message="Sandpack could not verify this candidate."))
            connection.execute(update(generation_runs).where(generation_runs.c.id == run.id).values(metadata=metadata))
            fail_run(connection, run.id, failure)
            return run.model_copy(update={"status": "failed", "error": failure})

        connection.execute(update(generation_runs).where(generation_runs.c.id == run.id).values(
            status="repairing", updated_at=func.now(), stage_history=stage_history("repairing"), metadata=metadata,
        ))
        request_text = connection.scalar(select(messages.c.content).where(
            messages.c.generation_run_id == run.id, messages.c.role == "user",
        ))
        item = RunInput(
            run.model_copy(update={"status": "repairing"}), request_text or "Repair the preview error.",
            candidate.files, [], workspace=True, base_version_id=candidate.base_version_id,
            repair_diagnostic=diagnostic, replace_candidate=True,
        )

    return run_generation(engine, item, lambda _: None)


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
