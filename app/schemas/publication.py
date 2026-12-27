"""Messages and files exchanged with the curriculum publishing workflow."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.manifest import SEGMENT, Identifier

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
HtmlPath = Annotated[
    str, StringConstraints(pattern=rf"^({SEGMENT}/)*{SEGMENT}\.html$", max_length=500)
]


class PublicationNotice(BaseModel):
    """The signed webhook payload announcing a published revision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", max_length=200)
    ]
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
    sequence: int = Field(ge=1, lt=2**63)
    publication_sha256: Sha256


class RenderedLesson(BaseModel):
    """A rendered page: a lesson, or the page about the project."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: HtmlPath
    sha256: Sha256


class Publication(BaseModel):
    """Index of a published revision, stored next to its files as publication.json.

    The webhook signs this file's checksum, and this file holds the checksums of the manifest and
    of every page, so the signature covers all of them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_sha256: Sha256
    lessons: dict[Identifier, RenderedLesson]
    about: RenderedLesson | None = None
