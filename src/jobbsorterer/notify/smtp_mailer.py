"""SmtpMailer: the only module that sends email, and only to one configured address.

Why: the digest goes to the user's main address (``JOBBSORTERER_DIGEST_TO``). Sending is kept
out of ``FinnEmailSource`` so that module stays provably read-only. The recipient is checked
on every send: anything other than the single allowed address is refused.
Errors: ``PolicyViolation`` for any other recipient or a malformed address,
``OSError`` if the SMTP server rejects the message or cannot be reached.
"""

import contextlib
import re
import smtplib
from collections.abc import Callable
from email.message import EmailMessage
from typing import Protocol

from jobbsorterer.domain.interfaces import PolicyViolation

_ADDRESS = re.compile(r"^[^\s,;<>\"()]+@[^\s,;<>\"()]+\.[^\s,;<>\"()]+$")


class SmtpConnection(Protocol):
    """The subset of ``smtplib.SMTP_SSL`` used here."""

    def login(self, user: str, password: str) -> tuple[int, bytes]: ...
    def send_message(self, msg: EmailMessage) -> object: ...
    def quit(self) -> tuple[int, bytes]: ...


def _connect_gmail() -> SmtpConnection:
    return smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)


class SmtpMailer:
    """Sends mail from the job account to exactly one allowed recipient."""

    def __init__(
        self,
        user: str,
        password: str,
        allowed_to: str,
        connect: Callable[[], SmtpConnection] = _connect_gmail,
    ) -> None:
        if not _ADDRESS.match(allowed_to):
            raise ValueError("allowed recipient is not a valid email address")
        self._user = user
        self._password = password
        self._allowed = allowed_to.strip().casefold()
        self.recipient = allowed_to.strip()
        self._connect = connect

    def send(self, to: str, subject: str, text: str, html: str | None = None) -> None:
        """Send one message. ``to`` must equal the configured recipient."""
        if not _ADDRESS.match(to) or to.strip().casefold() != self._allowed:
            raise PolicyViolation("mail may only be sent to the configured digest address")
        msg = EmailMessage()
        msg["From"] = f"Jobbradar <{self._user}>"
        msg["To"] = self.recipient
        msg["Subject"] = subject.replace("\r", " ").replace("\n", " ")
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        try:
            conn = self._connect()
            try:
                conn.login(self._user, self._password)
                conn.send_message(msg)
            finally:
                with contextlib.suppress(smtplib.SMTPException, OSError):
                    conn.quit()
        except smtplib.SMTPException:
            raise OSError("SMTP send failed") from None
