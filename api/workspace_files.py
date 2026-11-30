from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.db import configured_database
from api.file_tools import MAX_FILE_OPERATIONS, FileOperation, FileToolError, apply_file_operations
from api.http import ApiError, FileBodyRoute, require_origin
from api.models import generation_runs
from api.projects import Project, owned_project, project_detail
from api.run_status import expire_runs
from api.sessions import require_session
from api.versions import append_version, read_version


router = APIRouter(prefix="/api/projects/{project_id}/files", route_class=FileBodyRoute)


class FileChanges(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    base_version_id: UUID | None
    operations: list[FileOperation] = Field(min_length=1, max_length=MAX_FILE_OPERATIONS)


@router.post("", dependencies=[Depends(require_origin)])
def save_files(project_id: UUID, payload: FileChanges, request: Request, response: Response) -> Project:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        session_id = require_session(connection, request)
        project = owned_project(connection, session_id, project_id, lock=True)
        current_version_id = project["current_version_id"]
        if current_version_id != payload.base_version_id:
            raise ApiError(409, "stale_version", "The saved version changed. Copy your edits before reopening the project.")

        expire_runs(connection, project_id)
        active_run = connection.scalar(select(generation_runs.c.id).where(
            generation_runs.c.project_id == project_id, generation_runs.c.finished_at.is_(None),
        ))
        if active_run is not None:
            raise ApiError(409, "generation_in_progress", "Wait for generation to finish before saving files.")

        before = read_version(connection, project_id, current_version_id).files if current_version_id else {}
        try:
            after = apply_file_operations(before, payload.operations)
        except FileToolError as error:
            raise ApiError(422, "invalid_file_changes", str(error)) from None
        if before != after:
            append_version(connection, project_id, after, "Edited project files", current_version_id)
        return project_detail(connection, owned_project(connection, session_id, project_id))
