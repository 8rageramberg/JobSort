"""Agreement between the user's hand labels and the scorer (golden-set metrics)."""

from collections.abc import Mapping

from pydantic import BaseModel


class Agreement(BaseModel):
    """Metrics over the postings that have both a label and an assessment."""

    n: int
    mean_abs_error: float
    within_1: float
    binary_agreement: float  # share where (score >= 7) == (label >= 7)


def agreement(labels: Mapping[str, int], scores: Mapping[str, int]) -> Agreement:
    """Compare label and score per id. Raises ``ValueError`` if nothing overlaps."""
    ids = sorted(set(labels) & set(scores))
    if not ids:
        raise ValueError("no overlapping ids between labels and scores")
    diffs = [abs(labels[i] - scores[i]) for i in ids]
    binary = [(labels[i] >= 7) == (scores[i] >= 7) for i in ids]
    n = len(ids)
    return Agreement(
        n=n,
        mean_abs_error=round(sum(diffs) / n, 2),
        within_1=round(sum(d <= 1 for d in diffs) / n, 2),
        binary_agreement=round(sum(binary) / n, 2),
    )
