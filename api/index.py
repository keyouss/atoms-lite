import asyncio
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from api.db import check_database
from api.http import ApiError
from api.projects import router as projects_router
from api.runs import repair_router, router as runs_router
from api.sessions import router as sessions_router
from api.versions import router as versions_router
from api.workspace_files import router as workspace_files_router

app = FastAPI(title="Atoms Lite")
logger = logging.getLogger(__name__)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, error: ApiError) -> JSONResponse:
    return error.response()


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, error: RequestValidationError) -> JSONResponse:
    return ApiError(422, "invalid_request", "Check the request fields and try again.").response()


@app.exception_handler(SQLAlchemyError)
@app.exception_handler(psycopg.Error)
async def database_error_handler(request: Request, error: Exception) -> JSONResponse:
    cause = getattr(error, "orig", error)
    logger.warning("PostgreSQL operation failed (%s, SQLSTATE %s)", type(cause).__name__,
                   getattr(cause, "sqlstate", None))
    return ApiError(503, "database_unavailable", "PostgreSQL is unavailable. Check its configuration.").response()


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class ModelStatus(BaseModel):
    provider: str
    model: str | None
    configured: bool


@app.get("/api/model")
def model_status(response: Response) -> ModelStatus:
    response.headers["Cache-Control"] = "no-store"
    model = os.getenv("LLM_MODEL", "").strip()
    provider = os.getenv("LLM_PROVIDER_NAME", "OpenAI-compatible").strip()
    return ModelStatus(
        provider=provider[:80] or "OpenAI-compatible",
        model=model[:128] or None,
        configured=bool(model and os.getenv("LLM_API_KEY", "").strip() and os.getenv("LLM_BASE_URL", "").strip()),
    )


class ProbeError(BaseModel):
    code: Literal["database_not_configured", "database_unavailable"]
    message: str


class DatabaseUnavailable(BaseModel):
    status: Literal["unavailable"] = "unavailable"
    error: ProbeError


@app.get("/api/health")
def health(response: Response) -> Health:
    response.headers["Cache-Control"] = "no-store"
    return Health()


@app.get("/api/health/db", responses={503: {"model": DatabaseUnavailable}})
def database_health(response: Response) -> Health | DatabaseUnavailable:
    response.headers["Cache-Control"] = "no-store"
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        response.status_code = 503
        return DatabaseUnavailable(
            error=ProbeError(
                code="database_not_configured",
                message="Configure DATABASE_URL on the server to check PostgreSQL.",
            )
        )

    try:
        check_database(database_url)
    except (SQLAlchemyError, psycopg.Error, ValueError):
        response.status_code = 503
        return DatabaseUnavailable(
            error=ProbeError(
                code="database_unavailable",
                message="The PostgreSQL connection or query failed.",
            )
        )
    return Health()


@app.get("/api/health/stream", response_class=StreamingResponse)
async def stream_health() -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        yield 'event: probe\ndata: {"step":"started"}\n\n'
        await asyncio.sleep(1.2)
        yield 'event: probe\ndata: {"step":"finished"}\n\n'

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform"},
    )


app.include_router(sessions_router)
app.include_router(projects_router)
app.include_router(runs_router)
app.include_router(repair_router)
app.include_router(versions_router)
app.include_router(workspace_files_router)

frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
app.mount("/", StaticFiles(directory=frontend_dist, html=True, check_dir=False))
