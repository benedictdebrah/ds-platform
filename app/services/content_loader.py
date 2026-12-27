"""Loads rendered lessons and their images from published revisions.

Published files never change: every revision has its own folder. They can therefore be cached
without expiry, and a new revision is picked up as soon as the database refers to it.
"""

import asyncio
import hashlib
import logging
import posixpath
import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Annotated, cast
from urllib.parse import urlsplit, urlunsplit

from fastapi import Depends, Request

from app.services.storage import ContentNotFoundError, ContentStorage

logger = logging.getLogger(__name__)

CACHE_BYTES = 64 * 1024 * 1024
CONTENT_URL = "/content"
REVISIONS_PREFIX = "revisions/"

_TAG = re.compile(r"<[a-zA-Z][^>]*>")
_LINK = re.compile(r'(\s(?:src|href)=")([^"]*)(")')


class ContentUnavailableError(Exception):
    """A published file is missing, damaged or temporarily unreachable."""


class ContentCache:
    """Keeps the most recently used files in memory, up to a total size."""

    def __init__(self, max_bytes: int) -> None:
        self._max_bytes = max_bytes
        self._size = 0
        self._items: OrderedDict[str, bytes] = OrderedDict()

    def get(self, key: str) -> bytes | None:
        content = self._items.get(key)
        if content is not None:
            self._items.move_to_end(key)
        return content

    def put(self, key: str, content: bytes) -> None:
        # One large file should not push out everything else.
        if key in self._items or len(content) > self._max_bytes // 4:
            return
        self._items[key] = content
        self._size += len(content)
        while self._size > self._max_bytes:
            _, removed = self._items.popitem(last=False)
            self._size -= len(removed)


class ContentLoader:
    def __init__(self, storage: ContentStorage, cache_bytes: int = CACHE_BYTES) -> None:
        self._storage = storage
        self._cache = ContentCache(cache_bytes)
        self._loading: dict[str, asyncio.Task[bytes]] = {}

    async def lesson_html(self, location: str, sha256: str) -> str:
        """Return a lesson's HTML after checking it against its published checksum."""

        async def load() -> bytes:
            content = await self._storage.read(location)
            if hashlib.sha256(content).hexdigest() != sha256:
                raise ContentUnavailableError(f"{location} does not match its checksum")
            return rewrite_links(content.decode(), location).encode()

        return (await self._cached(f"{location}#{sha256}", load)).decode()

    async def asset(self, revision: str, path: str) -> bytes:
        """Return an image or data file. Raises ContentNotFoundError when there is none."""
        location = f"{REVISIONS_PREFIX}{revision}/{path}"
        return await self._cached(location, lambda: self._storage.read(location))

    async def _cached(self, key: str, load: Callable[[], Awaitable[bytes]]) -> bytes:
        content = self._cache.get(key)
        if content is not None:
            return content
        # Simultaneous requests for the same file share one download.
        task = self._loading.get(key)
        if task is None:
            task = asyncio.create_task(self._load(key, load))
            self._loading[key] = task
            task.add_done_callback(lambda _: self._loading.pop(key, None))
        # Shielded, so that one visitor leaving does not cancel it for the others.
        return await asyncio.shield(task)

    async def _load(self, key: str, load: Callable[[], Awaitable[bytes]]) -> bytes:
        try:
            content = await load()
        except (OSError, UnicodeDecodeError) as error:
            raise ContentUnavailableError(f"{key} could not be read: {error}") from error
        self._cache.put(key, content)
        return content


async def load_lesson(
    loader: ContentLoader, location: str | None, sha256: str | None
) -> str | None:
    """Return a lesson's HTML, or None if it cannot be shown. The reason is logged."""
    if location is None or sha256 is None:
        logger.error("A lesson has no published content")
        return None
    try:
        return await loader.lesson_html(location, sha256)
    except ContentNotFoundError:
        logger.error("Lesson content is missing: %s", location)
    except ContentUnavailableError as error:
        logger.error("Lesson content is unavailable: %s", error)
    return None


def rewrite_links(html: str, location: str) -> str:
    """Point relative links at the revision's files, since pages have different URLs."""
    folder = posixpath.dirname(location)

    def rewrite_link(match: re.Match[str]) -> str:
        return match[1] + _absolute_url(match[2], folder) + match[3]

    return _TAG.sub(lambda tag: _LINK.sub(rewrite_link, tag[0]), html)


def _absolute_url(url: str, folder: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:  # Not a valid address, so there is nothing to rewrite.
        return url
    if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
        return url
    path = posixpath.normpath(posixpath.join(folder, parts.path))
    # Links must not leave the revision.
    revision_folder = "/".join(folder.split("/")[:2]) + "/"
    if not path.startswith(revision_folder):
        return "#"
    path = f"{CONTENT_URL}/{path.removeprefix(REVISIONS_PREFIX)}"
    return urlunsplit(("", "", path, parts.query, parts.fragment))


def get_loader(request: Request) -> ContentLoader:
    return cast(ContentLoader, request.app.state.content)


LoaderDep = Annotated[ContentLoader, Depends(get_loader)]
