"""Shared text for the push and the digest: derived data only, never posting text."""

from jobbsorterer.domain.models import DailyReport, ScoredPosting

METADATA_NOTE = "Scored on email metadata only (title, company, location)."


def scored(report: DailyReport) -> list[ScoredPosting]:
    """Items that have a score, best first."""
    items = [i for i in report.items if i.assessment is not None]
    return sorted(items, key=lambda i: i.assessment.score if i.assessment else 0, reverse=True)


def line(item: ScoredPosting, max_title: int = 80) -> str:
    """``score · title · company`` (``-`` when unscored)."""
    score = str(item.assessment.score) if item.assessment else "-"
    title = item.ref.title
    if len(title) > max_title:
        title = title[: max_title - 1].rstrip() + "…"
    return f"{score} · {title} · {item.ref.company}"


def link(item: ScoredPosting) -> str:
    """The FINN link for display. It is never fetched."""
    return str(item.ref.finn_url) if item.ref.finn_url else ""
