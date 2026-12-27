"""Cross-site request forgery protection.

Browsers state where a request comes from in headers that pages cannot forge. Requests that can
change something are refused unless they come from this site, so forms need no hidden tokens.
"""

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Called by servers, not browsers, and authenticated by signature instead of cookies.
EXEMPT_PREFIX = "/webhooks/"


class CrossSiteRequestMiddleware:
    def __init__(self, app: ASGIApp, origin: str) -> None:
        self._app = app
        self._origin = origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] in SAFE_METHODS
            or scope["path"].startswith(EXEMPT_PREFIX)
            or self._is_same_origin(Headers(scope=scope))
        ):
            await self._app(scope, receive, send)
            return
        response = PlainTextResponse("Cross-site request refused", status_code=403)
        await response(scope, receive, send)

    def _is_same_origin(self, headers: Headers) -> bool:
        fetch_site = headers.get("sec-fetch-site")
        if fetch_site is not None:
            return fetch_site == "same-origin"
        # Older browsers, and sites served over plain HTTP.
        return headers.get("origin") == self._origin
