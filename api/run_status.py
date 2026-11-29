from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import Connection, func, literal, update
from sqlalchemy.dialects.postgresql import JSONB

from api.models import generation_runs


def stage_entry(status: str) -> list[dict[str, str]]:
    return [{"status": status, "timestamp": datetime.now(timezone.utc).isoformat()}]


def stage_history(status: str):
    return generation_runs.c.stage_history.op("||")(literal(stage_entry(status), type_=JSONB))


def expire_runs(connection: Connection, project_id: UUID) -> None:
    # The longest supported model deadline is 180 seconds.
    connection.execute(update(generation_runs).where(
        generation_runs.c.project_id == project_id,
        generation_runs.c.finished_at.is_(None),
        generation_runs.c.updated_at < func.now() - timedelta(minutes=4),
    ).values(
        status="failed", finished_at=func.now(), updated_at=func.now(), stage_history=stage_history("failed"),
        error_code="run_interrupted", safe_error_message="Generation was interrupted. Try again.",
    ))
