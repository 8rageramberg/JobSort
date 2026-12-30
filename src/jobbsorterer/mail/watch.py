"""MailWatch: finds mail in the job mailbox worth reading today (besides the FINN alerts).

What: reads recent INBOX mail read-only over IMAP and sorts it, cheapest signal first:
1. a reply to a mail you sent (its In-Reply-To/References names a message in Sent),
2. a sender on your list (``config/mail_watch.yaml``, e.g. ``nav.no``),
3. a subject word (intervju, tilbud, interview, ...),
4. bulk mail (newsletters, no-reply, auto-generated) is skipped,
5. anything else personal goes to a small Claude check (``MailTriage``) with only sender,
   subject and the first ``snippet_chars`` characters.
Why: so the daily push can say "read your job inbox" when it matters (ADR-0008).
Data: nothing from a mail is stored. The repository keeps only a SHA-256 of each Message-ID,
so a mail is reported once. Snippets live in memory for the one Claude call.
Errors: ``MailWatchError`` (any IMAP problem); the daily run turns it into a warning.
"""

import contextlib
import hashlib
import imaplib
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

from jobbsorterer.domain.models import MailNote
from jobbsorterer.resolve.extract import html_to_text

HEADER_FIELDS = (
    "FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES LIST-UNSUBSCRIBE LIST-ID PRECEDENCE "
    "AUTO-SUBMITTED"
)
MAX_BODY_BYTES = 1_000_000  # larger mails (attachments) are judged on headers only
_MSGID = re.compile(r"<[^<>\s]+>")


class MailWatchError(Exception):
    """The mailbox could not be read (network, login, unexpected answer)."""


class MailWatchConfig(BaseModel):
    """Rules from ``config/mail_watch.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = True
    lookback_days: int = Field(default=2, ge=1, le=14)
    sent_lookback_days: int = Field(default=90, ge=7, le=365)
    important_senders: list[str] = Field(default_factory=list)  # addresses or domains
    subject_words: list[str] = Field(default_factory=list)
    ignore_senders: list[str] = Field(default_factory=list)  # e.g. agent@finn.no
    snippet_chars: int = Field(default=300, ge=50, le=1000)
    max_triage: int = Field(default=30, ge=0, le=100)
    triage_with_claude: bool = True


def load_mail_config(path: Path) -> MailWatchConfig:
    """Load and validate the rules; raises ``ValueError`` on a bad file."""
    return MailWatchConfig.model_validate(yaml.safe_load(path.read_text()) or {})


class Unsure(BaseModel):
    """A personal mail no rule decided; goes to the Claude check (snippet in memory only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    sender: str
    address: str
    subject: str
    snippet: str


class MailResult(BaseModel):
    """What one IMAP pass found, before the Claude check."""

    model_config = ConfigDict(extra="forbid")

    important: list[MailNote] = Field(default_factory=list)
    unsure: list[Unsure] = Field(default_factory=list)
    checked: list[str] = Field(default_factory=list)  # keys of every mail looked at


class SeenStore(Protocol):
    """Remembers which mails were already looked at (hash only)."""

    def mail_seen(self, keys: Iterable[str]) -> set[str]: ...
    def mark_mail_seen(self, keys: Iterable[str]) -> None: ...


class ImapReader(Protocol):
    """The read-only subset of ``imaplib.IMAP4_SSL`` this module uses."""

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]: ...
    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]: ...
    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]: ...
    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]: ...
    def logout(self) -> tuple[str, list[bytes]]: ...
    def list(self) -> tuple[str, list[bytes]]: ...  # last: its name shadows ``list`` below it


def _connect_gmail() -> ImapReader:
    return imaplib.IMAP4_SSL("imap.gmail.com", 993)  # type: ignore[return-value]


def mail_key(message_id: str) -> str:
    """Stable, non-reversible key for a mail."""
    return hashlib.sha256(message_id.strip().encode()).hexdigest()


def _matches(address: str, patterns: Iterable[str]) -> bool:
    address = address.casefold()
    domain = address.rpartition("@")[2]
    for p in patterns:
        p = p.casefold().lstrip("@")
        if address == p or domain == p or domain.endswith("." + p):
            return True
    return False


def _is_bulk(msg: EmailMessage, address: str) -> bool:
    if msg.get("List-Unsubscribe") or msg.get("List-Id"):
        return True
    if (msg.get("Precedence") or "").strip().casefold() in ("bulk", "list", "junk"):
        return True
    if (msg.get("Auto-Submitted") or "no").strip().casefold() != "no":
        return True
    local = address.partition("@")[0]
    return bool(re.search(r"no-?reply|donotreply|do-not-reply|mailer-daemon|notifications?", local))


def _snippet(raw: bytes, limit: int) -> str:
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = str(part.get_content())
    except (LookupError, ValueError):
        return ""
    if part.get_content_subtype() == "html":
        text = html_to_text(text)
    return " ".join(text.split())[:limit]


class MailWatch:
    """Sort recent job-mailbox mail into important / unsure / ignored. See module docstring."""

    def __init__(
        self,
        user: str | None,
        password: str | None,
        config: MailWatchConfig,
        seen: SeenStore,
        own_addresses: Iterable[str] = (),
        connect: Callable[[], ImapReader] = _connect_gmail,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._user, self._password = user, password
        self._cfg = config
        self._seen = seen
        self._own = [a for a in own_addresses if a]
        self._connect = connect
        self._now = now

    def check(self) -> MailResult:
        """Read and sort; raises ``MailWatchError`` if the mailbox cannot be read."""
        if not self._user or not self._password:
            raise MailWatchError("IMAP credentials missing in .env")
        try:
            conn = self._connect()
        except OSError:
            raise MailWatchError("could not reach the mail server") from None
        try:
            conn.login(self._user, self._password)
            sent_ids = self._sent_ids(conn)
            return self._sort_inbox(conn, sent_ids)
        except (imaplib.IMAP4.error, OSError):
            raise MailWatchError("reading the mailbox failed") from None
        finally:
            with contextlib.suppress(imaplib.IMAP4.error, OSError):
                conn.logout()

    # -- steps -----------------------------------------------------------------------------

    def _since(self, days: int) -> str:
        return (self._now() - timedelta(days=days - 1)).strftime("%d-%b-%Y")

    def _sent_ids(self, conn: ImapReader) -> set[str]:
        """Message-IDs of mail you sent (the folder flagged \\Sent; its name is localised)."""
        status, boxes = conn.list()
        name = None
        for line in boxes if status == "OK" else []:
            text = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
            if "\\Sent" in text:
                m = re.search(r'"([^"]+)"\s*$', text) or re.search(r"(\S+)\s*$", text)
                name = m.group(1) if m else None
                break
        if name is None:
            return set()
        status, _ = conn.select(f'"{name}"', readonly=True)
        if status != "OK":
            return set()
        ids: set[str] = set()
        for _, msg in self._headers(conn, self._cfg.sent_lookback_days, "MESSAGE-ID"):
            if mid := (msg.get("Message-ID") or "").strip():
                ids.add(mid)
        return ids

    def _headers(
        self, conn: ImapReader, days: int, fields: str
    ) -> list[tuple[bytes, EmailMessage]]:
        status, data = conn.search(None, "SINCE", self._since(days))
        nums = data[0].split() if status == "OK" and data and data[0] else []
        out: list[tuple[bytes, EmailMessage]] = []
        for num in nums:
            status, parts = conn.fetch(
                num.decode(), f"(RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({fields})])"
            )
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            head, raw = parts[0][0], parts[0][1]
            if not isinstance(raw, bytes):
                continue
            msg = message_from_bytes(raw, policy=policy.default)
            assert isinstance(msg, EmailMessage)
            out.append((head if isinstance(head, bytes) else b"", msg))
            out[-1][1]["X-Jobbradar-Num"] = num.decode()
        return out

    def _sort_inbox(self, conn: ImapReader, sent_ids: set[str]) -> MailResult:
        status, _ = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise MailWatchError("could not open INBOX read-only")
        rows = self._headers(conn, self._cfg.lookback_days, HEADER_FIELDS)
        keyed = [(mail_key(m.get("Message-ID") or ""), head, m) for head, m in rows
                 if (m.get("Message-ID") or "").strip()]  # fmt: skip
        already = self._seen.mail_seen(k for k, _, _ in keyed)
        result = MailResult()
        for key, head, msg in keyed:
            if key in already:
                continue
            result.checked.append(key)
            name, address = parseaddr(str(msg.get("From") or ""))
            address = address.casefold()
            if (
                not address
                or _matches(address, self._own)
                or _matches(address, self._cfg.ignore_senders)
            ):
                continue
            sender = name.strip() or address
            subject = " ".join(str(msg.get("Subject") or "(no subject)").split())[:150]
            why = self._rule(msg, address, subject, sent_ids)
            if why:
                result.important.append(MailNote(key=key, sender=sender, subject=subject, why=why))
            elif not _is_bulk(msg, address) and len(result.unsure) < self._cfg.max_triage:
                snippet = self._body_snippet(conn, msg, head)
                result.unsure.append(
                    Unsure(
                        key=key, sender=sender, address=address, subject=subject, snippet=snippet
                    )
                )
        return result

    def _rule(self, msg: EmailMessage, address: str, subject: str, sent: set[str]) -> str | None:
        refs = set(_MSGID.findall(f"{msg.get('In-Reply-To') or ''} {msg.get('References') or ''}"))
        if refs & sent:
            return "reply to a mail you sent"
        if _matches(address, self._cfg.important_senders):
            return "sender on your list"
        low = subject.casefold()
        for word in self._cfg.subject_words:
            if re.search(rf"\b{re.escape(word.casefold())}", low):
                return f"subject mentions “{word}”"
        return None

    def _body_snippet(self, conn: ImapReader, msg: EmailMessage, head: bytes) -> str:
        size = re.search(rb"RFC822\.SIZE (\d+)", head)
        if size and int(size.group(1)) > MAX_BODY_BYTES:
            return ""
        num = str(msg.get("X-Jobbradar-Num") or "")
        status, parts = conn.fetch(num, "(BODY.PEEK[])")
        if status != "OK" or not parts or not isinstance(parts[0], tuple):
            return ""
        raw = parts[0][1]
        return _snippet(raw, self._cfg.snippet_chars) if isinstance(raw, bytes) else ""


def own_addresses(*values: str | None) -> list[str]:
    """Addresses that count as "you" (job account, digest address): never reported."""
    return [a.casefold() for _, a in getaddresses([v for v in values if v]) if a]
