import pytest

from jobbsorterer.resolve.matching import (
    Candidate,
    company_key,
    company_similarity,
    decide,
    title_key,
    title_similarity,
)


def cand(i: str, title: str, company: str, muni: str | None = "Oslo") -> Candidate:
    return Candidate(i, title, company, muni)


def test_company_normalisation() -> None:
    assert company_key("Øst Teknologi AS") == company_key("OST teknologi")
    assert company_key("DNB Bank ASA") == "dnb bank"
    assert company_key("Sporveien AS") == company_key("sporveien")


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Sporveien AS", "Sporveien", True),
        ("Norconsult AS", "NORCONSULT", True),
        ("Aker", "Aker BP", False),
        ("DNB", "DNB Bank ASA", False),
        ("Posten Bring AS", "Posten Norge AS", False),
        ("Kongsberg Digital AS", "Kongsberg Gruppen ASA", False),
        ("Oda", "Oda Group AS", False),
        ("Equinor ASA", "Equinor", True),
        ("Åpen Bank", "Apen bank AS", True),
    ],
)
def test_company_gate_is_strict(a: str, b: str, same: bool) -> None:
    assert (company_similarity(a, b) >= 0.90) is same


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Data Engineer", "Data Engineer (m/k)", True),
        ("Data Engineer", "Engineer, Data", True),
        ("Utvikler (deltid)", "Utvikler", True),
        ("Senior Data Engineer", "Data Engineer", False),
        ("Data Engineer", "Data Scientist", False),
        ("Systemutvikler", "Systemutvikler Java", False),
        ("Prosjektleder", "Prosjektleder IT", False),
        ("Analytics Engineer", "Analytics Engineer", True),
    ],
)
def test_title_similarity_threshold(a: str, b: str, same: bool) -> None:
    assert (title_similarity(a, b) >= 0.85) is same


def test_title_key_drops_noise() -> None:
    assert title_key("Utvikler (m/k) - deltid") == "utvikler"


def test_found_when_company_and_title_match() -> None:
    d = decide("Data Engineer", "Acme AS", "Oslo", [cand("1", "Data Engineer", "Acme")])
    assert d.status == "found" and d.candidate and d.candidate.id == "1" and d.confidence == 1.0


def test_other_company_never_matches() -> None:
    d = decide("Data Engineer", "Acme AS", "Oslo", [cand("1", "Data Engineer", "Acme Norge Group")])
    assert d.status == "none"


def test_no_candidates_or_weak_title_is_none() -> None:
    assert decide("Data Engineer", "Acme", None, []).status == "none"
    assert decide("Data Engineer", "Acme", None, [cand("1", "Sykepleier", "Acme")]).status == "none"


def test_middle_band_is_ambiguous() -> None:
    d = decide("Data Engineer", "Acme", None, [cand("1", "Data Engineer Cloud", "Acme")])
    assert d.status == "ambiguous"


def test_two_close_candidates_are_ambiguous_unless_place_decides() -> None:
    two = [cand("1", "Data Engineer", "Acme", "Bergen"), cand("2", "Data Engineer", "Acme", "Oslo")]
    assert decide("Data Engineer", "Acme", "Oslo", two).candidate == two[1]  # place breaks the tie
    assert decide("Data Engineer", "Acme", "Oslo", two).status == "found"
    same_place = [cand("1", "Data Engineer", "Acme"), cand("2", "Data Engineer", "Acme")]
    assert decide("Data Engineer", "Acme", "Oslo", same_place).status == "ambiguous"
    assert decide("Data Engineer", "Acme", None, two).status == "ambiguous"


def test_clear_winner_among_several() -> None:
    cs = [cand("1", "Data Engineer", "Acme"), cand("2", "Salgssjef", "Acme"),
          cand("3", "Data Engineer", "Other AS")]  # fmt: skip
    d = decide("Data Engineer", "Acme AS", "Oslo", cs)
    assert d.status == "found" and d.candidate and d.candidate.id == "1"


def test_headline_only_counts_when_it_is_a_near_exact_copy() -> None:
    nav = [cand("1", "Vil du bygge fremtidens plattform hos oss?", "Acme")]
    same = decide(
        "Plattformutvikler", "Acme", None, nav, "Vil du bygge fremtidens plattform hos oss?"
    )
    assert same.status == "found" and same.confidence < 1.0  # headline match carries a penalty
    close = decide("Utvikler", "Acme", None, nav, "Vil du bygge fremtidens plattform hos dere?")
    assert close.status != "found"


def test_similar_but_different_headlines_do_not_match() -> None:
    nav = [cand("1", "Vil du bidra med teknisk support i politiet?", "Politiet")]
    d = decide(
        "Fullstack-utvikler", "Politiet", None, nav, "Vil du bidra med utvikling i politiet?"
    )
    assert d.status != "found"  # 0.80 similar: different ads
