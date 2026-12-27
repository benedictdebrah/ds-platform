"""From a lesson's source file to a learner's saved progress, through every real component.

Runs the commands of the curriculum's publishing workflow. Only GitHub itself is left out, and the
storage service is simulated.
"""

import os
import re
from collections.abc import Iterator
from pathlib import Path

import boto3
import httpx2
import pytest
from moto.server import ThreadedMotoServer

from tests.e2e.pipeline import (
    PLATFORM,
    Curriculum,
    apply_migrations,
    free_port,
    running_platform,
)
from tests.integration.conftest import temporary_database

pytestmark = pytest.mark.e2e

BROWSER = {"Accept": "text/html", "Sec-Fetch-Site": "same-origin"}
FIRST, SECOND, BROKEN = "a" * 40, "b" * 40, "c" * 40
WEBHOOK_SECRET = "end-to-end-webhook-secret-0123456789"
STORAGE_SECRET = "end-to-end-storage-secret"
MEAN = "/lessons/mean-and-median"
PROJECT = "/lessons/project-summarize-a-dataset"
PYTHON = "/lessons/python-values-and-variables"
DONE = {"completed": "true"}
LESSONS = {
    "python-values-and-variables",
    "mean-and-median",
    "measures-of-spread",
    "project-summarize-a-dataset",
}


@pytest.fixture
def curriculum_source() -> Path:
    folder = os.environ.get("CURRICULUM_DIR")
    if not folder:
        pytest.skip("CURRICULUM_DIR is not set")
    return Path(folder).resolve()


@pytest.fixture
def storage() -> Iterator[dict[str, str]]:
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    host, port = server.get_host_and_port()
    settings = {
        "STORAGE_ENDPOINT_URL": f"http://{host}:{port}",
        "STORAGE_BUCKET": "lessons",
        "STORAGE_REGION": "us-east-1",
        "STORAGE_ACCESS_KEY_ID": "key",
        "STORAGE_SECRET_ACCESS_KEY": STORAGE_SECRET,
    }
    boto3.client(
        "s3",
        endpoint_url=settings["STORAGE_ENDPOINT_URL"],
        aws_access_key_id="key",
        aws_secret_access_key=STORAGE_SECRET,
        region_name="us-east-1",
    ).create_bucket(Bucket="lessons")
    yield settings
    server.stop()


def form(username: str) -> dict[str, str]:
    return {
        "email": f"{username}@example.org",
        "username": username,
        "password": "a long password",
    }


def page(client: httpx2.Client, url: str) -> str:
    response = client.get(url)
    assert response.status_code == 200, f"{url}: {response.status_code}"
    return response.text


def test_lessons_reach_learners_and_progress_is_kept(
    curriculum_source: Path, storage: dict[str, str], tmp_path: Path
) -> None:
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    publishing = storage | {"PLATFORM_URL": url, "WEBHOOK_SECRET": WEBHOOK_SECRET}
    curriculum = Curriculum(curriculum_source, tmp_path / "curriculum", publishing)
    curriculum.keep_lessons(LESSONS)

    with temporary_database() as database_url:
        apply_migrations(database_url)
        settings = storage | {
            "ENVIRONMENT": "test",
            "APP_URL": url,
            "SECRET_KEY": "end-to-end",
            "DATABASE_URL": database_url,
            "CURRICULUM_REPOSITORY": "ada/lessons",
            "WEBHOOK_SECRET": WEBHOOK_SECRET,
            "STATIC_DIR": str(PLATFORM / "var" / "static"),
        }
        ada = httpx2.Client(base_url=url, headers=BROWSER, follow_redirects=True)
        grace = httpx2.Client(base_url=url, headers=BROWSER, follow_redirects=True)
        with ada, grace:
            with running_platform(port, settings, tmp_path):
                publish_first_revision(curriculum, ada)
                learn(ada, grace)
            # Nothing may depend on the memory of a running process.
            with running_platform(port, settings, tmp_path):
                assert "Lesson completed" in page(ada, MEAN)
                publish_changes(curriculum, ada, grace)
                refuse_mistakes(curriculum, ada)


def publish_first_revision(curriculum: Curriculum, visitor: httpx2.Client) -> None:
    built = curriculum.run_job("build")
    assert built.returncode == 0, built.stdout

    published = curriculum.publish(FIRST, 1)

    assert published.returncode == 0, published.stdout
    assert WEBHOOK_SECRET not in published.stdout
    assert STORAGE_SECRET not in published.stdout
    repeated = curriculum.publish(FIRST, 1)
    assert repeated.returncode == 0, repeated.stdout
    assert "already shows this revision" in repeated.stdout

    assert "<h2" in page(visitor, "/about").split('class="lesson-content', 1)[1]

    # Every remaining lesson is online, with everything it refers to.
    for path in curriculum.read_manifest()["paths"]:
        for course in path["courses"]:
            course_page = page(visitor, f"/paths/{path['slug']}/{course['slug']}")
            for section in course["sections"]:
                for lesson in section["lessons"]:
                    assert f'href="/lessons/{lesson["slug"]}"' in course_page
                    check_lesson(visitor, f"/lessons/{lesson['slug']}", lesson["title"])


def check_lesson(visitor: httpx2.Client, url: str, title: str) -> None:
    text = page(visitor, url)
    assert title in text
    content = text.split('class="lesson-content', 1)[1]
    assert "<body" not in content
    links = re.findall(r'(?:src|href)="(/content/[^"]+)"', content)
    if "<img" in content:
        assert links
    for link in links:
        page(visitor, link)


def learn(ada: httpx2.Client, grace: httpx2.Client) -> None:
    # What each kind of lesson content becomes: an equation, a drawn chart, a plot and a table.
    spread = page(ada, "/lessons/measures-of-spread")
    assert 'class="math display"' in spread
    assert "data-plotly" in spread
    assert "<img" in spread
    assert "<table" in spread
    assert "<details" in spread

    # Visitors can read, but have to log in to save progress.
    assert ada.post(f"{MEAN}/completion", data=DONE).status_code == 401
    for client, username in ((ada, "ada"), (grace, "grace")):
        assert client.post("/register", data=form(username)).url.path == "/dashboard"

    for lesson in (MEAN, PYTHON):
        assert "Lesson completed" in ada.post(f"{lesson}/completion", data=DONE).text
    submission = {"repo_url": "https://github.com/ada/air-quality", "is_public": "true"}
    assert ada.post(f"{PROJECT}/submission", data=submission).status_code == 200

    # Progress is kept across logins, and belongs to one learner.
    ada.post("/logout")
    assert "Lesson completed" not in page(ada, MEAN)
    ada.post("/login", data=form("ada"))
    dashboard = page(ada, "/dashboard")
    assert "50%" in dashboard
    assert "Next: Measures of Spread" in dashboard
    assert "https://github.com/ada/air-quality" in dashboard
    assert "Lesson completed" not in page(grace, MEAN)
    assert "air-quality" not in page(grace, "/dashboard")
    assert "https://github.com/ada/air-quality" in page(grace, f"{PROJECT}/solutions")


def publish_changes(curriculum: Curriculum, ada: httpx2.Client, grace: httpx2.Client) -> None:
    """Rewrite and move a completed lesson, and remove another."""
    manifest = curriculum.read_manifest()
    python, statistics = manifest["paths"][0]["courses"]
    lessons = statistics["sections"][0]["lessons"]
    lessons[0]["title"] = "Two Kinds of Average"
    statistics["sections"].append(
        {"key": "averages-again", "title": "Averages", "lessons": [lessons.pop(0)]}
    )
    manifest["paths"][0]["courses"].remove(python)
    curriculum.write_manifest(manifest)
    (curriculum.folder / python["sections"][0]["lessons"][0]["source"]).unlink()
    source = curriculum.folder / statistics["sections"][1]["lessons"][0]["source"]
    text = source.read_text(encoding="utf-8")
    source.write_text(f"This text is new.\n\n{text}", encoding="utf-8")

    built = curriculum.run_job("build")
    assert built.returncode == 0, built.stdout
    published = curriculum.publish(SECOND, 2)
    assert published.returncode == 0, published.stdout

    lesson = page(ada, MEAN)
    assert "This text is new." in lesson
    assert "Two Kinds of Average" in lesson
    assert "Lesson completed" in lesson
    assert "Lesson completed" not in page(grace, MEAN)
    assert ada.get(PYTHON).status_code == 404
    dashboard = page(ada, "/dashboard")
    assert "33%" in dashboard
    assert "https://github.com/ada/air-quality" in dashboard


def refuse_mistakes(curriculum: Curriculum, ada: httpx2.Client) -> None:
    """Learners keep the last good revision, whatever goes wrong while publishing."""
    late = curriculum.publish(FIRST, 1)
    assert late.returncode == 1
    assert "::error::The platform already has a newer publication" in late.stdout

    curriculum.settings["WEBHOOK_SECRET"] = "wrong"
    forged = curriculum.publish(BROKEN, 3)
    assert forged.returncode == 1
    assert "::error::The platform answered 401" in forged.stdout

    lesson = curriculum.folder / "paths/foundations/statistics/section-01/lesson-01.qmd"
    lesson.write_text("Text\n\n```{python}\nundefined_name\n```\n", encoding="utf-8")
    broken = curriculum.run_job("build")
    assert broken.returncode == 1
    assert "NameError" in broken.stdout
    unbuilt = curriculum.publish("d" * 40, 4)
    assert unbuilt.returncode == 1
    assert "Nothing has been built" in unbuilt.stdout

    assert "This text is new." in page(ada, MEAN)
