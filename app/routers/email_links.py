"""Password reset and email verification. Hidden until an email provider is configured."""

import logging
from typing import Annotated, cast
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, Response
from fastapi import status as http_status
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.core.auth import CurrentUserDep, SettingsDep
from app.core.database import Database, DatabaseDep, SessionDep
from app.core.templating import SITE_NAME, render
from app.models import LinkPurpose, User
from app.schemas.auth import FIELD_MESSAGES, NewEmail, NewPassword
from app.schemas.forms import field_errors
from app.services import accounts, email_links
from app.services.mail import Mailer

logger = logging.getLogger(__name__)

router = APIRouter(tags=["authentication"], include_in_schema=False)

FormText = Annotated[str, Form()]

RESET_TEXT = """Hello {username},

someone asked to reset your password for {site}. To choose a new one, open:

{link}

The link works once, within one hour. If this was not you, ignore this email.
Your password stays the same.
"""
VERIFY_TEXT = """Hello {username},

welcome to {site}. To confirm that this is your email address, open:

{link}

The link works for one day. If you did not create an account, ignore this email.
"""


def get_mailer(request: Request) -> Mailer | None:
    return cast(Mailer | None, request.app.state.mailer)


OptionalMailerDep = Annotated[Mailer | None, Depends(get_mailer)]


def require_mailer(mailer: OptionalMailerDep) -> Mailer:
    if mailer is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND)
    return mailer


MailerDep = Annotated[Mailer, Depends(require_mailer)]


async def queue_verification(
    session: SessionDep, tasks: BackgroundTasks, mailer: Mailer, origin: str, user: User
) -> bool:
    """Create a link, commit, and send it after the response. Returns whether it was allowed."""
    token = await email_links.create_link(session, user, LinkPurpose.VERIFY_EMAIL)
    await session.commit()
    if token is None:
        return False
    text = VERIFY_TEXT.format(
        username=user.username,
        site=SITE_NAME,
        link=f"{origin}/verify-email?{urlencode({'token': token})}",
    )
    tasks.add_task(mailer.send, user.email, "Confirm your email address", text)
    return True


async def send_reset(database: Database, mailer: Mailer, origin: str, email: str) -> None:
    async for session in database.session():
        created = await email_links.create_reset_link(session, email)
        await session.commit()
    if created is None:
        return
    user, token = created
    text = RESET_TEXT.format(
        username=user.username,
        site=SITE_NAME,
        link=f"{origin}/password-reset/new?{urlencode({'token': token})}",
    )
    await mailer.send(user.email, "Choose a new password", text)


@router.get("/password-reset")
async def show_reset_request(request: Request, _: MailerDep) -> Response:
    return render(request, "auth/reset_request.html", None, sent=False)


@router.post("/password-reset")
async def request_reset(
    request: Request,
    tasks: BackgroundTasks,
    database: DatabaseDep,
    mailer: MailerDep,
    settings: SettingsDep,
    email: FormText = "",
) -> Response:
    # Everything happens after the response, so that neither its text nor its speed shows
    # whether the account exists.
    tasks.add_task(send_reset, database, mailer, settings.origin, email.strip())
    return render(request, "auth/reset_request.html", None, sent=True)


@router.get("/password-reset/new")
async def show_new_password(
    request: Request, session: SessionDep, _: MailerDep, token: str = ""
) -> Response:
    user = await email_links.find_link_user(session, token, LinkPurpose.RESET_PASSWORD)
    return _new_password_page(request, token if user else None)


@router.post("/password-reset/new")
async def set_new_password(
    request: Request,
    session: SessionDep,
    _: MailerDep,
    token: FormText = "",
    password: FormText = "",
) -> Response:
    try:
        form = NewPassword(password=password)
    except ValidationError as error:
        return _new_password_page(request, token, field_errors(error, FIELD_MESSAGES))
    if not await email_links.reset_password(session, token, form.password):
        return _new_password_page(request, None)
    await session.commit()
    return RedirectResponse("/login?reset=done", http_status.HTTP_303_SEE_OTHER)


def _new_password_page(
    request: Request, token: str | None, errors: dict[str, str] | None = None
) -> Response:
    status_code = http_status.HTTP_200_OK
    if token is None:
        status_code = http_status.HTTP_400_BAD_REQUEST
    elif errors:
        status_code = http_status.HTTP_422_UNPROCESSABLE_CONTENT
    return render(
        request,
        "auth/new_password.html",
        None,
        status_code=status_code,
        token=token,
        errors=errors or {},
    )


@router.get("/verify-email")
async def show_verification(
    request: Request, user: CurrentUserDep, _: MailerDep, token: str = ""
) -> Response:
    # Mail programs open links to check them, so only the button verifies the address.
    return render(request, "auth/verify_email.html", user, token=token, failed=False)


@router.post("/verify-email")
async def verify_email(
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
    _: MailerDep,
    token: FormText = "",
) -> Response:
    if user.email_verified_at is None and not await email_links.verify_email(session, user, token):
        return render(
            request,
            "auth/verify_email.html",
            user,
            status_code=http_status.HTTP_400_BAD_REQUEST,
            token="",
            failed=True,
        )
    await session.commit()
    return RedirectResponse("/account", http_status.HTTP_303_SEE_OTHER)


@router.post("/account/verification")
async def resend_verification(
    request: Request,
    tasks: BackgroundTasks,
    session: SessionDep,
    user: CurrentUserDep,
    mailer: MailerDep,
    settings: SettingsDep,
) -> Response:
    if user.email_verified_at is not None:
        return RedirectResponse("/account", http_status.HTTP_303_SEE_OTHER)
    allowed = await queue_verification(session, tasks, mailer, settings.origin, user)
    return _account_page(request, user, sent=allowed, limited=not allowed)


@router.post("/account/email")
async def change_email(
    request: Request,
    tasks: BackgroundTasks,
    session: SessionDep,
    user: CurrentUserDep,
    mailer: MailerDep,
    settings: SettingsDep,
    email: FormText = "",
    password: FormText = "",
) -> Response:
    """Correct the address of an account whose email is not verified yet."""
    if user.email_verified_at is not None:
        return RedirectResponse("/account", http_status.HTTP_303_SEE_OTHER)
    # Read again after a failed write, which would otherwise expire the loaded account.
    user_id: UUID = user.id
    try:
        address = NewEmail(email=email).email
        changed = await accounts.change_unverified_email(session, user, address, password)
        problem = None if changed else "The password is incorrect."
    except ValidationError:
        problem = FIELD_MESSAGES["email"]
    except accounts.AccountConflictError:
        problem = "An account with this email already exists."
    if problem is not None:
        await session.rollback()
        current = await session.get_one(User, user_id)
        return _account_page(request, current, error=problem, email=email)
    allowed = await queue_verification(session, tasks, mailer, settings.origin, user)
    return _account_page(request, user, sent=allowed, limited=not allowed)


def _account_page(request: Request, user: User, **context: object) -> Response:
    status_code = http_status.HTTP_200_OK
    if context.get("error"):
        status_code = http_status.HTTP_422_UNPROCESSABLE_CONTENT
    elif context.get("limited"):
        status_code = http_status.HTTP_429_TOO_MANY_REQUESTS
    return render(
        request,
        "auth/account.html",
        user,
        status_code=status_code,
        github_enabled=request.app.state.github is not None,
        **context,
    )
