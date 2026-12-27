import asyncio
from typing import Any
from urllib.parse import quote

import pytest
from sqlalchemy import select, update

from app.models import LessonCompletion, ProjectSubmission, User
from tests.integration.site import HTMX, Site
from tests.publishing import sample_manifest

pytestmark = pytest.mark.integration

MEAN = "/lessons/mean-and-median"
SPREAD = "/lessons/measures-of-spread"
PROJECT = "/lessons/project-summarize-a-dataset"
COURSE = "/paths/foundations/descriptive-statistics"
REPOSITORY = "https://github.com/ada/project"
DONE = {"completed": "true"}
UNDONE = {"completed": "false"}


@pytest.fixture(autouse=True)
async def curriculum(site: Site) -> None:
    await site.publish(sample_manifest())


async def rows(site: Site, model: type[Any]) -> list[Any]:
    async for session in site.database.session():
        return list(await session.scalars(select(model)))
    raise AssertionError("no session")


async def test_completing_a_lesson_updates_the_page_in_place(site: Site) -> None:
    await site.log_in_as("ada")
    assert "Mark complete" in (await site.get(MEAN)).text

    response = await site.post(f"{MEAN}/completion", DONE, HTMX)

    assert response.status_code == 200
    assert "<html" not in response.text
    assert "Lesson completed" in response.text
    assert response.text.count('hx-swap-oob="true"') == 2
    assert "1 of 3" in response.text
    # The change is still there on the next visit.
    assert "Lesson completed" in (await site.get(MEAN)).text


async def test_completion_can_be_undone(site: Site) -> None:
    await site.log_in_as("ada")
    await site.post(f"{MEAN}/completion", DONE, HTMX)

    response = await site.post(f"{MEAN}/completion", UNDONE, HTMX)

    assert "Mark complete" in response.text
    assert "0 of 3" in response.text
    assert await rows(site, LessonCompletion) == []


async def test_repeated_requests_change_nothing(site: Site) -> None:
    await site.log_in_as("ada")

    responses = await asyncio.gather(
        *(site.post(f"{MEAN}/completion", DONE, HTMX) for _ in range(4))
    )

    assert {response.status_code for response in responses} == {200}
    assert len(await rows(site, LessonCompletion)) == 1
    for _ in range(2):
        assert (await site.post(f"{MEAN}/completion", UNDONE, HTMX)).status_code == 200
    assert await rows(site, LessonCompletion) == []


async def test_completion_works_without_scripts(site: Site) -> None:
    await site.log_in_as("ada")

    response = await site.post(f"{MEAN}/completion", DONE)

    assert response.status_code == 303
    assert response.headers["location"] == MEAN


async def test_progress_belongs_to_one_learner(site: Site) -> None:
    await site.log_in_as("ada")
    await site.post(f"{MEAN}/completion", DONE)

    await site.log_in_as("grace")
    assert "Mark complete" in (await site.get(MEAN)).text
    # Neither undoing nor naming another learner reaches their progress.
    ada = next(user for user in await rows(site, User) if user.username == "ada")
    await site.post(f"{MEAN}/completion", UNDONE | {"user_id": str(ada.id)})

    assert [row.user_id for row in await rows(site, LessonCompletion)] == [ada.id]
    await site.log_in_as("ada")
    assert "Lesson completed" in (await site.get(MEAN)).text


async def test_visitors_are_asked_to_log_in(site: Site) -> None:
    page = (await site.get(PROJECT)).text
    assert f'href="/login?next={PROJECT}"' in page
    assert "Mark complete" not in page
    assert "Submit solution" not in page

    for url, form in (
        (f"{MEAN}/completion", DONE),
        (f"{PROJECT}/submission", {"repo_url": REPOSITORY}),
    ):
        assert (await site.post(url, form)).status_code == 401
    dashboard = await site.get("/dashboard")
    assert dashboard.headers["location"] == "/login?next=%2Fdashboard"

    # After an expired login, HTMX leads back to the page the learner was on.
    current = {"HX-Current-URL": f"http://localhost:8000{MEAN}"}
    expired = await site.post(f"{MEAN}/completion", DONE, HTMX | current)
    assert expired.headers["hx-redirect"] == f"/login?next={quote(MEAN, safe='')}"
    assert await rows(site, LessonCompletion) == []


async def test_other_sites_cannot_change_progress(site: Site) -> None:
    await site.log_in_as("ada")

    response = await site.post(f"{MEAN}/completion", DONE, {"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403
    assert await rows(site, LessonCompletion) == []


async def test_progress_is_shown_for_courses_and_paths(site: Site) -> None:
    await site.log_in_as("ada")
    await site.post(f"{MEAN}/completion", DONE)

    course = (await site.get(COURSE)).text
    path = (await site.get("/paths/foundations")).text

    assert "1 of 3" in course
    assert course.count("Completed</span>") == 1
    assert "1 of 4" in path  # the whole path
    assert "1 of 3" in path
    assert "0 of 1" in path


async def test_visitors_see_no_progress(site: Site) -> None:
    for url in (MEAN, COURSE, "/paths/foundations"):
        assert "<progress" not in (await site.get(url)).text


async def test_dashboard_leads_to_the_next_lesson(site: Site) -> None:
    await site.log_in_as("ada")
    new = (await site.get("/dashboard")).text
    assert "Choose a path to start" in new
    assert f'href="{MEAN}"' in new

    await site.post(f"{MEAN}/completion", DONE)
    started = (await site.get("/dashboard")).text

    assert "25%" in started
    assert "Next: Measures of Spread" in started

    for url in (SPREAD, PROJECT, "/lessons/python-values-and-variables"):
        await site.post(f"{url}/completion", DONE)
    finished = (await site.get("/dashboard")).text
    assert "100%" in finished
    assert "You have finished every lesson in this path." in finished


async def test_progress_survives_curriculum_changes(site: Site) -> None:
    await site.log_in_as("ada")
    await site.post(f"{MEAN}/completion", DONE)
    await site.post(f"{PROJECT}/submission", {"repo_url": REPOSITORY})

    changed = sample_manifest()
    lessons = changed["paths"][0]["courses"][0]["sections"][0]["lessons"]
    lessons.reverse()
    lessons[-1] |= {"title": "Averages", "slug": "averages"}
    retired = lessons.pop(0)
    await site.publish(changed, 2)

    assert "Lesson completed" in (await site.get("/lessons/averages")).text
    dashboard = (await site.get("/dashboard")).text
    assert "33%" in dashboard
    assert f"{retired['title']} <span" in dashboard
    assert "(retired)" in dashboard
    assert f'href="{PROJECT}"' not in dashboard
    assert (await site.post(f"{PROJECT}/completion", DONE)).status_code == 404

    # Bringing the project back also brings back the learner's work on it.
    await site.publish(sample_manifest(), 3)
    assert "Edit solution" in (await site.get(PROJECT)).text


async def test_projects_can_be_submitted_and_updated(site: Site) -> None:
    await site.log_in_as("ada")
    assert "Submit solution" in (await site.get(PROJECT)).text

    first = await site.post(f"{PROJECT}/submission", {"repo_url": REPOSITORY}, HTMX)
    assert first.status_code == 200
    assert "<html" not in first.text
    assert " data-open>" not in first.text
    assert "Only you can see this." in first.text
    [created] = await rows(site, ProjectSubmission)

    demo = "https://colab.research.google.com/drive/1"
    form = {"repo_url": f"{REPOSITORY}-2", "notebook_or_demo_url": demo, "is_public": "true"}
    second = await site.post(f"{PROJECT}/submission", form, HTMX)
    assert "Shared with everyone." in second.text

    [updated] = await rows(site, ProjectSubmission)
    assert updated.id == created.id
    assert updated.repo_url == f"{REPOSITORY}-2"
    assert updated.notebook_or_demo_url == demo
    assert updated.is_public is True
    assert updated.created_at == created.created_at
    assert updated.updated_at > created.updated_at


async def test_mistakes_reopen_the_form_and_keep_the_input(site: Site) -> None:
    await site.log_in_as("ada")
    await site.post(f"{PROJECT}/submission", {"repo_url": REPOSITORY})
    wrong = {"repo_url": 'javascript:alert("1")', "is_public": "true"}

    response = await site.post(f"{PROJECT}/submission", wrong, HTMX)

    assert response.status_code == 422
    assert " data-open>" in response.text
    assert "Enter a GitHub repository address" in response.text
    assert 'value="javascript:alert(&#34;1&#34;)"' in response.text
    assert 'href="javascript' not in response.text
    assert (await site.post(f"{PROJECT}/submission", wrong)).status_code == 422
    [submission] = await rows(site, ProjectSubmission)
    assert submission.repo_url == REPOSITORY
    assert submission.is_public is False


async def test_only_projects_accept_submissions(site: Site) -> None:
    await site.log_in_as("ada")

    for slug in (MEAN, "/lessons/none"):
        response = await site.post(f"{slug}/submission", {"repo_url": REPOSITORY})
        assert response.status_code == 404
        assert (await site.get(f"{slug}/solutions")).status_code == 404
    assert "Your solution" not in (await site.get(MEAN)).text
    assert await rows(site, ProjectSubmission) == []


async def test_learners_have_separate_submissions(site: Site) -> None:
    for name in ("ada", "grace"):
        await site.log_in_as(name)
        repository = f"https://github.com/{name}/project"
        await site.post(f"{PROJECT}/submission", {"repo_url": repository})

    page = (await site.get(PROJECT)).text

    assert "github.com/grace/project" in page
    assert "github.com/ada/project" not in page
    names = {user.id: user.username for user in await rows(site, User)}
    saved = {names[row.user_id]: row.repo_url for row in await rows(site, ProjectSubmission)}
    assert saved == {name: f"https://github.com/{name}/project" for name in ("ada", "grace")}


async def test_only_shared_solutions_are_public(site: Site) -> None:
    for name, shared in (("ada", "true"), ("grace", "false"), ("alan", "true")):
        await site.log_in_as(name)
        form = {"repo_url": f"https://github.com/{name}/project", "is_public": shared}
        await site.post(f"{PROJECT}/submission", form)
    async for session in site.database.session():
        await session.execute(update(User).where(User.username == "alan").values(is_active=False))
        await session.commit()
    site.client.cookies.clear()

    page = (await site.get(f"{PROJECT}/solutions")).text

    assert "github.com/ada/project" in page
    assert 'rel="noopener nofollow ugc"' in page
    assert "ada@example.org" not in page
    assert "grace" not in page
    assert "alan" not in page


async def test_shared_solutions_are_split_into_pages(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.progress.SOLUTIONS_PER_PAGE", 1)
    for name in ("ada", "grace"):
        await site.log_in_as(name)
        form = {"repo_url": f"https://github.com/{name}/project", "is_public": "true"}
        await site.post(f"{PROJECT}/submission", form)

    first = (await site.get(f"{PROJECT}/solutions")).text
    second = (await site.get(f"{PROJECT}/solutions?page=2")).text

    assert "github.com/grace/project" in first
    assert "github.com/ada/project" not in first
    assert 'rel="next"' in first
    assert "github.com/ada/project" in second
    assert 'rel="next"' not in second
