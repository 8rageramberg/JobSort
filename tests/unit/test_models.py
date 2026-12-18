from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from jobbsorterer.domain.models import (
    Assessment,
    CleanPosting,
    Commute,
    Feedback,
    PostingRef,
    ResolvedPosting,
)

NOW = datetime(2026, 12, 18, tzinfo=UTC)


def resolved(**kw: object) -> ResolvedPosting:
    base: dict[str, object] = {
        "ref": ref(),
        "text_url": "https://x.no/a",
        "resolver": "r",
        "match_confidence": 0.9,
        "text_hash": "h",
    }
    return ResolvedPosting.model_validate(base | kw)


def ref(**kw: object) -> PostingRef:
    base: dict[str, object] = {
        "source": "nav",
        "title": "ML Engineer",
        "company": "Acme AS",
        "seen_at": NOW,
    }
    return PostingRef.model_validate(base | kw)


def test_posting_ref_valid() -> None:
    assert ref().company == "Acme AS"


def test_posting_ref_finn_url_must_be_finn() -> None:
    with pytest.raises(ValidationError):
        ref(finn_url="https://example.com/job/1")


def test_posting_ref_accepts_finn_url() -> None:
    assert ref(source="finn_email", finn_url="https://www.finn.no/job/1").finn_url is not None


def test_posting_ref_rejects_unknown_source_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ref(source="linkedin")
    with pytest.raises(ValidationError):
        ref(surprise=1)


@pytest.mark.parametrize(
    "url", ["https://www.finn.no/x", "https://finn.no/x", "https://a.b.finn.no/x"]
)
def test_resolved_posting_rejects_finn_text_url(url: str) -> None:
    with pytest.raises(ValidationError):
        resolved(text_url=url)


def test_resolved_posting_allows_lookalike_domain() -> None:
    assert resolved(text_url="https://notfinn.no/x").match_confidence == 0.9


def test_match_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        resolved(match_confidence=1.5)


def test_assessment_bounds() -> None:
    ok = {"score": 7, "category": "llm", "match": "Good.", "prompt_version": "v001", "model": "m"}
    assert Assessment.model_validate(ok).score == 7
    for bad in ({"score": 0}, {"score": 11}, {"gaps": ["a", "b", "c", "d"]}):
        with pytest.raises(ValidationError):
            Assessment.model_validate(ok | bad)


def test_feedback_vote_and_tags() -> None:
    assert Feedback(posting_id="a", vote=1, tags=["exciting"]).vote == 1  # type: ignore[list-item]
    with pytest.raises(ValidationError):
        Feedback(posting_id="a", vote=0)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Feedback(posting_id="a", vote=1, tags=["nope"])  # type: ignore[list-item]


def test_commute_non_negative() -> None:
    with pytest.raises(ValidationError):
        Commute(from_home_min=-1, from_oslo_min=3)


def test_clean_posting_minimal() -> None:
    assert (
        CleanPosting(requirements="Python", language="en", deadline=date(2027, 1, 15)).about == ""
    )
