"""Interfaces (``typing.Protocol``) between pipeline components.

Why: every component is replaceable and testable with a fake. The orchestrator
(``pipeline.py``) is the only place that wires implementations together.
Each method documents which errors it may raise.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Protocol

from jobbsorterer.domain.models import (
    Assessment,
    CleanPosting,
    Commute,
    DailyReport,
    Feedback,
    FilterDecision,
    HealthAlert,
    HttpResponse,
    MailFindings,
    PostingRef,
    ResolutionResult,
    ResolvedPosting,
    ScoringItem,
    ScoringResult,
    SourceBatch,
)


class PolicyViolation(Exception):
    """Raised when a request breaks a data rule (denylist, robots.txt)."""


class ScoringError(RuntimeError):
    """Raised when scoring fails (invalid output after the retry, CLI failure)."""


class ScoringLimitError(ScoringError):
    """Raised when the Claude subscription limit is hit; the digest goes out unscored."""


class ScoringAuthError(ScoringError):
    """Raised when ``claude -p`` is not logged in; the user must run ``claude`` and ``/login``."""


class Source(Protocol):
    """Delivers new posting references (NAV feed, FINN email alert)."""

    def fetch_new(self) -> SourceBatch:
        """Return new active postings and ids to remove. Raises ``OSError`` on failure."""
        ...


class Resolver(Protocol):
    """Finds where the full text of a posting lives. Chained, first hit wins."""

    def resolve(self, ref: PostingRef) -> ResolvedPosting | None:
        """Return a match, or None if this resolver has none. Raises ``OSError``."""
        ...


class TextResolver(Protocol):
    """Finds the full ad for a posting and returns its cleaned text (step 9).

    Unlike ``Resolver`` (which only locates the text) this also extracts it, so a resolver can
    parse its own format (NAV JSON, ATS API, HTML). Chained; the first ``found`` wins.
    """

    def resolve(self, ref: PostingRef) -> ResolutionResult:
        """``found`` with text, ``ambiguous`` (several candidates), or ``none``.

        Raises ``OSError`` on network failure and ``PolicyViolation`` if a rule forbids a request.
        """
        ...


class UncachedHttpClient(Protocol):
    """``PolicyHttpClient`` without the response cache, for data that must never be written."""

    def get_uncached(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """Like ``HttpClient.get`` but nothing is cached. Same errors."""
        ...


class HttpClient(Protocol):
    """The only way out to the network (``PolicyHttpClient``)."""

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """Fetch ``url``, optionally with headers such as Authorization.

        Raises ``PolicyViolation`` if refused, ``OSError`` on failure.
        """
        ...


class Extractor(Protocol):
    """Turns HTML into the clean requirements text."""

    def extract(self, html: str) -> CleanPosting:
        """Raises ``ValueError`` if no usable text is found."""
        ...


class PreFilter(Protocol):
    """Drops obviously irrelevant postings without spending tokens."""

    def decide(self, ref: PostingRef, posting: CleanPosting) -> FilterDecision:
        """Return keep/drop with a reason. Never raises on valid input."""
        ...


class Scorer(Protocol):
    """Scores all of today's postings against the profile in one call."""

    def score(self, items: Sequence[ScoringItem]) -> ScoringResult:
        """Score as many items as the limit guard allows; the rest come back as skipped.

        Raises ``ScoringLimitError`` if the subscription limit is hit and ``ScoringError``
        if the output is still invalid after one retry.
        """
        ...


class HttpPoster(Protocol):
    """Write-side of ``PolicyHttpClient``; only allowlisted hosts (ntfy.sh) accept it."""

    def post(self, url: str, body: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """POST ``body``. Raises ``PolicyViolation`` if the host is not allowlisted,
        ``OSError`` on failure. Error messages never contain the URL.
        """
        ...


class Notifier(Protocol):
    """Tells the user about the day: digest email and phone push are implementations."""

    def notify(self, report: DailyReport) -> None:
        """Send the daily report. Raises ``OSError`` if delivery fails."""
        ...

    def alert(self, alert: HealthAlert) -> None:
        """Send a health alert, also when there are no postings. Raises ``OSError``."""
        ...


class Enricher(Protocol):
    """Adds travel time."""

    def commute(self, ref: PostingRef) -> Commute | None:
        """Return None if the location is unknown. Raises ``OSError``."""
        ...


class Repository(Protocol):
    """Stores derived data only; idempotent."""

    def has_seen(self, ref: PostingRef, deadline: date | None) -> bool:
        """True if this posting was already stored; check before scoring to save tokens."""
        ...

    def save(self, ref: PostingRef, deadline: date | None, assessment: Assessment | None) -> None:
        """Store derived data; the repository computes the dedupe hash itself.

        Raises ``OSError`` on storage failure.
        """
        ...


class Publisher(Protocol):
    """Publishes the daily digest and the iPhone gate JSON."""

    def publish(self, items: Sequence[tuple[PostingRef, Assessment | None]]) -> None:
        """Derived data only, never posting text. Raises ``OSError``."""
        ...


class FeedbackStore(Protocol):
    """Stores votes."""

    def add(self, feedback: Feedback) -> None:
        """Raises ``OSError`` on storage failure."""
        ...

    def list_since(self, days: int) -> Sequence[Feedback]:
        """Votes from the last ``days`` days."""
        ...


class MailChecker(Protocol):
    """Finds mail in the job inbox the user should read today (ADR-0008).

    Errors: ``find`` may raise ``OSError``-like errors when the mailbox cannot be read; the
    daily run turns them into a warning. Nothing from a mail may be stored.
    """

    def find(self) -> MailFindings:
        """Look at recent unseen mail; returns notes plus the keys that were looked at."""
        ...

    def mark_seen(self, findings: MailFindings) -> None:
        """Remember the looked-at mails so they are not reported again."""
        ...
