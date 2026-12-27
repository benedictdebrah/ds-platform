"""Validation for project submissions."""

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict

from app.schemas.manifest import HttpsUrl

FIELD_MESSAGES = {
    "repo_url": "Enter a GitHub repository address, such as https://github.com/you/project.",
    "notebook_or_demo_url": "Enter an address that starts with https://, or leave this empty.",
}

_REPOSITORY_PATH = re.compile(r"/[A-Za-z0-9-]+/[A-Za-z0-9._-]+(/.*)?")


def _without_credentials(url: HttpsUrl) -> HttpsUrl:
    """Refuse addresses such as https://user:token@example.org, which would expose a secret."""
    if url.username is not None or url.password is not None:
        raise ValueError("the address contains login details")
    return url


def _github_repository(url: HttpsUrl) -> HttpsUrl:
    """Accept a repository or a folder inside one."""
    if url.host not in ("github.com", "www.github.com"):
        raise ValueError("not a GitHub address")
    if not _REPOSITORY_PATH.fullmatch(url.path or ""):
        raise ValueError("not a repository")
    return url


def _empty_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


PublicUrl = Annotated[HttpsUrl, AfterValidator(_without_credentials)]


class Submission(BaseModel):
    """A learner's solution to a project."""

    model_config = ConfigDict(str_strip_whitespace=True, hide_input_in_errors=True)

    repo_url: Annotated[PublicUrl, AfterValidator(_github_repository)]
    notebook_or_demo_url: Annotated[PublicUrl | None, BeforeValidator(_empty_to_none)] = None
    is_public: bool = False
