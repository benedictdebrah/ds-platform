import httpx2
import pytest

from app.core.database import Database
from tests.conftest import ClientFactory
from tests.integration.site import Site
from tests.publishing import sample_manifest

pytestmark = pytest.mark.integration

DONE = {"completed": "true"}
COURSE = (
    "/lessons/mean-and-median",
    "/lessons/measures-of-spread",
    "/lessons/project-summarize-a-dataset",
)


@pytest.fixture
def site_settings() -> dict[str, str]:
    return {"support_url": "https://www.donate.example/school"}


async def test_page_leads_to_the_donation_service(site: Site) -> None:
    page = await site.get("/support")

    assert page.status_code == 200
    assert 'href="https://www.donate.example/school"' in page.text
    assert "This opens donate.example," in page.text
    assert "https://github.com/ada/lessons" in page.text
    for url in ("/", "/about"):
        assert 'href="/support"' in (await site.get(url)).text


async def test_learners_are_asked_after_finishing_a_course(site: Site) -> None:
    await site.publish(sample_manifest())
    await site.log_in_as("ada")
    for url in COURSE[:-1]:
        await site.post(f"{url}/completion", DONE)
    assert "You have finished a whole course" not in (await site.get("/dashboard")).text

    await site.post(f"{COURSE[-1]}/completion", DONE)

    assert "You have finished a whole course" in (await site.get("/dashboard")).text


async def test_nothing_is_shown_without_a_link(
    client_for: ClientFactory, migrated_database_url: str, database: Database
) -> None:
    async with client_for(migrated_database_url) as client:
        home: httpx2.Response = await client.get("/")
        assert "/support" not in home.text
        assert (await client.get("/support")).status_code == 404
