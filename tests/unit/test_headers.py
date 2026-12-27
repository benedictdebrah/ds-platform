from pathlib import Path

from tests.conftest import ClientFactory
from tests.unit.test_health import UNREACHABLE_DATABASE


async def test_python_can_only_read_public_files(client_for: ClientFactory, tmp_path: Path) -> None:
    for name in ("python-worker.js", "lesson.js"):
        (tmp_path / name).write_text("")

    async with client_for(
        UNREACHABLE_DATABASE, static_dir=tmp_path, app_url="https://learn.example"
    ) as client:
        worker = await client.get("/static/python-worker.js")
        script = await client.get("/static/lesson.js")

    rules = dict(
        rule.split(" ", 1) for rule in worker.headers["content-security-policy"].split("; ")
    )
    assert rules["default-src"] == "'none'"
    assert rules["connect-src"].split() == [
        "https://learn.example/static/",
        "https://learn.example/content/",
    ]
    assert "script-src 'self';" in script.headers["content-security-policy"]
