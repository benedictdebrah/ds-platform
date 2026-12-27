"""GitHub OAuth. Access tokens are used once to read the profile and are never stored."""

from typing import Any

import httpx2
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.core.config import Settings

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105 - not a secret
API_URL = "https://api.github.com"
CALLBACK_PATH = "/auth/github/callback"
SCOPE = "read:user user:email"
TIMEOUT_SECONDS = 10


class GitHubUnavailableError(Exception):
    """GitHub refused the login attempt or could not be reached."""


class GitHubProfile(BaseModel):
    id: int
    username: str
    avatar_url: str | None
    # The primary address, only if GitHub has verified it.
    email: str | None


class _User(BaseModel):
    id: int
    login: str
    avatar_url: str | None = None


class _Email(BaseModel):
    email: str
    primary: bool
    verified: bool


_emails = TypeAdapter(list[_Email])


class GitHubOAuth:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._options: dict[str, Any] = {
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "scope": SCOPE,
            "code_challenge_method": "S256",
            "timeout": TIMEOUT_SECONDS,
            "transport": transport,
        }

    def authorization_url(self, state: str, code_verifier: str) -> str:
        client = AsyncOAuth2Client(**self._options)
        url, _ = client.create_authorization_url(
            AUTHORIZE_URL, state=state, code_verifier=code_verifier
        )
        return str(url)

    async def fetch_profile(self, code: str, code_verifier: str) -> GitHubProfile:
        """Exchange an authorization code for the person's profile."""
        try:
            async with AsyncOAuth2Client(**self._options) as client:
                await client.fetch_token(TOKEN_URL, code=code, code_verifier=code_verifier)
                user = _User.model_validate_json(await _get(client, "/user"))
                emails = _emails.validate_json(await _get(client, "/user/emails"))
        except (AuthlibBaseError, httpx2.HTTPError, ValidationError) as error:
            raise GitHubUnavailableError(type(error).__name__) from error
        return GitHubProfile(
            id=user.id,
            username=user.login,
            avatar_url=user.avatar_url,
            email=next((entry.email for entry in emails if entry.primary and entry.verified), None),
        )


async def _get(client: httpx2.AsyncClient, path: str) -> bytes:
    response = await client.get(API_URL + path, headers={"Accept": "application/vnd.github+json"})
    response.raise_for_status()
    return response.content


def create_github(settings: Settings) -> GitHubOAuth | None:
    if settings.github_client_id is None or settings.github_client_secret is None:
        return None
    return GitHubOAuth(
        settings.github_client_id,
        settings.github_client_secret.get_secret_value(),
        settings.origin + CALLBACK_PATH,
    )
