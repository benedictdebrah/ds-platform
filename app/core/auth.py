"""Session cookies and the dependencies that identify the current user."""

from typing import Annotated, cast
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, Request, Response, status
from fastapi.responses import PlainTextResponse, RedirectResponse

from app.core.config import Settings
from app.core.database import SessionDep
from app.models import User
from app.services.accounts import SESSION_LIFETIME, find_session_user

DEFAULT_DESTINATION = "/dashboard"


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


SettingsDep = Annotated[Settings, Depends(get_settings)]


class CookieJar:
    """Sets cookies that scripts cannot read and other sites cannot send with form posts."""

    def __init__(self, settings: Settings) -> None:
        self._secure = settings.app_url.scheme == "https"

    def name(self, name: str) -> str:
        # Browsers only accept this prefix on cookies that no other subdomain could have set.
        return f"__Host-{name}" if self._secure else name

    def get(self, request: Request, name: str) -> str | None:
        return request.cookies.get(self.name(name))

    def set(self, response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            self.name(name),
            value,
            max_age=max_age,
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="lax",
        )

    def delete(self, response: Response, name: str) -> None:
        response.delete_cookie(
            self.name(name), path="/", secure=self._secure, httponly=True, samesite="lax"
        )

    def get_session(self, request: Request) -> str | None:
        return self.get(request, "session")

    def set_session(self, response: Response, token: str) -> None:
        self.set(response, "session", token, int(SESSION_LIFETIME.total_seconds()))

    def delete_session(self, response: Response) -> None:
        self.delete(response, "session")


def get_cookies(settings: SettingsDep) -> CookieJar:
    return CookieJar(settings)


CookiesDep = Annotated[CookieJar, Depends(get_cookies)]


async def get_optional_user(
    request: Request, session: SessionDep, cookies: CookiesDep
) -> User | None:
    token = cookies.get_session(request)
    return await find_session_user(session, token) if token else None


OptionalUserDep = Annotated[User | None, Depends(get_optional_user)]


class LoginRequiredError(Exception):
    """An anonymous visitor requested something that needs an account."""


def get_current_user(user: OptionalUserDep) -> User:
    if user is None:
        raise LoginRequiredError
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def handle_login_required(request: Request, _: Exception) -> Response:
    """Send people to the login page, and refuse other requests."""
    if request.headers.get("hx-request") == "true":
        # HTMX follows this header by loading the whole login page.
        page = urlsplit(request.headers.get("hx-current-url", "")).path
        return PlainTextResponse(
            "Login required",
            status.HTTP_401_UNAUTHORIZED,
            headers={"HX-Redirect": _login_url(page or DEFAULT_DESTINATION)},
        )
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        destination = request.url.path
        if request.url.query:
            destination += f"?{request.url.query}"
        return RedirectResponse(_login_url(destination), status.HTTP_303_SEE_OTHER)
    return PlainTextResponse("Login required", status.HTTP_401_UNAUTHORIZED)


def _login_url(destination: str) -> str:
    return f"/login?{urlencode({'next': destination})}"


def safe_destination(destination: str) -> str:
    """Return a path on this site, so that login links cannot send people elsewhere."""
    is_local = (
        destination.startswith("/")
        and not destination.startswith("//")
        # Browsers read backslashes as slashes and drop control characters.
        and "\\" not in destination
        and destination.isprintable()
    )
    return destination if is_local else DEFAULT_DESTINATION
