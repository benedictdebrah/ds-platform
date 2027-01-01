"""Registration, login, logout and GitHub sign-in."""

import hmac
import logging
from typing import Annotated, cast

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, Response, status
from fastapi.responses import RedirectResponse
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, ValidationError

from app.core.auth import (
    DEFAULT_DESTINATION,
    CookieJar,
    CookiesDep,
    CurrentUserDep,
    OptionalUserDep,
    SettingsDep,
    safe_destination,
)
from app.core.database import SessionDep, begin_writing
from app.core.security import new_token
from app.core.templating import render
from app.models import User
from app.routers.email_links import OptionalMailerDep, queue_verification
from app.schemas.auth import FIELD_MESSAGES, Registration
from app.schemas.forms import field_errors
from app.services import accounts
from app.services.github import CALLBACK_PATH, GitHubOAuth, GitHubUnavailableError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["authentication"], include_in_schema=False)

ATTEMPT_COOKIE = "github_login"
ATTEMPT_LIFETIME_SECONDS = 600

CONFLICT_MESSAGES = {
    "email": "An account with this email already exists.",
    "username": "This username is taken.",
}


def get_github(request: Request) -> GitHubOAuth | None:
    return cast(GitHubOAuth | None, request.app.state.github)


GitHubDep = Annotated[GitHubOAuth | None, Depends(get_github)]
FormText = Annotated[str, Form()]


class GitHubAttempt(BaseModel):
    """What the browser must bring back from GitHub, kept in a signed cookie."""

    state: str
    code_verifier: str
    destination: str
    # Set when a logged-in user is connecting GitHub to their account.
    user_id: str | None


def attempt_serializer(settings: SettingsDep) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key.get_secret_value(), salt="github-login")


SerializerDep = Annotated[URLSafeTimedSerializer, Depends(attempt_serializer)]


def redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status.HTTP_303_SEE_OTHER)


def login_page(
    request: Request, error: str | None = None, status_code: int = 200, **values: str
) -> Response:
    return render(
        request,
        "auth/login.html",
        None,
        status_code=status_code,
        error=error,
        values=values,
        github_enabled=get_github(request) is not None,
    )


def register_page(
    request: Request,
    errors: dict[str, str] | None = None,
    status_code: int = 200,
    **values: str,
) -> Response:
    return render(
        request,
        "auth/register.html",
        None,
        status_code=status_code,
        errors=errors or {},
        values=values,
        github_enabled=get_github(request) is not None,
    )


async def log_in(
    request: Request, session: SessionDep, cookies: CookieJar, user: User, destination: str
) -> Response:
    """Start a new session, commit, and continue to a page on this site."""
    token = await accounts.start_session(session, user, previous=cookies.get_session(request))
    await session.commit()
    response = redirect(safe_destination(destination))
    cookies.set_session(response, token)
    return response


@router.get("/register")
async def show_registration(
    request: Request, user: OptionalUserDep, next: str = DEFAULT_DESTINATION
) -> Response:
    if user is not None:
        return redirect(safe_destination(next))
    return register_page(request, next=safe_destination(next))


@router.post("/register")
async def register(
    request: Request,
    tasks: BackgroundTasks,
    session: SessionDep,
    cookies: CookiesDep,
    mailer: OptionalMailerDep,
    settings: SettingsDep,
    email: FormText = "",
    username: FormText = "",
    password: FormText = "",
    next: FormText = DEFAULT_DESTINATION,
) -> Response:
    values = {"email": email, "username": username, "next": safe_destination(next)}
    try:
        registration = Registration(email=email, username=username, password=password)
    except ValidationError as error:
        return register_page(
            request,
            field_errors(error, FIELD_MESSAGES),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            **values,
        )
    try:
        user = await accounts.register(session, registration)
    except accounts.AccountConflictError as conflict:
        errors = {conflict.field: CONFLICT_MESSAGES[conflict.field]}
        return register_page(request, errors, status.HTTP_409_CONFLICT, **values)
    if mailer is not None:
        await queue_verification(session, tasks, mailer, settings.origin, user)
    return await log_in(request, session, cookies, user, next)


@router.get("/login")
async def show_login(
    request: Request, user: OptionalUserDep, next: str = DEFAULT_DESTINATION, reset: str = ""
) -> Response:
    if user is not None:
        return redirect(safe_destination(next))
    return login_page(request, next=safe_destination(next), reset=reset)


@router.post("/login")
async def login(
    request: Request,
    session: SessionDep,
    cookies: CookiesDep,
    email: FormText = "",
    password: FormText = "",
    next: FormText = DEFAULT_DESTINATION,
) -> Response:
    user = await accounts.authenticate(session, email.strip(), password)
    if user is None:
        return login_page(
            request,
            "The email or password is incorrect.",
            status.HTTP_401_UNAUTHORIZED,
            email=email,
            next=safe_destination(next),
        )
    return await log_in(request, session, cookies, user, next)


@router.post("/logout")
async def logout(request: Request, session: SessionDep, cookies: CookiesDep) -> Response:
    if token := cookies.get_session(request):
        await accounts.end_session(session, token)
        await session.commit()
    response = redirect("/login")
    cookies.delete_session(response)
    return response


@router.get("/account")
async def account(request: Request, user: CurrentUserDep) -> Response:
    return render(
        request, "auth/account.html", user, github_enabled=get_github(request) is not None
    )


@router.post("/auth/github")
async def start_github_login(
    github: GitHubDep,
    cookies: CookiesDep,
    serializer: SerializerDep,
    user: OptionalUserDep,
    next: FormText = DEFAULT_DESTINATION,
) -> Response:
    """Go to GitHub to log in, or to connect GitHub when already logged in."""
    if github is None:
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    attempt = GitHubAttempt(
        state=new_token(),
        code_verifier=new_token(),
        destination=safe_destination(next),
        user_id=str(user.id) if user else None,
    )
    response = redirect(github.authorization_url(attempt.state, attempt.code_verifier))
    cookies.set(
        response,
        ATTEMPT_COOKIE,
        serializer.dumps(attempt.model_dump()),
        ATTEMPT_LIFETIME_SECONDS,
    )
    return response


@router.get(CALLBACK_PATH)
async def finish_github_login(
    request: Request,
    session: SessionDep,
    github: GitHubDep,
    cookies: CookiesDep,
    serializer: SerializerDep,
    user: OptionalUserDep,
    code: str = "",
    state: str = "",
) -> Response:
    if github is None:
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    try:
        attempt = _read_attempt(serializer, cookies.get(request, ATTEMPT_COOKIE), state)
        if attempt is None or not code:
            raise accounts.GitHubLoginError("GitHub login was cancelled or expired. Try again.")
        if attempt.user_id is not None and (user is None or str(user.id) != attempt.user_id):
            raise accounts.GitHubLoginError("Log in again before connecting GitHub.")
        profile = await github.fetch_profile(code, attempt.code_verifier)
        await begin_writing(session)
        if attempt.user_id is not None and user is not None:
            await accounts.connect_github(session, user, profile)
            await session.commit()
            response: Response = redirect("/account")
        else:
            account = await accounts.log_in_with_github(session, profile)
            response = await log_in(request, session, cookies, account, attempt.destination)
    except GitHubUnavailableError as error:
        logger.warning("GitHub login failed: %s", error)
        response = _github_failure(request, "GitHub could not complete the login. Try again.")
    except accounts.GitHubLoginError as error:
        response = _github_failure(request, str(error))
    cookies.delete(response, ATTEMPT_COOKIE)
    return response


def _github_failure(request: Request, message: str) -> Response:
    return login_page(request, message, status.HTTP_400_BAD_REQUEST, next=DEFAULT_DESTINATION)


def _read_attempt(
    serializer: URLSafeTimedSerializer, cookie: str | None, state: str
) -> GitHubAttempt | None:
    """Return the attempt this browser started, if it matches the returned state."""
    if cookie is None:
        return None
    try:
        attempt = GitHubAttempt.model_validate(
            serializer.loads(cookie, max_age=ATTEMPT_LIFETIME_SECONDS)
        )
    except (BadData, ValidationError):
        return None
    return attempt if hmac.compare_digest(attempt.state.encode(), state.encode()) else None
