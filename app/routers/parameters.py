"""Values taken from addresses."""

import re
from typing import Annotated

from fastapi import HTTPException, status
from pydantic import AfterValidator

_SLUG = re.compile(r"[a-z0-9-]+")


def _possible_slug(value: str) -> str:
    """Answer "not found" for text no slug can have, some of which PostgreSQL would refuse."""
    if not _SLUG.fullmatch(value):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return value


Slug = Annotated[str, AfterValidator(_possible_slug)]
