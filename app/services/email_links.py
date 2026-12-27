"""One-time links that prove someone receives an account's email. Callers commit."""

from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, hash_token, new_token
from app.models import EmailLink, LinkPurpose, User, UserSession

LIFETIMES = {
    LinkPurpose.RESET_PASSWORD: timedelta(hours=1),
    LinkPurpose.VERIFY_EMAIL: timedelta(days=1),
}
# Keeps the site from being used to flood someone's inbox.
LINKS_PER_HOUR = 3


async def create_link(session: AsyncSession, user: User, purpose: LinkPurpose) -> str | None:
    """Return a new token, or None if this account was sent too many recently."""
    # Simultaneous requests for one account wait here, so that they are all counted.
    await session.execute(select(User.id).where(User.id == user.id).with_for_update())
    hour_ago = func.now() - timedelta(hours=1)
    await session.execute(
        delete(EmailLink).where(
            EmailLink.user_id == user.id,
            EmailLink.expires_at <= func.now(),
            EmailLink.created_at <= hour_ago,
        )
    )
    recent = await session.scalar(
        select(func.count())
        .select_from(EmailLink)
        .where(
            EmailLink.user_id == user.id,
            EmailLink.purpose == purpose,
            EmailLink.created_at > hour_ago,
        )
    )
    if recent is not None and recent >= LINKS_PER_HOUR:
        return None
    token = new_token()
    session.add(
        EmailLink(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(token),
            email=user.email,
            expires_at=func.now() + LIFETIMES[purpose],
        )
    )
    await session.flush()
    return token


async def create_reset_link(session: AsyncSession, email: str) -> tuple[User, str] | None:
    """Return the active account with this address and a token for it."""
    # PostgreSQL text cannot contain null characters.
    email = email.replace("\0", "")
    user = await session.scalar(
        select(User).where(func.lower(User.email) == func.lower(email), User.is_active)
    )
    if user is None:
        return None
    token = await create_link(session, user, LinkPurpose.RESET_PASSWORD)
    return (user, token) if token is not None else None


async def find_link_user(session: AsyncSession, token: str, purpose: LinkPurpose) -> User | None:
    """Return the account a link belongs to, if the link still works."""
    return await session.scalar(
        select(User)
        .join(EmailLink, EmailLink.user_id == User.id)
        .where(
            EmailLink.token_hash == hash_token(token),
            EmailLink.purpose == purpose,
            EmailLink.expires_at > func.now(),
            EmailLink.email == User.email,
            User.is_active,
        )
        # Whoever uses a link first makes others wait, and they then find it gone.
        .with_for_update()
    )


async def reset_password(session: AsyncSession, token: str, password: str) -> bool:
    """Set a new password and end every login. Returns whether the link worked."""
    user = await find_link_user(session, token, LinkPurpose.RESET_PASSWORD)
    if user is None:
        return False
    user.hashed_password = await hash_password(password)
    if user.email_verified_at is None:
        # Someone else may have registered this address and connected their own GitHub account.
        user.github_id = None
        user.avatar_url = None
        user.email_verified_at = func.now()
    await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    await session.execute(delete(EmailLink).where(EmailLink.user_id == user.id))
    await session.flush()
    return True


async def verify_email(session: AsyncSession, user: User, token: str) -> bool:
    """Record that a logged-in person receives their email. Returns whether the link worked."""
    owner = await find_link_user(session, token, LinkPurpose.VERIFY_EMAIL)
    if owner is None or owner.id != user.id:
        return False
    user.email_verified_at = func.now()
    await session.execute(
        delete(EmailLink).where(
            EmailLink.user_id == user.id, EmailLink.purpose == LinkPurpose.VERIFY_EMAIL
        )
    )
    await session.flush()
    return True
