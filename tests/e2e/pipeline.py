"""The real curriculum tools, storage server and application, connected as in production."""

import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2
import yaml

from app.core.config import Settings

PLATFORM = Path(__file__).parents[2]
MANIFEST = "curriculum_manifest.yaml"
WORKFLOW = ".github/workflows/publish-curriculum.yml"
# The curriculum's own tests, which do not need to run again here.
SKIPPED_STEPS = {"Check and test the tools"}
NOT_COPIED = shutil.ignore_patterns(".venv", ".git", "_build", ".quarto", ".env", ".*_cache")
LINK_TO_LESSON = re.compile(r"\]\(([^)#:]+\.qmd)\)")
EXPRESSION = re.compile(r"\$\{\{ (?:vars|secrets)\.(\w+) \}\}")


def clean_environment(**values: str) -> dict[str, str]:
    """Return the environment without settings that belong to a developer's own setup."""
    unwanted = {name.upper() for name in Settings.model_fields} | {"VIRTUAL_ENV", "PLATFORM_URL"}
    kept = {name: value for name, value in os.environ.items() if name.upper() not in unwanted}
    return kept | {"PYTHONIOENCODING": "utf-8"} | values


class Curriculum:
    """A copy of the curriculum repository, published with the commands of its workflow."""

    def __init__(self, source: Path, folder: Path, settings: dict[str, str]) -> None:
        shutil.copytree(source, folder, ignore=NOT_COPIED)
        self.folder = folder
        self.settings = settings
        self._jobs = yaml.safe_load((folder / WORKFLOW).read_text(encoding="utf-8"))["jobs"]

    def run_job(self, name: str, **github: str) -> subprocess.CompletedProcess[str]:
        """Run a job's commands in order, stopping at the first failure as GitHub does."""
        output = ""
        for step in self._jobs[name]["steps"]:
            if "run" not in step or step["name"] in SKIPPED_STEPS:
                continue
            values = {
                # GitHub also replaces settings that do not exist with nothing.
                key: EXPRESSION.sub(lambda match: self.settings.get(match[1], ""), value)
                for key, value in step.get("env", {}).items()
            }
            result = subprocess.run(  # noqa: S603
                shlex.split(step["run"]),
                cwd=self.folder,
                env=clean_environment(PLATFORM_DIR=str(PLATFORM), **values, **github),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            output += result.stdout
            if result.returncode:
                break
        return subprocess.CompletedProcess(name, result.returncode, output)

    def publish(self, commit: str, run_number: int) -> subprocess.CompletedProcess[str]:
        return self.run_job(
            "publish",
            GITHUB_ACTIONS="true",
            GITHUB_REPOSITORY="ada/lessons",
            GITHUB_SHA=commit,
            GITHUB_RUN_NUMBER=str(run_number),
        )

    def read_manifest(self) -> dict[str, Any]:
        manifest: dict[str, Any] = yaml.safe_load(
            (self.folder / MANIFEST).read_text(encoding="utf-8")
        )
        return manifest

    def keep_lessons(self, keys: set[str]) -> None:
        """Remove all other lessons, because rendering the whole curriculum takes long."""
        manifest = self.read_manifest()
        for path in manifest["paths"]:
            for course in path["courses"]:
                for section in course["sections"]:
                    section["lessons"] = [
                        lesson for lesson in section["lessons"] if lesson["key"] in keys
                    ]
                course["sections"] = [part for part in course["sections"] if part["lessons"]]
            path["courses"] = [course for course in path["courses"] if course["sections"]]
        self.write_manifest(manifest)

        kept = {
            (self.folder / lesson["source"]).resolve()
            for path in manifest["paths"]
            for course in path["courses"]
            for section in course["sections"]
            for lesson in section["lessons"]
        }
        for file in (self.folder / "paths").rglob("*.qmd"):
            if file.resolve() not in kept:
                file.unlink()
        for file in kept:

            def replace(match: re.Match[str], folder: Path = file.parent) -> str:
                exists = (folder / match[1]).resolve() in kept
                return match[0] if exists else "](https://example.org/)"

            text = file.read_text(encoding="utf-8")
            file.write_text(LINK_TO_LESSON.sub(replace, text), encoding="utf-8")

    def write_manifest(self, manifest: dict[str, Any]) -> None:
        text = yaml.safe_dump(manifest, sort_keys=False)
        (self.folder / MANIFEST).write_text(text, encoding="utf-8")


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
        return port


@contextmanager
def running_platform(port: int, settings: dict[str, str], folder: Path) -> Iterator[None]:
    """Run the application in its own process, away from any local .env file."""
    environment = clean_environment(**settings)
    log = folder / "platform.log"
    command = [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app"]
    command += ["--app-dir", str(PLATFORM), "--port", str(port)]
    with log.open("ab") as output:
        process = subprocess.Popen(  # noqa: S603
            command, cwd=folder, env=environment, stdout=output, stderr=output
        )
    try:
        _wait_until_ready(f"http://127.0.0.1:{port}/health/ready", process, log)
        yield
    finally:
        process.terminate()
        process.wait(timeout=15)


def _wait_until_ready(url: str, process: subprocess.Popen[bytes], log: Path) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if httpx2.get(url).status_code == 200:
                return
        except httpx2.TransportError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"The platform did not start:\n{log.read_text(errors='replace')}")


def apply_migrations(database_url: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PLATFORM,
        env=clean_environment(DATABASE_URL=database_url, SECRET_KEY="unused"),
        check=True,
    )
