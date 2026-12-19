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
    def __init__(self, raw: bytes, bad: bool = False) -> None:
        self.raw, self.bad = raw, bad
        self.calls: list[str] = []

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.calls.append("login")
        return "OK", []

    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]:
        self.calls.append(f"select readonly={readonly}")
        return "OK", [b"1"]

    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]:
        self.calls.append("search")
        return "OK", [b"1 2"]

    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
        self.calls.append(f"fetch {message_parts}")
        return "OK", [(b"1 (BODY[] {1}", b"garbage" if self.bad else self.raw), b")"]

    def logout(self) -> tuple[str, list[bytes]]:
        self.calls.append("logout")
        return "BYE", []


def test_source_is_readonly_peek_and_dedupes() -> None:
    fake = FakeImap(FIXTURE.read_bytes())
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
