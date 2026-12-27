"""Read access to published curriculum files."""

import asyncio
from pathlib import Path
from typing import Annotated, Protocol, cast

from fastapi import Depends, Request

from app.core.config import Settings


class ContentNotFoundError(Exception):
    """The requested file does not exist in storage."""


class ContentStorage(Protocol):
    async def read(self, key: str) -> bytes:
        """Return a file's contents, or raise ContentNotFoundError.

        Other failures, such as an unreachable service, raise OSError.
        """
        ...


class LocalStorage:
    """Files below one directory on the local filesystem."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, key)

    def _read(self, key: str) -> bytes:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            raise ContentNotFoundError(key)
        return path.read_bytes()


def create_storage(settings: Settings) -> ContentStorage:
    if settings.storage_bucket is not None:
        raise NotImplementedError("S3-compatible storage is not supported yet; unset STORAGE_*")
    return LocalStorage(settings.content_dir)


def get_storage(request: Request) -> ContentStorage:
    return cast(ContentStorage, request.app.state.storage)


StorageDep = Annotated[ContentStorage, Depends(get_storage)]
