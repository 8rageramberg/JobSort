import json
import sqlite3
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobbsorterer.domain.interfaces import PolicyViolation
from jobbsorterer.domain.models import (
    CleanPosting,
    HttpResponse,
    PostingRef,
    ResolutionResult,
    ResolvedPosting,
    ResolvedText,
    SourceBatch,
)
from jobbsorterer.resolve.chain import ResolverChain, refresh_nav_index
from jobbsorterer.resolve.extract import html_to_text, to_clean_posting
from jobbsorterer.resolve.matching import Candidate
from jobbsorterer.resolve.nav_detail import NavDetailResolver, parse_nav_detail
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.storage.sqlite_repository import SqliteRepository

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)  # noqa: UP017
DETAIL = Path("tests/fixtures/nav/detail_ad.json").read_text()
UUID = "11111111-1111-1111-1111-111111111111"
FAKE_CONTACT = (
    "FAKE CONTACT NAME",
    "fake.contact@example.invalid",
    "99999999",
    "FAKE CONTACT TITLE",
)


def ref(
    n: int = 1, title: str = "Data Engineer", company: str = "Eksempel Teknologi AS"
) -> PostingRef:
    return PostingRef(
        source="finn_email", title=title, company=company, location="Oslo", seen_at=NOW,
        finn_url=f"https://www.finn.no/{n}", source_id=str(n),  # type: ignore[arg-type]
    )  # fmt: skip


class FakeHttp:
    def __init__(self, body: str = DETAIL, status: int = 200) -> None:
        self.body, self.status, self.calls = body, status, []  # type: ignore[var-annotated]

    def get_uncached(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.calls.append((url, dict(headers or {})))
        return HttpResponse(url=url, status=self.status, body=self.body)  # type: ignore[arg-type]


def resolver(http: FakeHttp | None = None) -> tuple[NavDetailResolver, FakeHttp]:
    http = http or FakeHttp()
    ads = [Candidate(UUID, "Data Engineer", "Eksempel Teknologi", "Oslo")]
    return NavDetailResolver(lambda: ads, http, lambda: "tok", lambda: NOW), http


# -- parsing and extraction -----------------------------------------------------------------


def test_detail_fields_are_whitelisted_and_contacts_are_never_read() -> None:
    ad = parse_nav_detail(DETAIL)
    assert ad is not None
    assert ad.deadline == date(2027, 1, 15)
    assert ad.link.endswith(UUID)
    dumped = json.dumps(vars(ad), default=str)
    assert not any(c in dumped for c in FAKE_CONTACT)


def test_inactive_or_malformed_detail_is_none() -> None:
    inactive = json.loads(DETAIL) | {"status": "INACTIVE"}
    assert parse_nav_detail(json.dumps(inactive)) is None
    assert parse_nav_detail('{"status": "ACTIVE"}') is None
    with pytest.raises(ValueError):
        parse_nav_detail("not json")


def test_requirements_section_is_picked_by_nav_section_id() -> None:
    ad = parse_nav_detail(DETAIL)
    assert ad
    clean = to_clean_posting(ad.html, ad.deadline)
    assert "Minst 3 års relevant erfaring" in clean.requirements
    assert "Mastergrad i informatikk" in clean.requirements
    assert "Utvikle dataplattformen" not in clean.requirements  # responsibilities left out
    assert "Gode betingelser" not in clean.requirements
    assert clean.about.startswith("Vi er et teknologiselskap")
    assert clean.deadline == date(2027, 1, 15) and clean.language == "nb"


def test_page_without_sections_splits_on_headings() -> None:
    html = (
        "<h1>Utvikler</h1><p>Vi bygger programvare for hele landet, og vi vokser raskt.</p>"
        "<h2>Kvalifikasjoner</h2><ul><li>Python</li><li>2 års erfaring</li></ul>"
        "<h2>Vi tilbyr</h2><p>Frukt og fleksitid</p>"
    )
    clean = to_clean_posting(html)
    assert "2 års erfaring" in clean.requirements and "Frukt" not in clean.requirements


def test_unrecognised_structure_keeps_the_whole_text() -> None:
    html = "<p>Stillingen krever ikke noe spesielt, men vi vil gjerne at du liker å jobbe.</p>"
    assert "liker å jobbe" in to_clean_posting(html).requirements
    with pytest.raises(ValueError):
        to_clean_posting("<p>kort</p>")
    assert html_to_text("<ul><li>a</li><li>b</li></ul>") == "- a\n- b"


# -- resolver -------------------------------------------------------------------------------


def test_resolver_finds_and_sends_token_only_to_nav() -> None:
    r, http = resolver()
    res = r.resolve(ref())
    assert res.status == "found" and res.text
    assert res.text.resolved.resolver == "nav"
    assert str(res.text.resolved.text_url).endswith(UUID)
    assert "3 års" in res.text.clean.requirements
    ((url, headers),) = http.calls
    assert url == f"https://pam-stilling-feed.nav.no/api/v1/feedentry/{UUID}"
    assert headers["Authorization"] == "Bearer tok"


def test_resolver_makes_no_request_without_a_match() -> None:
    r, http = resolver()
    assert r.resolve(ref(title="Sykepleier")).status == "none"
    assert r.resolve(ref(company="Helt Annet AS")).status == "none"
    assert http.calls == []


def test_resolver_rejected_token_and_gone_ad() -> None:
    with pytest.raises(OSError, match="rotated"):
        resolver(FakeHttp(status=401))[0].resolve(ref())
    assert resolver(FakeHttp(status=404))[0].resolve(ref()).status == "none"
    with pytest.raises(OSError):
        resolver(FakeHttp(status=500))[0].resolve(ref())


def test_resolver_never_uses_the_cached_client_method() -> None:
    class OnlyGet:
        def get(self, url: str, headers: dict[str, str] | None = None) -> HttpResponse:
            raise AssertionError("must use get_uncached")

    ads = [Candidate(UUID, "Data Engineer", "Eksempel Teknologi", "Oslo")]
    r = NavDetailResolver(lambda: ads, OnlyGet(), lambda: "t")  # type: ignore[arg-type]
    with pytest.raises(AttributeError):
        r.resolve(ref())


# -- cache, chain, storage -------------------------------------------------------------------


def text(n: int = 1) -> ResolvedText:
    res, _ = resolver()
    out = res.resolve(ref(n)).text
    assert out
    return out


def test_text_cache_roundtrip_expiry_and_delete(tmp_path: Path) -> None:
    clock = [1_000_000.0]
    cache = TextCache(tmp_path / "t", clock=lambda: clock[0])
    cache.put("1", text())
    assert cache.get("1") is not None
    clock[0] += 29 * 86400
    assert cache.get("1") is not None
    cache.put("2", text(2))
    clock[0] += 2 * 86400  # "1" is now 31 days old, "2" is 2 days old
    # files get their mtime from the real clock in this test, so age them explicitly
    import os

    old = clock[0] - 31 * 86400
    os.utime(tmp_path / "t" / "1.json", (old, old))
    assert cache.purge() == 1
    assert cache.get("1") is None and cache.get("2") is not None
    cache.delete("2")
    assert cache.get("2") is None


def test_cache_miss_on_corrupt_file(tmp_path: Path) -> None:
    cache = TextCache(tmp_path)
    (tmp_path / "1.json").write_text("{not json")
    assert cache.get("1") is None


class StubResolver:
    def __init__(self, result: ResolutionResult | Exception) -> None:
        self.result, self.calls = result, 0

    def resolve(self, ref: PostingRef) -> ResolutionResult:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def found() -> ResolutionResult:
    return ResolutionResult(status="found", text=text(), confidence=1.0)


def chain(
    tmp_path: Path, *resolvers: StubResolver, **kw: object
) -> tuple[ResolverChain, SqliteRepository]:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    repo.start_run()
    return ResolverChain(list(resolvers), repo, TextCache(tmp_path / "c"), **kw), repo  # type: ignore[arg-type]


def test_chain_first_found_wins_and_is_recorded(tmp_path: Path) -> None:
    a, b = StubResolver(ResolutionResult(status="none")), StubResolver(found())
    c, repo = chain(tmp_path, a, b)
    assert c.resolve(ref()) is not None
    assert repo.resolution_counts() == {"nav/found": 1}


def test_chain_uses_cache_before_resolvers(tmp_path: Path) -> None:
    a = StubResolver(found())
    c, _ = chain(tmp_path, a)
    c.resolve(ref())
    c.resolve(ref())
    assert a.calls == 1


def test_chain_records_manual_and_ambiguous(tmp_path: Path) -> None:
    c, repo = chain(tmp_path, StubResolver(ResolutionResult(status="ambiguous")))
    assert c.resolve(ref(1)) is None
    c2, _ = chain(tmp_path, StubResolver(ResolutionResult(status="none")))
    assert c2.resolve(ref(2)) is None
    assert set(repo.resolution_counts()) == {"ambiguous", "manual"}


def test_chain_breaker_stops_a_failing_resolver_after_three(tmp_path: Path) -> None:
    bad = StubResolver(OSError("down"))
    c, _ = chain(tmp_path, bad)
    for n in range(1, 6):
        assert c.resolve(ref(n)) is None
    assert bad.calls == 3


def test_chain_survives_policy_violation(tmp_path: Path) -> None:
    c, _ = chain(tmp_path, StubResolver(PolicyViolation("robots")), StubResolver(found()))
    assert c.resolve(ref()) is not None


def test_chain_time_budget_defers_without_recording(tmp_path: Path) -> None:
    t = [0.0]
    c, repo = chain(tmp_path, StubResolver(found()), max_seconds=10, clock=lambda: t[0])
    t[0] = 11.0
    assert c.resolve(ref()) is None
    assert repo.resolution_counts() == {}


def test_prepare_warns_when_the_nav_refresh_fails(tmp_path: Path) -> None:
    def boom() -> None:
        raise OSError("nav down")

    c, _ = chain(tmp_path, StubResolver(found()), prepare_steps=[boom])
    assert any("NAV index not refreshed" in w for w in c.prepare())


class FakeNavSource:
    def __init__(self, batch: SourceBatch) -> None:
        self.batch = batch

    def fetch_new(self) -> SourceBatch:
        return self.batch


def test_inactive_nav_ad_removes_index_row_resolution_and_cached_text(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    repo.start_run()
    cache = TextCache(tmp_path / "c")
    nav_ref = PostingRef(source="nav", title="Data Engineer", company="Eksempel Teknologi",
                         location="Oslo", seen_at=NOW, source_id=UUID)  # fmt: skip
    refresh_nav_index(FakeNavSource(SourceBatch(new=[nav_ref])), repo, cache)
    assert repo.nav_ads() == [(UUID, "Data Engineer", "Eksempel Teknologi", "Oslo")]
    c = ResolverChain([StubResolver(found())], repo, cache)
    assert c.resolve(ref(7)) is not None and cache.get("7") is not None
    refresh_nav_index(FakeNavSource(SourceBatch(inactive_ids=[UUID])), repo, cache)
    assert repo.nav_ads() == []
    assert cache.get("7") is None  # text removed at once
    assert repo.resolution_counts() == {"nav/removed": 1}


def test_nothing_with_contact_data_or_text_reaches_the_database(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    repo.start_run()
    c = ResolverChain([resolver()[0]], repo, TextCache(tmp_path / "c"))
    assert c.resolve(ref()) is not None
    repo.finish_run("ok")
    repo.close()
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    dump = "\n".join(conn.iterdump())
    assert not any(x in dump for x in FAKE_CONTACT)
    assert "Mastergrad" not in dump and "3 års" not in dump  # no ad text in the database
    cached = "".join(p.read_text() for p in (tmp_path / "c").glob("*.json"))
    assert not any(x in cached for x in FAKE_CONTACT)
    assert "3 års" in cached  # the cleaned text itself is cached locally (30 days)


def test_old_models_unchanged_text_url_never_finn() -> None:
    with pytest.raises(ValueError):
        ResolvedPosting(ref=ref(), text_url="https://www.finn.no/1",  # type: ignore[arg-type]
                        resolver="x", match_confidence=1.0, text_hash="h")  # fmt: skip
    assert CleanPosting(requirements="r", language="nb").requirements == "r"
    assert timedelta(days=30).days == 30
