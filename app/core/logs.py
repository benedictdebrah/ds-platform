"""Keeps the tokens of emailed links out of the access log."""

import logging
import re

_TOKEN = re.compile(r"(token(?:=|%3D))[^&\s\"]+", re.IGNORECASE)


def _hide_tokens(record: logging.LogRecord) -> bool:
    if isinstance(record.args, tuple):
        record.args = tuple(
            _TOKEN.sub(r"\1hidden", value) if isinstance(value, str) else value
            for value in record.args
        )
    return True


def hide_link_tokens() -> None:
    # Adding the same function twice has no effect.
    logging.getLogger("uvicorn.access").addFilter(_hide_tokens)
