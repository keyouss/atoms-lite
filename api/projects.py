from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, RowMapping, func, insert, select, update

from api.db import configured_database
from api.http import ApiError, BoundedBodyRoute, require_origin
from api.models import project_versions, projects
from api.sessions import require_session

router = APIRouter(prefix="/api/projects", route_class=BoundedBodyRoute)


class ProjectName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Project(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime
    current_version_id: UUID | None
    files: dict[str, str] = Field(default_factory=dict)


class ProjectList(BaseModel):
    projects: list[Project]


def owned_project(connection: Connection, session_id: UUID, project_id: UUID, *, lock: bool = False) -> RowMapping:
    statement = select(projects).where(projects.c.id == project_id, projects.c.session_id == session_id)
    if lock:
        statement = statement.with_for_update()
    project = connection.execute(statement).mappings().one_or_none()
    if project is None:
        raise ApiError(404, "project_not_found", "Project not found.")
    return project


def current_files(connection: Connection, project: RowMapping) -> dict[str, str]:
    if project.current_version_id is None:
        return {}
    return connection.execute(select(project_versions.c.files).where(
        project_versions.c.project_id == project.id,
        project_versions.c.id == project.current_version_id,
    )).scalar_one()


def project_detail(connection: Connection, project: RowMapping) -> Project:
    return Project.model_validate({**project, "files": current_files(connection, project)})


@router.get("")
def list_projects(request: Request, response: Response) -> ProjectList:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        session_id = require_session(connection, request)
        rows = connection.execute(
            select(projects)
            .where(projects.c.session_id == session_id)
            .order_by(projects.c.updated_at.desc(), projects.c.id)
        ).mappings()
        return ProjectList(projects=[Project.model_validate(row) for row in rows])


@router.post("", status_code=201, dependencies=[Depends(require_origin)])
def create_project(body: ProjectName, request: Request, response: Response) -> Project:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        session_id = require_session(connection, request)
        project = connection.execute(
            insert(projects).values(id=uuid4(), session_id=session_id, name=body.name).returning(projects)
        ).mappings().one()
        return Project.model_validate(project)


@router.get("/{project_id}")
def open_project(project_id: UUID, request: Request, response: Response) -> Project:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().connect() as connection:
        session_id = require_session(connection, request)
        return project_detail(connection, owned_project(connection, session_id, project_id))


@router.patch("/{project_id}", dependencies=[Depends(require_origin)])
def rename_project(project_id: UUID, body: ProjectName, request: Request, response: Response) -> Project:
    response.headers["Cache-Control"] = "no-store"
    with configured_database().begin() as connection:
        session_id = require_session(connection, request)
        owned_project(connection, session_id, project_id, lock=True)
        project = connection.execute(
            update(projects).where(projects.c.id == project_id)
            .values(name=body.name, updated_at=func.now()).returning(projects)
        ).mappings().one()
        return project_detail(connection, project)
