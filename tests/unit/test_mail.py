import asyncio
import logging
from email import message_from_string, policy

import pytest

from app.core.config import SmtpSecurity
from app.core.logs import hide_link_tokens
from app.services.mail import Mailer


async def test_emails_reach_the_server() -> None:
    received: list[str] = []
    greetings: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"220 test\r\n")
        while line := (await reader.readline()).decode():
            command = line[:4].upper()
            if command == "EHLO":
                greetings.append(line.strip())
            if command == "QUIT":
                writer.write(b"221 bye\r\n")
                break
            if command == "DATA":
                writer.write(b"354 go\r\n")
                received.append((await reader.readuntil(b"\r\n.\r\n")).decode())
            writer.write(b"250 ok\r\n")
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    mailer = Mailer("127.0.0.1", port, SmtpSecurity.NONE, "school@example.org", None)
    async with server:
        await mailer.send("ada@example.org", "Hello", "Open https://learn.example.org/?a=b\n")

    assert greetings == ["ehlo example.org"]
    [raw] = received
    message = message_from_string(raw, policy=policy.default)
    assert message["To"] == "ada@example.org"
    assert "<school@example.org>" in message["From"]
    assert message["Message-ID"].endswith("@example.org>")
    assert "https://learn.example.org/?a=b" in message.get_content()


async def test_failures_are_logged_without_the_address(caplog: pytest.LogCaptureFixture) -> None:
    # Port 1 refuses connections.
    mailer = Mailer("127.0.0.1", 1, SmtpSecurity.STARTTLS, "school@example.org", None)

    await mailer.send("ada@example.org", "Hello", "Text")

    assert "An email could not be sent" in caplog.text
    assert "ada@example.org" not in caplog.text


def test_link_tokens_stay_out_of_the_access_log(caplog: pytest.LogCaptureFixture) -> None:
    hide_link_tokens()
    logger = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, "uvicorn.access"):
        for path in (
            "/verify-email?token=abc-1&x=2",
            "/login?next=%2Fverify-email%3Ftoken%3Dabc-1",
        ):
            logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1", "GET", path, "1.1", 200)

    assert "abc-1" not in caplog.text
    assert "token=hidden&x=2" in caplog.text
