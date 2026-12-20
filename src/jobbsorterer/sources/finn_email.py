"""FINN alert emails as a source: parser plus read-only IMAP reader.

Why: FINN is used only through its email alert (ADR-0001). The ``finn_url`` of each posting is
stored for display and is never fetched; this module has no HTTP client at all.
Errors: ``FinnEmailError`` when credentials are missing, the login fails, or an alert has
entries but fewer than 80 % of them parse (a likely format change).
Safety: the mailbox is opened ``readonly=True`` and messages are fetched with ``BODY.PEEK``.
Only read commands (login, select, search, fetch, logout) exist in this module.
"""

import contextlib
import email
import imaplib
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from jobbsorterer.domain.models import PostingRef, SearchReport, SourceBatch

SENDER = "agent@finn.no"
MIN_PARSE_RATE = 0.8
_SEPARATOR = re.compile(r"^-{20,}\s*$", re.MULTILINE)
_URL = re.compile(r"Flere detaljer:\s*(https://www\.finn\.no/(\d+))\S*")
_SEARCH = re.compile(r"i søket:\s*(.+)")
_HITS = re.compile(r"(\d+) nye treff")


class _TitleParser(HTMLParser):
    """Reads the HTML part: per ad ``<a href=..finn.no%2F<id>..><h3>headline</h3></a>
    <p>Company, Job title</p><p>Location</p>``. Collects ``id -> (headline, "Company, Title")``.
    """

    _ID = re.compile(r"finn\.no(?:%2F|/)(\d{6,})")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ads: dict[str, tuple[str, str]] = {}
        self._id: str | None = None
        self._tag: str | None = None
        self._headline = ""
        self._buf = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            m = self._ID.search(dict(attrs).get("href") or "")
            if m and self._id != m.group(1):
                self._id, self._headline = m.group(1), ""
        if tag in ("h3", "p"):
            self._tag, self._buf = tag, ""

    def handle_data(self, data: str) -> None:
        if self._tag:
            self._buf += data

    def handle_endtag(self, tag: str) -> None:
        if tag != self._tag:
            return
        text = " ".join(self._buf.split())
        if tag == "h3":
            self._headline = text
        elif self._id and self._headline and self._id not in self.ads and text:
            self.ads[self._id] = (self._headline, text)  # first <p> after the headline
        self._tag = None


def _job_titles(msg: EmailMessage) -> dict[str, str]:
    """Map FINN ad id to job title from the HTML part; empty if there is none or it differs.

    The first ``<p>`` is ``Company, Job title``; the company is known from the text part, so
    it is stripped there (``strip_company``).
    """
    part = msg.get_body(preferencelist=("html",))
    if part is None:
        return {}
    parser = _TitleParser()
    parser.feed(str(part.get_content()))
    return {i: p for i, (_h, p) in parser.ads.items()}


def _strip_company(line: str, company: str) -> str | None:
    prefix = company + ", "
    if line.startswith(prefix) and line[len(prefix) :].strip():
        return line[len(prefix) :].strip()
    return None


class FinnEmailError(Exception):
    """Credentials missing, login failed, or an alert could not be parsed well enough."""


class FinnConnectionError(FinnEmailError):
    """The connection to Gmail failed or dropped (network down, Mac in a short wake). Retryable."""


class FinnLoginError(FinnEmailError):
    """The IMAP login or mailbox open failed (wrong or revoked app password, IMAP disabled)."""


class ParsedAlert(BaseModel):
    """Result of parsing one alert: postings plus how many entries were seen."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    search_name: str | None
    total_hits: int | None
    expected: int
    refs: list[PostingRef]
    mime_part: str = "text/plain"
    sent_at: str | None = None
    html_titles: int = 0  # entries whose job title was found in the HTML part

    @property
    def report(self) -> SearchReport:
        """Listed-versus-total numbers for this alert (truncation detection)."""
        sent: datetime | None = None
        if self.sent_at:
            with contextlib.suppress(TypeError, ValueError):
                sent = parsedate_to_datetime(self.sent_at)
        return SearchReport(
            search_name=self.search_name,
            listed=self.expected,
            total=self.total_hits,
            sent_at=sent if sent and sent.tzinfo else None,
        )

    @property
    def title_rate(self) -> float:
        """Share of entries whose job title came from the HTML part (1.0 for an empty alert)."""
        return self.html_titles / self.expected if self.expected else 1.0

    @property
    def parse_rate(self) -> float:
        """Share of entries in the email that became postings (1.0 for an empty alert)."""
        return len(self.refs) / self.expected if self.expected else 1.0


def _body_text(msg: EmailMessage) -> str:
    """The text/plain part, for the fixture and live mail alike (HTML is never parsed)."""
    part = msg.get_body(preferencelist=("plain",))
    if part is None or part.get_content_type() != "text/plain":
        raise FinnEmailError("alert has no text/plain part")
    return str(part.get_content()).replace("\r\n", "\n")


def parse_alert(raw: bytes, seen_at: datetime | None = None) -> ParsedAlert:
    """Parse one FINN alert email (raw RFC 5322 bytes) into postings.

    Errors: ``FinnEmailError`` if the email has no text part.
    """
    msg = email.message_from_bytes(raw, policy=policy.default)
    if not isinstance(msg, EmailMessage):
        raise FinnEmailError("unreadable message")
    text = _body_text(msg)
    now = seen_at or datetime.now(UTC)
    search = _SEARCH.search(text)
    hits = _HITS.search(text)
    search_name = search.group(1).strip() if search else None
    refs: list[PostingRef] = []
    expected = 0
    html_lines = _job_titles(msg)
    html_titles = 0
    for block in _SEPARATOR.split(text):
        url = _URL.search(block)
        if url is None:
            continue
        expected += 1
        lines = [ln.strip(" ,") for ln in block[: url.start()].splitlines()]
        lines = [ln for ln in lines if ln]
        if len(lines) < 2 or ", " not in lines[-1]:
            continue
        company, location = lines[-1].rsplit(", ", 1)
        title = lines[-2]
        if not title or not company.strip():
            continue
        job_title = _strip_company(html_lines.get(url.group(2), ""), company.strip())
        html_titles += 1 if job_title else 0
        refs.append(
            PostingRef(
                source="finn_email",
                title=job_title or title,
                headline=title,
                company=company.strip(),
                location=location.strip() or None,
                seen_at=now,
                finn_url=url.group(1),  # type: ignore[arg-type]
                source_id=url.group(2),
                search_name=search_name,
            )
        )
    return ParsedAlert(
        search_name=search_name,
        total_hits=int(hits.group(1)) if hits else None,
        expected=expected,
        refs=refs,
        mime_part="text/plain",
        sent_at=str(msg["Date"]) if msg["Date"] else None,
        html_titles=html_titles,
    )


class ImapConnection(Protocol):
    """The read-only subset of ``imaplib.IMAP4_SSL`` this module uses."""

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]: ...
    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]: ...
    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]: ...
    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]: ...
    def logout(self) -> tuple[str, list[bytes]]: ...


def _connect_gmail() -> ImapConnection:
    return imaplib.IMAP4_SSL("imap.gmail.com", 993)  # type: ignore[return-value]


class FinnEmailSource:
    """Reads FINN alert emails read-only over IMAP and returns their postings.

    Stateless: it returns every posting in alerts from the last ``since_days`` days; the
    pipeline skips ones already stored. Errors: ``FinnEmailError``.
    """

    def __init__(
        self,
        user: str | None,
        password: str | None,
        since_days: int = 1,
        connect: Callable[[], ImapConnection] = _connect_gmail,
    ) -> None:
        self._user = user
        self._password = password
        self._since_days = since_days
        self._connect = connect

    def count_alerts(self) -> int:
        """Number of FINN alert messages in the window (used by the live check)."""
        conn, ids = self._search(self._since_days)
        try:
            return len(ids)
        finally:
            self._close(conn)

    def all_alerts(self) -> list[ParsedAlert]:
        """Parse every FINN alert in the mailbox, read-only, without any filtering or saving.

        Used by the gate-check script; unlike ``fetch_new`` it never raises on a bad parse rate.
        """
        return self._read(None, strict=False)

    def fetch_new(self) -> SourceBatch:
        """Parse all alerts in the window; dedupe by FINN ad id (first search wins).

        ``search_reports`` has one entry per alert so the digest can warn about truncation.
        """
        alerts = self._read(self._since_days, strict=True)
        seen: dict[str, PostingRef] = {}
        for alert in alerts:
            for ref in alert.refs:
                if ref.source_id:
                    seen.setdefault(ref.source_id, ref)
        return SourceBatch(new=list(seen.values()), search_reports=[a.report for a in alerts])

    def _read(self, since_days: int | None, strict: bool) -> list[ParsedAlert]:
        conn, ids = self._search(since_days)
        try:
            alerts: list[ParsedAlert] = []
            for mid in ids:
                status, data = conn.fetch(mid.decode(), "(BODY.PEEK[])")
                raw = data[0][1] if status == "OK" and data and isinstance(data[0], tuple) else None
                if not isinstance(raw, bytes):
                    raise FinnEmailError("could not fetch a message")
                parsed = parse_alert(raw)
                if strict and (parsed.expected == 0 or parsed.parse_rate < MIN_PARSE_RATE):
                    raise FinnEmailError(
                        f"alert unreadable: {len(parsed.refs)} of {parsed.expected} entries "
                        f"parsed (minimum {MIN_PARSE_RATE:.0%})"
                    )
                alerts.append(parsed)
            return alerts
        except (imaplib.IMAP4.error, OSError):
            raise FinnConnectionError("connection to the mailbox dropped") from None
        finally:
            self._close(conn)

    def _search(self, since_days: int | None) -> tuple[ImapConnection, list[bytes]]:
        if not self._user or not self._password:
            raise FinnEmailError("IMAP credentials missing in .env")
        try:
            conn = self._connect()
        except OSError:
            raise FinnConnectionError("could not reach the mail server") from None
        try:
            conn.login(self._user, self._password)
            status, _ = conn.select("INBOX", readonly=True)
            if status != "OK":
                raise FinnLoginError("could not open INBOX read-only")
            criteria = ["FROM", f'"{SENDER}"']
            if since_days is not None:
                since = (datetime.now(UTC) - timedelta(days=since_days - 1)).strftime("%d-%b-%Y")
                criteria += ["SINCE", since]
            status, data = conn.search(None, *criteria)
        except imaplib.IMAP4.abort:
            self._close(conn)
            raise FinnConnectionError("connection dropped during login") from None
        except imaplib.IMAP4.error:
            self._close(conn)
            raise FinnLoginError("IMAP login or search failed") from None
        except OSError:
            self._close(conn)
            raise FinnConnectionError("connection failed during login") from None
        return conn, data[0].split() if status == "OK" and data and data[0] else []

    @staticmethod
    def _close(conn: ImapConnection) -> None:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            conn.logout()
