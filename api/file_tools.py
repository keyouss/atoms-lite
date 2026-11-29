from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from api.generated_files import MAX_FILE_BYTES, GeneratedApp, validate_workspace_path

MAX_FILE_OPERATIONS = 48


class FileToolError(ValueError):
    pass


class FilePath(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    path: str

    @field_validator("path")
    @classmethod
    def validate_path(cls, path: str) -> str:
        validate_workspace_path(path)
        return path


class WriteFile(FilePath):
    tool: Literal["create_file", "update_file"]
    content: str = Field(max_length=MAX_FILE_BYTES)

    @field_validator("content")
    @classmethod
    def validate_content(cls, content: str) -> str:
        if "\x00" in content or len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError("A file contains unsupported characters or exceeds the size limit.")
        return content


class DeleteFile(FilePath):
    tool: Literal["delete_file"]


class RenameFile(FilePath):
    tool: Literal["rename_file"]
    new_path: str

    @field_validator("new_path")
    @classmethod
    def validate_destination(cls, path: str) -> str:
        validate_workspace_path(path)
        return path


FileOperation = Annotated[WriteFile | DeleteFile | RenameFile, Field(discriminator="tool")]


def list_files(files: dict[str, str]) -> list[str]:
    return sorted(files)


def read_file(files: dict[str, str], path: str) -> str:
    try:
        validate_workspace_path(path)
    except ValueError as error:
        raise FileToolError(str(error)) from None
    if path not in files:
        raise FileToolError(f"File does not exist: {path}")
    return files[path]


def _require_available_path(files: dict[str, str], path: str) -> None:
    key = path.casefold()
    for existing in files:
        existing_key = existing.casefold()
        if key == existing_key or key.startswith(f"{existing_key}/") or existing_key.startswith(f"{key}/"):
            raise FileToolError(f"The destination conflicts with an existing file or directory: {path}")


def apply_file_operations(original: dict[str, str], operations: list[FileOperation]) -> dict[str, str]:
    files = original.copy()
    for operation in operations:
        path = operation.path
        if isinstance(operation, WriteFile) and operation.tool == "create_file":
            _require_available_path(files, path)
            files[path] = operation.content
            continue

        content = read_file(files, path)
        if isinstance(operation, WriteFile):
            files[path] = operation.content
        else:
            del files[path]
            if isinstance(operation, RenameFile):
                _require_available_path(files, operation.new_path)
                files[operation.new_path] = content

    try:
        return GeneratedApp(summary="File changes", files=files).files
    except ValidationError:
        raise FileToolError("Keep a nonempty /App.tsx and stay within the workspace file and size limits.") from None
