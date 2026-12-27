import pytest

from app.core.security import verify_webhook

# Published example from GitHub's webhook documentation.
SECRET = "It's a Secret to Everybody"
BODY = b"Hello, World!"
SIGNATURE = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_known_signature_is_accepted() -> None:
    assert verify_webhook(SECRET, BODY, SIGNATURE)


@pytest.mark.parametrize(
    ("secret", "body", "signature"),
    [
        ("other secret", BODY, SIGNATURE),
        (SECRET, b"Hello, World?", SIGNATURE),
        (SECRET, BODY, SIGNATURE.removeprefix("sha256=")),
        (SECRET, BODY, "sha256="),
        (SECRET, BODY, "sha256=é"),
        (SECRET, BODY, ""),
        (SECRET, BODY, None),
    ],
)
def test_other_signatures_are_rejected(secret: str, body: bytes, signature: str | None) -> None:
    assert not verify_webhook(secret, body, signature)
