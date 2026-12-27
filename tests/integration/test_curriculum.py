from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.core.database import Database
from app.services.storage import LocalStorage
from app.services.sync_service import synchronize
from tests.conftest import ClientFactory
from tests.publishing import publish, sample_manifest

pytestmark = pytest.mark.integration

BROWSER = {"Accept": "text/html"}
MEAN = "/lessons/mean-and-median"
SECTION_FOLDER = "paths/foundations/statistics/section-01"


class Site:
    def __init__(self, client: httpx2.AsyncClient, database: Database, root: Path) -> None:
        self.client = client
        self.database = database
        self.root = root

    async def publish(self, manifest: dict[str, Any], sequence: int = 1, **options: Any) -> Path:
        """Publish a revision and return its folder."""
        notice = publish(self.root, manifest, sequence, **options)
        async for session in self.database.session():
            await synchronize(session, LocalStorage(self.root), notice)
        return self.root / "revisions" / notice.revision

    async def get(self, url: str, **headers: str) -> httpx2.Response:
        return await self.client.get(url, headers=BROWSER | headers)


@pytest.fixture
async def site(
    client_for: ClientFactory, migrated_database_url: str, database: Database, tmp_path: Path
) -> AsyncIterator[Site]:
    async with client_for(migrated_database_url, content_dir=tmp_path) as client:
        yield Site(client, database, tmp_path)


async def test_empty_site_has_a_home_page(site: Site) -> None:
    response = await site.get("/")

    assert response.status_code == 200
    assert "No learning paths have been published yet." in response.text


async def test_visitors_can_browse_from_home_to_a_lesson(site: Site) -> None:
    await site.publish(sample_manifest())

    home = await site.get("/")
    path = await site.get("/paths/foundations")
    course = await site.get("/paths/foundations/descriptive-statistics")
    lesson = await site.get(MEAN)

    assert 'href="/paths/foundations"' in home.text
    assert 'href="/paths/foundations/descriptive-statistics"' in path.text
    assert "2 lessons, 1 project" in path.text
    assert f'href="{MEAN}"' in course.text
    assert "2 h" in course.text
    assert "<p>mean-and-median</p>" in lesson.text


async def test_lesson_page_has_its_context(site: Site) -> None:
    await site.publish(sample_manifest())

    text = (await site.get("/lessons/measures-of-spread")).text

    assert "<title>Measures of Spread · " in text
    assert "Lesson 2 of 3" in text
    assert "About 45 min" in text
    assert "Interpret the variance" in text
    assert "Before you start:" in text
    assert 'href="/lessons/mean-and-median" rel="prev"' in text
    assert 'href="/lessons/project-summarize-a-dataset" rel="next"' in text
    assert 'aria-current="page">Measures of Spread' in text


async def test_logged_in_learners_see_their_account_on_lessons(site: Site) -> None:
    await site.publish(sample_manifest())
    form = {"email": "ada@example.org", "username": "ada", "password": "a long password"}
    registered = await site.client.post(
        "/register", data=form, headers={"Sec-Fetch-Site": "same-origin"}
    )
    assert registered.status_code == 303

    response = await site.get(MEAN)

    assert 'href="/account"' in response.text
    assert "<p>mean-and-median</p>" in response.text
    assert "no-store" in response.headers["cache-control"]


async def test_first_and_last_lessons_have_one_neighbour(site: Site) -> None:
    await site.publish(sample_manifest())

    first = (await site.get(MEAN)).text
    last = (await site.get("/lessons/project-summarize-a-dataset")).text

    assert 'rel="prev"' not in first
    assert 'rel="next"' in first
    assert 'rel="prev"' in last
    assert 'rel="next"' not in last
    assert "Back to Descriptive Statistics" in last


async def test_manifest_text_is_escaped(site: Site) -> None:
    manifest = sample_manifest()
    manifest["paths"][0]["title"] = "<script>alert(1)</script>"
    await site.publish(manifest)

    assert "<script>alert(1)" not in (await site.get(MEAN)).text


async def test_new_revision_is_shown_at_once(site: Site) -> None:
    await site.publish(sample_manifest())
    await site.get(MEAN)

    await site.publish(sample_manifest(), 2, content={"mean-and-median": "<p>Second edition</p>"})

    assert "Second edition" in (await site.get(MEAN)).text


async def test_archived_lessons_are_hidden(site: Site) -> None:
    await site.publish(sample_manifest())
    shorter = sample_manifest()
    shorter["paths"][0]["courses"][0]["sections"][0]["lessons"].pop(0)
    shorter["paths"][0]["courses"][0]["sections"][0]["lessons"][0]["prerequisites"] = []
    shorter["paths"][0]["courses"][0]["sections"][0]["lessons"][1]["prerequisites"] = []
    await site.publish(shorter, 2)

    assert (await site.get(MEAN)).status_code == 404
    for url in ("/paths/foundations/descriptive-statistics", "/lessons/measures-of-spread"):
        assert MEAN not in (await site.get(url)).text
    assert "Lesson 1 of 2" in (await site.get("/lessons/measures-of-spread")).text


@pytest.mark.parametrize("damage", ["missing", "altered"])
async def test_unavailable_content_is_explained(site: Site, damage: str) -> None:
    revision = await site.publish(sample_manifest())
    file = revision / SECTION_FOLDER / "lesson-01.html"
    if damage == "missing":
        file.unlink()
    else:
        file.write_text("<p>Altered</p>")

    response = await site.get(MEAN)

    assert response.status_code == 503
    assert "This lesson cannot be shown right now" in response.text
    assert "Mean and Median" in response.text
    assert "Altered" not in response.text
    assert (await site.get("/lessons/measures-of-spread")).status_code == 200


async def test_lesson_images_are_served_from_their_revision(site: Site) -> None:
    html = '<img src="lesson-01_files/plot.png">'
    revision = await site.publish(sample_manifest(), content={"mean-and-median": html})
    image = revision / SECTION_FOLDER / "lesson-01_files" / "plot.png"
    image.parent.mkdir()
    image.write_bytes(b"png")

    url = f"/content/{revision.name}/{SECTION_FOLDER}/lesson-01_files/plot.png"
    assert f'src="{url}"' in (await site.get(MEAN)).text
    response = await site.get(url)

    assert response.content == b"png"
    assert response.headers["content-type"] == "image/png"
    assert "immutable" in response.headers["cache-control"]
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_links_between_lessons_lead_to_their_pages(site: Site) -> None:
    revision = await site.publish(sample_manifest())
    base = f"/content/{revision.name}/{SECTION_FOLDER}"

    for name in ("lesson-02.html", "lesson-02.qmd"):
        response = await site.get(f"{base}/{name}")
        assert response.status_code == 307
        assert response.headers["location"] == "/lessons/measures-of-spread"
    assert (await site.get(f"{base}/lesson-99.html")).status_code == 404


async def test_other_published_files_are_not_served(site: Site) -> None:
    revision = await site.publish(sample_manifest())
    (revision / "script.js").write_text("alert(1)")
    (revision / ".hidden.png").write_bytes(b"png")
    base = f"/content/{revision.name}"

    for url in (
        f"{base}/curriculum_manifest.yaml",
        f"{base}/publication.json",
        f"{base}/script.js",
        f"{base}/.hidden.png",
        f"{base}/missing.png",
        f"{base}/%2e%2e/{revision.name}/missing.png",
        f"{base}/a%5c..%5cb.png",
    ):
        assert (await site.get(url)).status_code == 404, url
    assert (await site.client.get("/content/not-a-revision/a.png")).status_code == 422


async def test_unknown_pages_are_explained(site: Site) -> None:
    for url in ("/lessons/none", "/paths/none", "/paths/none/none", "/none"):
        response = await site.get(url)
        assert response.status_code == 404, url
        assert "Page not found" in response.text

    api = await site.client.get("/none", headers={"Accept": "application/json"})
    assert api.json() == {"detail": "Not Found"}


async def test_only_platform_scripts_can_run(site: Site) -> None:
    await site.publish(sample_manifest())

    policy = (await site.get(MEAN)).headers["content-security-policy"]

    assert "script-src 'self';" in policy
    assert "frame-ancestors 'none'" in policy
