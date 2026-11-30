import json
import re
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints
from pydantic import ValidationError, field_validator

MAX_FILES = 24
MAX_FILE_BYTES = 32 * 1024
MAX_TOTAL_BYTES = 72 * 1024
MAX_MODEL_OUTPUT_BYTES = 256 * 1024
ALLOWED_EXTENSIONS = {".ts", ".tsx", ".css", ".json"}
PATH_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
WINDOWS_DEVICE = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", re.IGNORECASE)
RESERVED_NAMES = {"package.json", "package-lock.json", "tsconfig.json", "jsconfig.json", "node_modules"}
TEMPLATE_ENTRYPOINTS = {"/index.ts", "/index.tsx"}


class GenerationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _byte_length(value: str) -> int:
    if "\x00" in value:
        raise ValueError("NUL characters are not supported.")
    return len(value.encode("utf-8"))


def validate_workspace_path(path: str) -> None:
    if not path.startswith("/") or len(path) > 160:
        raise ValueError("Use a slash-prefixed path within the preview workspace.")

    for component in path[1:].split("/"):
        if (
            not PATH_PART.fullmatch(component)
            or component.endswith(".")
            or WINDOWS_DEVICE.fullmatch(component.split(".", 1)[0])
            or component.casefold() in RESERVED_NAMES
        ):
            raise ValueError("The file map contains an unsupported path.")

    if PurePosixPath(path).suffix not in ALLOWED_EXTENSIONS or path.casefold() in TEMPLATE_ENTRYPOINTS:
        raise ValueError("The file map contains an unsupported file type or reserved entry point.")


Summary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class GeneratedApp(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    summary: Summary
    files: dict[str, str] = Field(min_length=1, max_length=MAX_FILES)
    notes: list[Note] = Field(default_factory=list, max_length=8)
    _model_name: str | None = PrivateAttr(default=None)
    _token_usage: dict[str, int] | None = PrivateAttr(default=None)

    @property
    def model_name(self) -> str | None:
        return self._model_name

    @property
    def token_usage(self) -> dict[str, int] | None:
        return self._token_usage

    @field_validator("summary")
    @classmethod
    def validate_summary(cls, summary: str) -> str:
        _byte_length(summary)
        return summary

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, notes: list[str]) -> list[str]:
        for note in notes:
            _byte_length(note)
        return notes

    @field_validator("files")
    @classmethod
    def validate_files(cls, files: dict[str, str]) -> dict[str, str]:
        if not files.get("/App.tsx", "").strip():
            raise ValueError("The complete file map must contain a nonempty /App.tsx.")

        path_keys: set[str] = set()
        total_bytes = 0
        for path, content in files.items():
            validate_workspace_path(path)
            key = path.casefold()
            if key in path_keys:
                raise ValueError("The file map contains paths that differ only by case.")
            path_keys.add(key)
            length = _byte_length(content)
            if length > MAX_FILE_BYTES:
                raise ValueError("A generated file exceeds the per-file size limit.")
            total_bytes += length

        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError("The generated project exceeds the total file size limit.")
        return files


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("Non-JSON numeric constant.")


def parse_model_json(raw: str) -> object:
    try:
        if _byte_length(raw) > MAX_MODEL_OUTPUT_BYTES:
            raise ValueError("The provider output exceeds the size limit.")
        return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise GenerationError("generation_invalid_json", "The model did not return valid JSON.") from None


def parse_generated_output(raw: str) -> GeneratedApp:
    decoded = parse_model_json(raw)
    try:
        return GeneratedApp.model_validate(decoded)
    except ValidationError:
        raise GenerationError(
            "generation_invalid_files", "The model returned an invalid React file set."
        ) from None
