"""Agreement between the user's hand labels and the scorer (golden-set metrics).

Targets (tests/golden/README.md): share within 2 points of the label >= 80 %,
overlap of the top 5 >= 3.
"""

from collections.abc import Mapping

from pydantic import BaseModel


class Agreement(BaseModel):
    """Metrics over the postings that have both a label and an assessment."""

    n: int
    mean_abs_error: float
    within_1: float
    within_2: float  # share with |score - label| <= 2 (target >= 0.80)
    top_k: int
    top_k_overlap: int  # size of overlap of the top-k by label and by score (target >= 3 for k=5)
    binary_agreement: float  # share where (score >= 7) == (label >= 7)


def _top(values: Mapping[str, int], ids: list[str], k: int) -> set[str]:
    """Top-k ids by value; ties broken by id so the result is deterministic."""
    return set(sorted(ids, key=lambda i: (-values[i], i))[:k])


def agreement(labels: Mapping[str, int], scores: Mapping[str, int], top_k: int = 5) -> Agreement:
    """Compare label and score per id. Raises ``ValueError`` if nothing overlaps."""
    ids = sorted(set(labels) & set(scores))
    if not ids:
        raise ValueError("no overlapping ids between labels and scores")
    diffs = [abs(labels[i] - scores[i]) for i in ids]
    binary = [(labels[i] >= 7) == (scores[i] >= 7) for i in ids]
    n = len(ids)
    k = min(top_k, n)
    return Agreement(
        n=n,
        mean_abs_error=round(sum(diffs) / n, 2),
        within_1=round(sum(d <= 1 for d in diffs) / n, 2),
        within_2=round(sum(d <= 2 for d in diffs) / n, 2),
        top_k=k,
        top_k_overlap=len(_top(labels, ids, k) & _top(scores, ids, k)),
        binary_agreement=round(sum(binary) / n, 2),
    )


def largest_disagreements(
    labels: Mapping[str, int], scores: Mapping[str, int], k: int = 5
) -> list[tuple[str, int, int]]:
    """The k biggest |label - score| gaps as (id, label, score), biggest first."""
    ids = sorted(set(labels) & set(scores))
    ranked = sorted(ids, key=lambda i: (-abs(labels[i] - scores[i]), i))
    return [(i, labels[i], scores[i]) for i in ranked[:k]]
