import os
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.requests import ClientDisconnect

MAX_BODY_BYTES = 32 * 1024


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code

    def response(self) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": self.code, "message": str(self)}},
            status_code=self.status,
            headers={"Cache-Control": "no-store"},
        )


def secure_cookies() -> bool:
    return os.getenv("VERCEL") == "1" or os.getenv("APP_ENV") != "development"


def require_origin(request: Request) -> None:
    scheme = "https" if secure_cookies() else request.url.scheme
    if request.headers.get("origin") != f"{scheme}://{request.url.netloc}":
        raise ApiError(403, "invalid_origin", "Submit changes from the Atoms Lite workspace.")


class BoundedBodyRoute(APIRoute):
    max_body_bytes = MAX_BODY_BYTES

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            if request.method not in {"POST", "PATCH"}:
                return await handle(request)

            body = bytearray()
            try:
                async for chunk in request.stream():
                    if len(body) + len(chunk) > self.max_body_bytes:
                        raise ApiError(
                            413, "request_too_large", f"Keep the request below {self.max_body_bytes // 1024} KiB."
                        )
                    body.extend(chunk)
            except ClientDisconnect:
                raise ApiError(400, "request_interrupted", "The request was interrupted. Try again.") from None

            received = False

            async def receive() -> dict[str, Any]:
                nonlocal received
                if received:
                    return await request.receive()
                received = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            return await handle(Request(request.scope, receive=receive))

        return bounded


class FileBodyRoute(BoundedBodyRoute):
    # A saved UTF-8 file map can expand when serialized with JSON escapes.
    max_body_bytes = 512 * 1024
