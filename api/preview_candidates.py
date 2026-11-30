from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from sqlalchemy import Connection, RowMapping, select

from api.http import ApiError
from api.models import generation_candidates


class Candidate(BaseModel):
    id: UUID
    base_version_id: UUID | None
    files: dict[str, str]
    repair_count: int


class PreviewDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    kind: Literal["compile", "runtime", "unavailable"]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3200)]
    path: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None

    @field_validator("message", "path")
    @classmethod
    def validate_text(cls, value: str | None) -> str | None:
        if value is not None and b"\x00" in value.encode("utf-8"):
            raise ValueError("The preview diagnostic contains unsupported characters.")
        return value


class PreviewObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    candidate_id: UUID
    outcome: Literal["compiled", "error"]
    diagnostic: PreviewDiagnostic | None = None

    @model_validator(mode="after")
    def validate_observation(self) -> "PreviewObservation":
        if (self.outcome == "error") != (self.diagnostic is not None):
            raise ValueError("Provide a diagnostic for an error outcome.")
        return self


def read_candidate(connection: Connection, run_id: UUID, *, lock: bool = False) -> RowMapping:
    statement = select(generation_candidates).where(generation_candidates.c.run_id == run_id)
    if lock:
        statement = statement.with_for_update()
    candidate = connection.execute(statement).mappings().one_or_none()
    if candidate is None:
        raise ApiError(404, "candidate_not_found", "Preview candidate not found.")
    return candidate
