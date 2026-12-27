"""Validation for account forms."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, StringConstraints

FIELD_MESSAGES = {
    "email": "Enter a valid email address.",
    "username": (
        "Use 3 to 39 letters and digits. Single hyphens and underscores are allowed between them."
    ),
    "password": "Use 10 to 128 characters.",
}


Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]


class Registration(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    email: EmailStr
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=39,
            pattern=r"^[A-Za-z0-9]+([_-][A-Za-z0-9]+)*$",
        ),
    ]
    password: Password


class NewPassword(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    password: Password


class NewEmail(BaseModel):
    email: EmailStr
