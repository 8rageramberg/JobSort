"""Shared helpers for the push and the digest: derived data only, never posting text."""

import re

from jobbsorterer.domain.models import DailyReport, ScoredPosting

APP_NAME = "Jobbradar"
METADATA_NOTE = (
    "Scores are based on email metadata only (job title, company, location) until the full "
    "posting text is available (step 9)."
)
STRONG_MIN = 7
MAYBE_MIN = 5
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def score_of(item: ScoredPosting) -> int:
    """The score, or 0 when the posting was not scored."""
    return item.assessment.score if item.assessment else 0


def scored(report: DailyReport) -> list[ScoredPosting]:
    """Items that have a score, best first (stable for equal scores)."""
    return sorted((i for i in report.items if i.assessment), key=score_of, reverse=True)


def sentences(text: str, n: int) -> str:
    """The first ``n`` sentences of ``text``."""
    return " ".join(_SENTENCE_END.split(text.strip())[:n])


def why(text: str, max_words: int = 8) -> str:
    """One short line saying why: the first sentence of the match text, at most ``max_words``."""
    words = sentences(text, 1).split()
    short = " ".join(words[:max_words]).rstrip(".,;:")
    return short + ("…" if len(words) > max_words else "")


def where(item: ScoredPosting) -> str:
    """``title · company · location`` (location left out when unknown)."""
    parts = [item.ref.title, item.ref.company]
    if item.ref.location:
        parts.append(item.ref.location)
    return " · ".join(parts)


def link(item: ScoredPosting) -> str:
    """The FINN link for display. It is never fetched."""
    return str(item.ref.finn_url) if item.ref.finn_url else ""
