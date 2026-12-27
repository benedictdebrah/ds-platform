"""Security headers, and static files that browsers check for updates."""

from pathlib import Path

from starlette.datastructures import MutableHeaders
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Only the platform's own script files run. Inline styles are allowed because KaTeX, Plotly and
# Quarto tables depend on them.
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "object-src 'none'",
        "base-uri 'none'",
        # Browsers also apply this to the redirect that starts GitHub login.
        "form-action 'self' https://github.com",
        "frame-ancestors 'none'",
    )
)

PYTHON_WORKER = "python-worker.js"


def python_worker_policy(origin: str) -> str:
    """Return the rules for the worker that runs lesson code and learners' own code.

    It can read static files and published lesson files, and reach nothing else. Without this, code
    that somebody was talked into running could act on their account.
    """
    return "; ".join(
        (
            "default-src 'none'",
            f"script-src {origin}/static/ 'wasm-unsafe-eval'",
            f"connect-src {origin}/static/ {origin}/content/",
        )
    )


# FastAPI's interactive documentation loads its scripts from another site.
DOCUMENTATION_PATH = "/docs"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                if scope["path"] != DOCUMENTATION_PATH:
                    headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
            await send(message)

        await self._app(scope, receive, send_with_headers)


class RevalidatedStaticFiles(StaticFiles):
    """Static files that browsers may store, but must check for a newer version before use."""

    def __init__(self, directory: Path, origin: str) -> None:
        super().__init__(directory=directory, check_dir=False)
        self._worker_policy = python_worker_policy(origin)

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        if path == PYTHON_WORKER:
            response.headers["Content-Security-Policy"] = self._worker_policy
        return response
