"""Helpers shared by HTML forms."""

from collections.abc import Mapping

from pydantic import ValidationError


def field_errors(error: ValidationError, messages: Mapping[str, str]) -> dict[str, str]:
    """Return one plain message for each invalid field."""
    return {name: messages[name] for name in (str(detail["loc"][0]) for detail in error.errors())}
