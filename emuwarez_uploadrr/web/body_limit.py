"""Maximum size of a request body: FastAPI reads the whole of it before the route (and its login check) runs."""
from __future__ import annotations

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from ..i18n import t

# Room for the largest request the interface sends: a run of `MAX_RUN_ITEMS` uploads, a few KB each with their checks.
MAX_BODY_BYTES = 16 * 1024 ** 2

# These read the body as it arrives, after their own login check and with a limit of their own.
STREAMED_PATHS = ("/api/maintenance/backups/upload", "/mcp")


def _message() -> str:
    return t("La petición pasa de {mb} MB", mb=MAX_BODY_BYTES // 1024 ** 2)


class BodyLimit:
    """Pure ASGI middleware, like `SecurityHeaders`. A declared size over the limit is answered with a 413 without
    reading it; a body that doesn't declare one (chunked) is counted as it arrives and cut off at the limit."""

    def __init__(self, app, streamed: tuple[str, ...] = ()):
        self.app = app
        self.streamed = streamed

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in self.streamed:
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            await JSONResponse({"detail": _message()}, status_code=413)(scope, receive, send)
            return
        received = 0

        async def receive_counting():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    # Raised where the route reads its body: FastAPI passes an HTTPException on as its response.
                    raise HTTPException(status_code=413, detail=_message())
            return message

        await self.app(scope, receive_counting, send)
