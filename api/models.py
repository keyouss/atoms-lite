from sqlalchemy import (
    Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

anonymous_sessions = Table(
    "anonymous_sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("last_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

projects = Table(
    "projects",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("session_id", Uuid, ForeignKey("anonymous_sessions.id"), nullable=False),
    Column("name", String(100), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("current_version_id", Uuid),
)
Index("ix_projects_session_updated", projects.c.session_id, projects.c.updated_at.desc())

project_versions = Table(
    "project_versions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("project_id", Uuid, ForeignKey("projects.id"), nullable=False),
    Column("version_number", Integer, nullable=False),
    Column("files", JSONB, nullable=False),
    Column("summary", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("created_from_version_id", Uuid, ForeignKey("project_versions.id")),
    UniqueConstraint("project_id", "version_number"),
)

generation_runs = Table(
    "generation_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("project_id", Uuid, ForeignKey("projects.id"), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("finished_at", DateTime(timezone=True)),
    Column("version_id", Uuid, ForeignKey("project_versions.id")),
    Column("error_code", String(64)),
    Column("safe_error_message", Text),
    Column("stage_history", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("metadata", JSONB),
)
Index("ix_runs_project_created", generation_runs.c.project_id, generation_runs.c.created_at.desc())
Index(
    "ix_runs_active_project", generation_runs.c.project_id, unique=True,
    postgresql_where=generation_runs.c.finished_at.is_(None),
)

generation_candidates = Table(
    "generation_candidates",
    metadata,
    Column("run_id", Uuid, ForeignKey("generation_runs.id"), primary_key=True),
    Column("id", Uuid, nullable=False),
    Column("base_version_id", Uuid, ForeignKey("project_versions.id")),
    Column("files", JSONB, nullable=False),
    Column("summary", Text, nullable=False),
    Column("notes", JSONB, nullable=False),
    Column("diagnostic", JSONB),
    Column("repair_count", Integer, nullable=False, server_default=text("0")),
)

messages = Table(
    "messages",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("project_id", Uuid, ForeignKey("projects.id"), nullable=False),
    Column("generation_run_id", Uuid, ForeignKey("generation_runs.id")),
    Column("role", String(12), nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("metadata", JSONB),
)
Index("ix_messages_project_created", messages.c.project_id, messages.c.created_at, messages.c.id)
