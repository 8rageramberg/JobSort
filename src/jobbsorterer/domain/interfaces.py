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
    Feedback,
    FilterDecision,
    HttpResponse,
    PostingRef,
    ResolvedPosting,
    SourceBatch,
)


class PolicyViolation(Exception):
    """Raised when a request breaks a data rule (denylist, robots.txt)."""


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

    def score(self, postings: Mapping[str, CleanPosting]) -> Mapping[str, Assessment]:
        """Keys are posting ids. Raises ``RuntimeError`` on limit hit or invalid output."""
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
