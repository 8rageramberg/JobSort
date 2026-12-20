from pathlib import Path

import pytest

from jobbsorterer.sources.finn_email import FinnEmailError, FinnEmailSource, parse_alert

FIXTURE = Path("tests/fixtures/finn_email/alert_it_alt.eml")


def test_fixture_parses_100_percent() -> None:
    a = parse_alert(FIXTURE.read_bytes())
    assert a.expected == 30
    assert len(a.refs) == 30
    assert a.parse_rate == 1.0
    assert a.search_name == "IT ALT"
    assert a.total_hits == 52


def test_fields_and_comma_in_company() -> None:
    refs = {r.source_id: r for r in parse_alert(FIXTURE.read_bytes()).refs}
    r = refs["483053657"]
    assert (r.company, r.location, r.search_name) == ("Tolletaten", "Oslo", "IT ALT")
    assert str(r.finn_url) == "https://www.finn.no/483053657"
    assert "?" not in str(r.finn_url)
    assert refs["483058990"].company == "Øst Teknologiledelse og rådgiving"


def test_unknown_layout_lowers_parse_rate() -> None:
    raw = FIXTURE.read_bytes().replace(b"Tolletaten, Oslo", b"Tolletaten")
    a = parse_alert(raw)
    assert len(a.refs) == 29
    assert a.parse_rate < 1.0


class FakeImap:
    def __init__(self, raw: bytes | list[bytes], bad: bool = False) -> None:
        self.raws = [raw] if isinstance(raw, bytes) else raw
        self.bad = bad
        self.calls: list[str] = []

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.calls.append("login")
        return "OK", []

    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]:
        self.calls.append(f"select readonly={readonly}")
        return "OK", [b"1"]

    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]:
        self.calls.append("search")
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.raws)))]

    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
        self.calls.append(f"fetch {message_parts}")
        return "OK", [
            (b"1 (BODY[] {1}", b"garbage" if self.bad else self.raws[int(message_set) - 1]),
            b")",
        ]

    def logout(self) -> tuple[str, list[bytes]]:
        self.calls.append("logout")
        return "BYE", []


def test_source_is_readonly_peek_and_dedupes() -> None:
    raw = FIXTURE.read_bytes()
    fake = FakeImap([raw, raw])
    batch = FinnEmailSource("u", "p", connect=lambda: fake).fetch_new()
    assert len(batch.new) == 30  # the same alert twice collapses by ad id
    assert "select readonly=True" in fake.calls
    assert all(
        c in {"login", "search", "logout", "select readonly=True"} or "PEEK" in c
        for c in fake.calls
    )


def test_low_parse_rate_raises() -> None:
    with pytest.raises(FinnEmailError):
        FinnEmailSource("u", "p", connect=lambda: FakeImap(b"", bad=True)).fetch_new()


def test_missing_credentials() -> None:
    with pytest.raises(FinnEmailError):
        FinnEmailSource(None, None).count_alerts()


def _variant(name: str, total: int, swap: tuple[str, str] | None = None) -> bytes:
    raw = FIXTURE.read_bytes().decode()
    raw = raw.replace("s=C3=B8ket: IT ALT", f"s=C3=B8ket: {name}")
    raw = raw.replace("52 nye treff", f"{total} nye treff")
    if swap:
        raw = raw.replace(*swap)
    return raw.encode()


def test_truncation_detected_when_n_exceeds_listed() -> None:
    a = parse_alert(FIXTURE.read_bytes())  # says 52 hits, lists 30
    assert a.report.truncated
    assert (a.report.search_name, a.report.listed, a.report.total) == ("IT ALT", 30, 52)


def test_not_truncated_when_n_equals_listed() -> None:
    assert not parse_alert(_variant("Data AI", 30)).report.truncated


def test_several_searches_tagged_deduped_and_reported() -> None:
    first = _variant("Data AI", 30)  # overlaps fully with the second on purpose
    second = _variant("Utvikling", 52, swap=("finn.no/483053657", "finn.no/999000111"))
    fake = FakeImap([first, second])
    batch = FinnEmailSource("u", "p", connect=lambda: fake).fetch_new()
    by_id = {r.source_id: r for r in batch.new}
    assert len(batch.new) == 31  # 30 shared ids collapse, 1 new id from the second search
    assert by_id["483055689"].search_name == "Data AI"  # first search wins on overlap
    assert by_id["999000111"].search_name == "Utvikling"
    assert [(r.search_name, r.listed, r.total, r.truncated) for r in batch.search_reports] == [
        ("Data AI", 30, 30, False),
        ("Utvikling", 30, 52, True),
    ]


def test_all_alerts_does_not_raise_on_bad_alert() -> None:
    fake = FakeImap([FIXTURE.read_bytes(), b"garbage"])
    alerts = FinnEmailSource("u", "p", connect=lambda: fake).all_alerts()
    assert [a.parse_rate for a in alerts] == [1.0, 1.0]  # garbage has no entries -> rate 1.0
    assert alerts[1].expected == 0


def test_html_is_never_the_parsed_part() -> None:
    a = parse_alert(FIXTURE.read_bytes())
    assert a.mime_part == "text/plain"


HTML_FIXTURE = Path("tests/fixtures/finn_email/alert_it_alt_final_html.eml")


def test_html_fixture_parses_100_percent_with_job_titles() -> None:
    a = parse_alert(HTML_FIXTURE.read_bytes())
    assert (a.expected, len(a.refs), a.parse_rate) == (30, 30, 1.0)
    assert (a.search_name, a.total_hits) == ("IT ALT FINAL", 67)
    by_id = {r.source_id: r for r in a.refs}
    r = by_id["483077929"]
    assert r.title == "Senior Data Platform Engineer"  # job title from the HTML part
    assert r.headline == "Data beveger Oslo"  # advertiser headline kept for reference
    assert r.company == "Sporveien AS"
    assert sum(1 for x in a.refs if x.title != x.headline) >= 28


def test_title_with_company_ampersand_and_dash_is_decoded() -> None:
    by_id = {r.source_id: r for r in parse_alert(HTML_FIXTURE.read_bytes()).refs}
    r = by_id["483055187"]
    assert r.company == "ECIT F&A Tech AS"
    assert r.title.startswith("Analytics Engineer – bygg datamodellen")


def test_without_html_part_title_falls_back_to_headline() -> None:
    for r in parse_alert(FIXTURE.read_bytes()).refs:  # the text-only fixture
        assert r.title == r.headline


def test_html_never_changes_the_parse_rate() -> None:
    a, b = parse_alert(HTML_FIXTURE.read_bytes()), parse_alert(FIXTURE.read_bytes())
    assert a.parse_rate == b.parse_rate == 1.0


def test_senior_title_from_html_reaches_the_prefilter() -> None:
    from datetime import date

    from jobbsorterer.domain.models import CleanPosting
    from jobbsorterer.filter.rules import RuleFilter, load_filter_config

    flt = RuleFilter(load_filter_config(Path("config/filters.yaml")), date(2026, 12, 19))
    stub = CleanPosting(requirements="", language="no")
    by_id = {r.source_id: r for r in parse_alert(HTML_FIXTURE.read_bytes()).refs}
    assert not flt.decide(by_id["483077929"], stub).keep  # "Senior ..." was hidden by the headline


def test_connection_errors_become_connection_errors_not_tracebacks() -> None:
    import imaplib

    from jobbsorterer.sources.finn_email import FinnConnectionError, FinnLoginError

    class DropsOnFetch(FakeImap):
        def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
            raise imaplib.IMAP4.abort("socket error: EOF")

    class DropsOnSearch(FakeImap):
        def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]:
            raise imaplib.IMAP4.abort("socket error: EOF")

    class BadPassword(FakeImap):
        def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    def unreachable() -> FakeImap:
        raise OSError("network is down")

    raw = FIXTURE.read_bytes()
    for fake in (DropsOnFetch(raw), DropsOnSearch(raw)):
        with pytest.raises(FinnConnectionError):
            FinnEmailSource("u", "p", connect=lambda f=fake: f).fetch_new()  # type: ignore[misc]
    with pytest.raises(FinnConnectionError):
        FinnEmailSource("u", "p", connect=unreachable).fetch_new()
    with pytest.raises(FinnLoginError):
        FinnEmailSource("u", "p", connect=lambda: BadPassword(raw)).fetch_new()


def test_html_title_rate_is_reported() -> None:
    a, b = parse_alert(HTML_FIXTURE.read_bytes()), parse_alert(FIXTURE.read_bytes())
    # Two ads (Hesselberg, Norconsult) carry only the company name in the HTML: no job title.
    assert a.html_titles == 28 and round(a.title_rate, 2) == 0.93
    assert b.html_titles == 0 and b.title_rate == 0.0  # text-only fixture has no HTML part
