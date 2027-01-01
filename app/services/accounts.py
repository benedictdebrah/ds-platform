"""Accounts and login sessions. Callers commit."""

import secrets
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, hash_token, new_token, verify_password
from app.models import User, UserSession
from app.models.base import utc_now
from app.schemas.auth import Registration
from app.services.github import GitHubProfile

SESSION_LIFETIME = timedelta(days=30)
USERNAME_ATTEMPTS = 5

# What SQLite names when a value is taken, and the field it belongs to.
UNIQUE_FIELDS = {
    "uq_users_email_lower": "email",
    "uq_users_username_lower": "username",
    "users.github_id": "github_id",
}


class AccountConflictError(Exception):
    """Another account already uses this value."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class GitHubLoginError(Exception):
    """GitHub identified the person, but they cannot be logged in. The message is for them."""


async def register(session: AsyncSession, registration: Registration) -> User:
    user = User(
        email=registration.email,
        username=registration.username,
        hashed_password=await hash_password(registration.password),
    )
    await _save(session, user)
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    """Return the active account matching an email and password."""
    # SQLite's text functions stop at null characters.
    email = email.replace("\0", "")
    user = await session.scalar(select(User).where(func.lower(User.email) == func.lower(email)))
    valid, new_hash = await verify_password(password, user.hashed_password if user else None)
    if user is None or not valid or not user.is_active:
        return None
    if new_hash is not None:
        user.hashed_password = new_hash
    return user


async def log_in_with_github(session: AsyncSession, profile: GitHubProfile) -> User:
    """Return the account connected to a GitHub profile, creating it on first use."""
    user = await session.scalar(select(User).where(User.github_id == profile.id))
    if user is not None:
        if not user.is_active:
            raise GitHubLoginError("This account is disabled.")
        user.avatar_url = profile.avatar_url
        _trust_verified_email(user, profile)
        return user

    if profile.email is None:
        raise GitHubLoginError("Your GitHub account needs a verified email address.")

    username = profile.username
    for _ in range(USERNAME_ATTEMPTS):
        user = User(
            email=profile.email,
            email_verified_at=utc_now(),
            username=username,
            github_id=profile.id,
            avatar_url=profile.avatar_url,
        )
        try:
            await _save(session, user)
        except AccountConflictError as conflict:
            if conflict.field == "username":
                username = f"{profile.username}-{secrets.token_hex(3)}"
                continue
            # Registration does not verify emails. Joining the accounts here would let someone
            # register another person's email and later share their account.
            raise GitHubLoginError(
                "An account with your GitHub email already exists. "
                "Log in with its password, then connect GitHub from your account page."
            ) from conflict
        return user
    raise GitHubLoginError("No username could be chosen. Please try again.")


async def connect_github(session: AsyncSession, user: User, profile: GitHubProfile) -> None:
    """Let an existing account log in with GitHub."""
    if user.github_id not in (None, profile.id):
        raise GitHubLoginError("Your account is already connected to a different GitHub account.")
    user.github_id = profile.id
    user.avatar_url = profile.avatar_url
    _trust_verified_email(user, profile)
    try:
        await _save(session, user)
    except AccountConflictError as conflict:
        raise GitHubLoginError(
            "That GitHub account is already connected to another account."
        ) from conflict


def _trust_verified_email(user: User, profile: GitHubProfile) -> None:
    """GitHub only reports addresses it has verified, so the same one needs no second check."""
    if user.email_verified_at is None and (profile.email or "").lower() == user.email.lower():
        user.email_verified_at = utc_now()


async def change_unverified_email(
    session: AsyncSession, user: User, email: str, password: str
) -> bool:
    """Correct a mistyped address. Returns whether the password was right."""
    valid, _ = await verify_password(password, user.hashed_password)
    if valid:
        user.email = email
        await _save(session, user)
    return valid


async def _save(session: AsyncSession, user: User) -> None:
    """Write an account, relying on the database to detect conflicts without races."""
    try:
        async with session.begin_nested():
            session.add(user)
            await session.flush()
    except IntegrityError as error:
        for name, field in UNIQUE_FIELDS.items():
            if name in str(error.orig):
                raise AccountConflictError(field) from error
        raise


async def start_session(session: AsyncSession, user: User, previous: str | None) -> str:
    """Create a login session and return its token, replacing the browser's previous session."""
    if previous is not None:
        await end_session(session, previous)
    await session.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id, UserSession.expires_at <= utc_now()
        )
    )
    token = new_token()
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=utc_now() + SESSION_LIFETIME,
        )
    )
    await session.flush()
    return token


async def end_session(session: AsyncSession, token: str) -> None:
    await session.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))


async def find_session_user(session: AsyncSession, token: str) -> User | None:
    return await session.scalar(
        select(User)
        .join(User.sessions)
        .where(
            UserSession.token_hash == hash_token(token),
            UserSession.expires_at > utc_now(),
            User.is_active,
        )
    )
