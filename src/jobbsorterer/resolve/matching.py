"""Matching a FINN posting (company + job title) to candidate ads from another source.

What: normalisation plus a strict two-step rule. The company must match (hard gate), then the
title similarity decides: accept, ambiguous, or none.
Why: a wrong match scores the wrong job, so precision beats recall; doubtful cases become
"manual". Thresholds are provisional and get tuned on the user's hand-checked sample.
Errors: none; pure functions.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz

COMPANY_GATE = 0.90  # below this the candidate is a different company
ACCEPT = 0.85  # title similarity needed to accept
AMBIGUOUS_FROM = 0.70  # between this and ACCEPT = ambiguous (counts as manual)
TIE_MARGIN = 0.05  # two candidates closer than this are ambiguous
HEADLINE_PENALTY = 0.07  # NAV's title is often the ad headline; a headline match must be near-exact

_FOLD = str.maketrans({"æ": "ae", "ø": "o", "å": "a", "é": "e", "ö": "o", "ä": "a", "ü": "u"})
_COMPANY_SUFFIX = {"as", "asa", "sa", "nuf", "ab", "oy", "ltd", "inc", "gmbh", "norge", "norway"}
_TITLE_NOISE = {"m", "k", "mk", "f", "mfk", "deltid", "fast", "fulltid"}  # "(m/k)", "deltid"


def _tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold().translate(_FOLD)
    return re.sub(r"[^a-z0-9+#]+", " ", folded).split()


def company_key(name: str) -> str:
    """Normalised company name: folded, punctuation and legal suffixes removed."""
    return " ".join(t for t in _tokens(name) if t not in _COMPANY_SUFFIX)


def title_key(title: str) -> str:
    """Normalised job title: folded, punctuation and noise like ``(m/k)`` removed."""
    return " ".join(t for t in _tokens(title) if t not in _TITLE_NOISE)


def company_similarity(a: str, b: str) -> float:
    """0..1, strict (``Aker`` does not match ``Aker BP``)."""
    ka, kb = company_key(a), company_key(b)
    return fuzz.ratio(ka, kb) / 100 if ka and kb else 0.0


def title_similarity(a: str, b: str) -> float:
    """0..1, word order ignored; ``Senior X`` and ``X`` never reach the accept threshold."""
    ka, kb = title_key(a), title_key(b)
    if not ka or not kb:
        return 0.0
    sim = fuzz.token_sort_ratio(ka, kb) / 100
    ta, tb = set(ka.split()), set(kb.split())
    if ta != tb and (ta < tb or tb < ta):
        # One title is the other plus extra words ("Prosjektleder" / "Prosjektleder IT"): a more
        # specific job. Never accept automatically; at most ambiguous.
        sim = min(sim, ACCEPT - 0.01)
    return sim


@dataclass(frozen=True)
class Candidate:
    """An ad in another source: its id and the fields used for matching."""

    id: str
    title: str
    company: str
    municipal: str | None = None


@dataclass(frozen=True)
class MatchDecision:
    """Result of ``decide``."""

    status: Literal["found", "ambiguous", "none"]
    candidate: Candidate | None = None
    confidence: float = 0.0


def decide(
    title: str,
    company: str,
    location: str | None,
    candidates: Sequence[Candidate],
    headline: str | None = None,
) -> MatchDecision:
    """Pick the matching candidate, or say it is ambiguous or absent.

    ``headline`` (the advertiser's ad headline from the FINN email) is secondary evidence: it
    counts with a penalty, so it only wins when it is a near-exact copy.
    """
    scored: list[tuple[float, bool, Candidate]] = []
    here = " ".join(_tokens(location)) if location else ""
    for c in candidates:
        if company_similarity(company, c.company) < COMPANY_GATE:
            continue
        same_place = bool(here) and " ".join(_tokens(c.municipal or "")) == here
        sim = title_similarity(title, c.title)
        if headline:
            sim = max(sim, title_similarity(headline, c.title) - HEADLINE_PENALTY)
        scored.append((sim, same_place, c))
    if not scored:
        return MatchDecision("none")
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    best_sim, best_place, best = scored[0]
    if best_sim < AMBIGUOUS_FROM:
        return MatchDecision("none")
    if best_sim < ACCEPT:
        return MatchDecision("ambiguous", best, best_sim)
    for sim, place, other in scored[1:]:
        if other.id != best.id and best_sim - sim < TIE_MARGIN and place == best_place:
            return MatchDecision("ambiguous", best, best_sim)
        if best_sim - sim >= TIE_MARGIN:
            break
    return MatchDecision("found", best, best_sim)
