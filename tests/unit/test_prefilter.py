from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from jobbsorterer.domain.interfaces import PreFilter
from jobbsorterer.domain.models import CleanPosting, PostingRef
from jobbsorterer.filter.report import render_report
from jobbsorterer.filter.rules import RuleFilter, load_filter_config

ROOT = Path(__file__).resolve().parent.parent.parent
TODAY = date(2026, 12, 18)
NOW = datetime(2026, 12, 18, tzinfo=UTC)


@pytest.fixture(scope="module")
def rf() -> RuleFilter:
    return RuleFilter(load_filter_config(ROOT / "config" / "filters.yaml"), TODAY)


def run(
    rf: RuleFilter,
    title: str = "ML Engineer",
    location: str | None = "Oslo",
    req: str = "Python and machine learning.",
    about: str = "",
    company: str = "Acme AS",
    deadline: date | None = None,
) -> tuple[bool, str]:
    ref = PostingRef(source="nav", title=title, company=company, location=location, seen_at=NOW)
    posting = CleanPosting(requirements=req, about=about, language="en", deadline=deadline)
    d = rf.decide(ref, posting)
    return d.keep, d.rule


CASES = [
    # id, kwargs, (keep, rule)
    ("plain pass", {}, (True, "pass")),
    ("senior title", {"title": "Senior ML Engineer"}, (False, "seniority_title")),
    ("senior uppercase", {"title": "SENIOR Data Scientist"}, (False, "seniority_title")),
    ("lead title", {"title": "Tech Lead AI"}, (False, "seniority_title")),
    ("principal title", {"title": "Principal Engineer"}, (False, "seniority_title")),
    ("head of title", {"title": "Head of Data"}, (False, "seniority_title")),
    ("manager title", {"title": "Engineering Manager"}, (False, "seniority_title")),
    ("director title", {"title": "Director of AI"}, (False, "seniority_title")),
    ("norwegian sjef", {"title": "Utviklingssjef"}, (True, "pass")),  # not a whole word
    ("norwegian sjef whole word", {"title": "IT sjef"}, (False, "seniority_title")),
    ("norwegian leder", {"title": "Leder for data"}, (False, "seniority_title")),
    ("seniorrådgiver", {"title": "Seniorrådgiver KI"}, (False, "seniority_title")),
    ("whole word only: leader", {"title": "Thought Leader Program"}, (True, "pass")),
    ("whole word only: seniority", {"title": "Seniority Analyst"}, (True, "pass")),
    ("junior in title overrides senior", {"title": "Junior Lead Analyst"}, (True, "override")),
    (
        "trainee in text overrides senior title",
        {"title": "Senior Consultant", "about": "Our trainee programme"},
        (True, "override"),
    ),
    (
        "nyutdannet overrides years",
        {"req": "Nyutdannet. 5 års erfaring.", "title": "Dev"},
        (True, "override"),
    ),
    (
        "3 years english",
        {"req": "At least 3 years of experience with Python."},
        (False, "years_experience"),
    ),
    ("3+ years", {"req": "3+ years experience in ML."}, (False, "years_experience")),
    ("5 år norsk", {"req": "Minst 5 års erfaring med Python."}, (False, "years_experience")),
    (
        "range 3-5 uses lower bound",
        {"req": "3-5 years of experience."},
        (False, "years_experience"),
    ),
    ("range 2-4 lower bound under limit", {"req": "2-4 years of experience."}, (True, "pass")),
    ("2 years passes the hard filter", {"req": "2 years of experience."}, (True, "pass")),
    ("number word", {"req": "Minimum five years experience."}, (False, "years_experience")),
    ("preferred english", {"req": "5 years of experience is an advantage."}, (True, "pass")),
    ("preferred norwegian", {"req": "3 års erfaring er en fordel."}, (True, "pass")),
    ("nice to have", {"req": "5+ years experience, nice to have."}, (True, "pass")),
    (
        "degree instead of experience",
        {"req": "5 years of experience or a master's degree."},
        (True, "pass"),
    ),
    ("years without experience word", {"req": "Company founded 12 years ago."}, (True, "pass")),
    (
        "hard sentence wins over preferred sentence",
        {"req": "5 years experience required. Cloud skills are a plus."},
        (False, "years_experience"),
    ),
    ("outside area", {"location": "Bergen"}, (False, "location")),
    ("oslo area bærum", {"location": "Bærum"}, (True, "pass")),
    # FINN gives place names, not municipalities (real drops found 2026-12-30)
    ("place in bærum", {"location": "Fornebu"}, (True, "pass")),
    ("place in bærum 2", {"location": "Lysaker"}, (True, "pass")),
    ("place in lillestrøm", {"location": "Skedsmokorset"}, (True, "pass")),
    ("place in frogn", {"location": "Drøbak"}, (True, "pass")),
    ("place in asker (old røyken)", {"location": "Røyken"}, (True, "pass")),
    ("outside akershus stays out", {"location": "Drammen"}, (False, "location")),
    ("multi location one in area", {"location": "Bergen, Oslo"}, (True, "pass")),
    ("remote passes anywhere", {"location": "Trondheim (remote)"}, (True, "pass")),
    ("unknown location passes", {"location": None}, (True, "pass")),
    ("location is whole word", {"location": "Oslofjord Hotel, Tromsø"}, (False, "location")),
    ("deadline passed", {"deadline": date(2026, 12, 1)}, (False, "deadline_passed")),
    ("deadline today ok", {"deadline": TODAY}, (True, "pass")),
    (
        "location checked before seniority",
        {"title": "Senior Dev", "location": "Bergen"},
        (False, "location"),
    ),
]


@pytest.mark.parametrize(("kwargs", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_rule_table(rf: RuleFilter, kwargs: dict[str, object], expected: tuple[bool, str]) -> None:
    assert run(rf, **kwargs) == expected  # type: ignore[arg-type]


def test_has_at_least_20_edge_cases() -> None:
    assert len(CASES) >= 20


def test_conforms_to_prefilter_protocol(rf: RuleFilter) -> None:
    pf: PreFilter = rf
    ref = PostingRef(source="nav", title="Dev", company="A", seen_at=NOW)
    assert pf.decide(ref, CleanPosting(requirements="", language="no")).keep


def test_company_exclusion() -> None:
    cfg = load_filter_config(ROOT / "config" / "filters.yaml")
    cfg = cfg.model_copy(update={"exclude_companies": ["Right Bemanning"]})
    rf = RuleFilter(cfg, TODAY)
    assert run(rf, company="Right Bemanning AS") == (False, "company_excluded")
    assert run(rf, company="Bright Bemanning") == (True, "pass")


def test_invalid_config_fails_loudly(tmp_path: Path) -> None:
    bad = tmp_path / "f.yaml"
    bad.write_text("seniority_title_words: [x]\nunknown_key: 1\n")
    with pytest.raises(ValueError):
        load_filter_config(bad)
    with pytest.raises(ValueError):
        load_filter_config(tmp_path / "missing.yaml")


def test_override_reason_is_explained(rf: RuleFilter) -> None:
    ref = PostingRef(source="nav", title="Senior Trainee", company="A", seen_at=NOW)
    d = rf.decide(ref, CleanPosting(requirements="", language="en"))
    assert d.keep and "overrides senior title" in d.reason


def test_report_lists_counts_and_reasons(rf: RuleFilter) -> None:
    refs = [
        PostingRef(source="nav", title=t, company="A", location=loc, seen_at=NOW)
        for t, loc in [("Senior Dev", "Oslo"), ("Dev", "Bergen"), ("Dev", "Oslo")]
    ]
    empty = CleanPosting(requirements="", language="en")
    report = render_report([(r, rf.decide(r, empty)) for r in refs])
    assert "Postings: 3 | kept: 1 (33%) | dropped: 2" in report
    assert "| seniority_title | 1 |" in report and "| location | 1 |" in report
    assert "title contains 'Senior'" in report and "'Bergen' is outside the Oslo area" in report
