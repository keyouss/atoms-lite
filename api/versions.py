from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import Connection, func, insert, select, update

from api.db import configured_database
from api.http import ApiError, BoundedBodyRoute, require_origin
from api.models import generation_runs, project_versions, projects
from api.project_export import archive_name, export_archive
from api.projects import Project, owned_project, project_detail
from api.run_status import expire_runs
from api.sessions import require_session

router = APIRouter(prefix="/api/projects/{project_id}/versions", route_class=BoundedBodyRoute)


class Version(BaseModel):
    id: UUID
    version_number: int
    created_at: datetime
    summary: str
    created_from_version_id: UUID | None


class VersionDetail(Version):
    files: dict[str, str]


class VersionList(BaseModel):
    versions: list[Version]


def append_version(
    connection: Connection,
    project_id: UUID,
    files: dict[str, str],
    summary: str,
    source_id: UUID | None = None,
) -> UUID:
    # Callers hold the project row lock while appending and moving its current pointer.
    latest = connection.scalar(select(func.max(project_versions.c.version_number)).where(
        project_versions.c.project_id == project_id,
    ))
    version_id = uuid4()
    connection.execute(insert(project_versions).values(
        id=version_id, project_id=project_id, version_number=(latest or 0) + 1,
        files=files, summary=summary, created_from_version_id=source_id,
    ))
    connection.execute(update(projects).where(projects.c.id == project_id).values(
        current_version_id=version_id, updated_at=func.now(),
    ))
    return version_id


def read_version(connection: Connection, project_id: UUID, version_id: UUID) -> VersionDetail:
    row = connection.execute(select(project_versions).where(
        project_versions.c.project_id == project_id, project_versions.c.id == version_id,
    )).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "version_not_found", "Version not found.")
    return VersionDetail.model_validate(row)


@router.get("")
def list_versions(project_id: UUID, request: Request, response: Response) -> VersionList:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        owned_project(connection, require_session(connection, request), project_id)
        columns = project_versions.c
        rows = connection.execute(select(
            columns.id, columns.version_number, columns.created_at, columns.summary, columns.created_from_version_id,
        ).where(columns.project_id == project_id).order_by(columns.version_number.desc())).mappings()
        return VersionList(versions=[Version.model_validate(row) for row in rows])


@router.get("/{version_id}")
def get_version(project_id: UUID, version_id: UUID, request: Request, response: Response) -> VersionDetail:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        owned_project(connection, require_session(connection, request), project_id)
        return read_version(connection, project_id, version_id)


@router.get("/{version_id}/export", response_class=Response)
def export_version(project_id: UUID, version_id: UUID, request: Request) -> Response:
    with configured_database().connect() as connection:
        project = owned_project(connection, require_session(connection, request), project_id)
        version = read_version(connection, project_id, version_id)
    name = archive_name(project.name, version.version_number)
    return Response(
        export_archive(version.files), media_type="application/zip",
        headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/{version_id}/restore", dependencies=[Depends(require_origin)])
def restore_version(project_id: UUID, version_id: UUID, request: Request, response: Response) -> Project:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        session_id = require_session(connection, request)
        owned_project(connection, session_id, project_id, lock=True)
        expire_runs(connection, project_id)
        active_run = connection.scalar(select(generation_runs.c.id).where(
            generation_runs.c.project_id == project_id, generation_runs.c.finished_at.is_(None),
        ))
        if active_run is not None:
            raise ApiError(409, "generation_in_progress", "Wait for generation to finish before restoring a version.")
        source = read_version(connection, project_id, version_id)
        append_version(connection, project_id, source.files, f"Restored version {source.version_number}", source.id)
        return project_detail(connection, owned_project(connection, session_id, project_id))
