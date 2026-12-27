"""Sends plain text emails through an SMTP provider."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from app.core.config import Settings, SmtpSecurity
from app.core.templating import SITE_NAME

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15


class Mailer:
    def __init__(
        self,
        host: str,
        port: int,
        security: SmtpSecurity,
        sender: str,
        credentials: tuple[str, str] | None,
    ) -> None:
        self._host = host
        self._port = port
        self._security = security
        self._sender = sender
        self._credentials = credentials
        # Without a name, smtplib looks up this computer's, which can take many seconds.
        self._domain = sender.rpartition("@")[2]

    async def send(self, recipient: str, subject: str, text: str) -> None:
        """Send an email. Failures are logged, because nobody is waiting for the result."""
        message = EmailMessage()
        message["From"] = formataddr((SITE_NAME, self._sender))
        message["To"] = recipient
        message["Subject"] = subject
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=self._domain)
        message.set_content(text)
        try:
            await asyncio.to_thread(self._deliver, message)
        except (OSError, smtplib.SMTPException) as error:
            # The error's text can contain the recipient's address.
            logger.error("An email could not be sent: %s", type(error).__name__)

    def _deliver(self, message: EmailMessage) -> None:
        with self._connect() as server:
            if self._security is SmtpSecurity.STARTTLS:
                server.starttls(context=ssl.create_default_context())
            if self._credentials is not None:
                server.login(*self._credentials)
            server.send_message(message)

    def _connect(self) -> smtplib.SMTP:
        if self._security is SmtpSecurity.TLS:
            return smtplib.SMTP_SSL(
                self._host,
                self._port,
                self._domain,
                timeout=TIMEOUT_SECONDS,
                context=ssl.create_default_context(),
            )
        return smtplib.SMTP(self._host, self._port, self._domain, timeout=TIMEOUT_SECONDS)


def create_mailer(settings: Settings) -> Mailer | None:
    if settings.smtp_host is None or settings.email_from is None:
        return None
    credentials = None
    if settings.smtp_username is not None and settings.smtp_password is not None:
        credentials = (settings.smtp_username, settings.smtp_password.get_secret_value())
    return Mailer(
        settings.smtp_host,
        settings.smtp_port,
        settings.smtp_security,
        settings.email_from,
        credentials,
    )
