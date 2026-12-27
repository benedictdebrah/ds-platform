from pathlib import Path

import pytest

from app.services.storage import ContentNotFoundError, LocalStorage


async def test_files_are_read_by_key(tmp_path: Path) -> None:
    (tmp_path / "lessons").mkdir()
    (tmp_path / "lessons" / "one.html").write_bytes(b"<p>One</p>")

    assert await LocalStorage(tmp_path).read("lessons/one.html") == b"<p>One</p>"


@pytest.mark.parametrize("key", ["missing.html", "lessons", "../secret.txt"])
async def test_missing_and_outside_files_are_not_found(tmp_path: Path, key: str) -> None:
    root = tmp_path / "content"
    (root / "lessons").mkdir(parents=True)
    (tmp_path / "secret.txt").write_text("secret")

    with pytest.raises(ContentNotFoundError):
        await LocalStorage(root).read(key)
