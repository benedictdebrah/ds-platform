import asyncio

import pytest

from app.services.content_loader import (
    ContentCache,
    ContentLoader,
    ContentUnavailableError,
    rewrite_links,
)
from app.services.storage import ContentNotFoundError
from tests.publishing import sha256

REVISION = "a" * 40
LOCATION = f"revisions/{REVISION}/paths/stats/lesson-01.html"


class FakeStorage:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.reads: list[str] = []
        self.online = True

    async def read(self, key: str) -> bytes:
        self.reads.append(key)
        await asyncio.sleep(0)
        if not self.online:
            raise ConnectionError("offline")
        if key not in self.files:
            raise ContentNotFoundError(key)
        return self.files[key]


async def test_lesson_is_downloaded_once() -> None:
    html = "<p>x̄</p>".encode()
    storage = FakeStorage({LOCATION: html})
    loader = ContentLoader(storage)

    simultaneous = await asyncio.gather(
        *(loader.lesson_html(LOCATION, sha256(html)) for _ in range(5))
    )
    storage.online = False
    later = await loader.lesson_html(LOCATION, sha256(html))

    assert {*simultaneous, later} == {"<p>x̄</p>"}
    assert storage.reads == [LOCATION]


async def test_altered_lesson_is_refused_even_when_the_original_is_cached() -> None:
    storage = FakeStorage({LOCATION: b"<p>Altered</p>"})
    loader = ContentLoader(storage)
    await loader.lesson_html(LOCATION, sha256(b"<p>Altered</p>"))

    with pytest.raises(ContentUnavailableError, match="checksum"):
        await loader.lesson_html(LOCATION, sha256(b"<p>Original</p>"))


async def test_failures_are_not_cached() -> None:
    html = b"<p>One</p>"
    storage = FakeStorage({LOCATION: html})
    loader = ContentLoader(storage)

    storage.online = False
    with pytest.raises(ContentUnavailableError):
        await loader.lesson_html(LOCATION, sha256(html))
    storage.online = True

    assert await loader.lesson_html(LOCATION, sha256(html)) == "<p>One</p>"


async def test_one_visitor_leaving_does_not_affect_others() -> None:
    html = b"<p>One</p>"
    loader = ContentLoader(FakeStorage({LOCATION: html}))
    leaving = asyncio.create_task(loader.lesson_html(LOCATION, sha256(html)))
    staying = asyncio.create_task(loader.lesson_html(LOCATION, sha256(html)))
    await asyncio.sleep(0)

    leaving.cancel()

    assert await staying == "<p>One</p>"


async def test_missing_files_are_reported() -> None:
    loader = ContentLoader(FakeStorage({}))

    with pytest.raises(ContentNotFoundError):
        await loader.lesson_html(LOCATION, "0" * 64)
    with pytest.raises(ContentNotFoundError):
        await loader.asset(REVISION, "missing.png")


def test_cache_drops_the_least_recently_used_files() -> None:
    cache = ContentCache(max_bytes=40)
    for key in "abcd":
        cache.put(key, b"x" * 10)
    cache.get("a")

    cache.put("e", b"x" * 10)
    cache.put("too large", b"x" * 11)

    assert [key for key in "abcde" if cache.get(key)] == ["a", "c", "d", "e"]
    assert cache.get("too large") is None


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("plot.png", f"/content/{REVISION}/paths/stats/plot.png"),
        ("./plot.png", f"/content/{REVISION}/paths/stats/plot.png"),
        ("../../assets/a.svg", f"/content/{REVISION}/assets/a.svg"),
        ("lesson-02.html#mean", f"/content/{REVISION}/paths/stats/lesson-02.html#mean"),
        ("../../../other/file.png", "#"),
        ("../../../../../secret", "#"),
        ("#section", "#section"),
        ("/lessons/mean", "/lessons/mean"),
        ("https://example.org/a.png", "https://example.org/a.png"),
        ("//example.org/a.png", "//example.org/a.png"),
        ("http://[broken", "http://[broken"),
        ("mailto:ada@example.org", "mailto:ada@example.org"),
        ("data:image/png;base64,AA==", "data:image/png;base64,AA=="),
        ("", ""),
    ],
)
def test_relative_links_point_at_the_revision(link: str, expected: str) -> None:
    html = f'<p><img alt="A" src="{link}"> and <a class="x" href="{link}">text</a></p>'

    assert rewrite_links(html, LOCATION) == html.replace(f'"{link}"', f'"{expected}"')


def test_code_examples_are_not_changed() -> None:
    html = '<pre><code>&lt;img src="plot.png"&gt; a href="x"</code></pre>'

    assert rewrite_links(html, LOCATION) == html
