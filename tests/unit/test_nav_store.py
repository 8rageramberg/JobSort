"""NAV store (step 9b): detail sync, token handling, coarse filter, ETag, config, migration."""

import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobbsorterer.domain.models import HttpResponse, PostingRef
from jobbsorterer.resolve.nav_config import load_nav_config
from jobbsorterer.resolve.nav_details import NavDetailSync, nav_cache_key
from jobbsorterer.resolve.nav_wiring import nav_lock
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.sources.nav_feed import BASE_URL, ETAG_NAME, NavFeedSource, with_token_retry
from jobbsorterer.storage.sqlite_repository import SqliteRepository

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
DETAIL = json.loads(Path("tests/fixtures/nav/detail_ad.json").read_text())
UUID = DETAIL["uuid"]
TOKEN = "SECRET.JWT.TOKEN"


def nav_ref(uuid: str, title: str = "Data Engineer", municipal: str = "Oslo") -> PostingRef:
    return PostingRef(
        source="nav", title=title, company="Eksempel AS", location=municipal, seen_at=NOW,
        source_id=uuid,
    )  # fmt: skip


def detail_body(uuid: str, status: str = "ACTIVE", categories: bool = True) -> str:
    d = json.loads(json.dumps(DETAIL))
    d["uuid"], d["status"] = uuid, status
    if categories:
        d["ad_content"]["occupationCategories"] = [{"level1": "IT", "level2": "Utvikling"}]
    return json.dumps(d)


class FakeHttp:
    def __init__(self, bodies: dict[str, tuple[int, str]] | None = None) -> None:
        self.bodies = bodies or {}
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get_uncached(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.calls.append((url, dict(headers or {})))
        uuid = url.rsplit("/", 1)[-1]
        status, body = self.bodies.get(uuid, (200, detail_body(uuid)))
        return HttpResponse(url=url, status=status, body=body)  # type: ignore[arg-type]


def repo_with(*uuids: str) -> SqliteRepository:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    repo.upsert_nav_ads([nav_ref(u) for u in uuids])
    return repo


def sync(repo: SqliteRepository, http: FakeHttp, tmp: Path, **kw: object) -> NavDetailSync:
    return NavDetailSync(repo, http, lambda: TOKEN, TextCache(tmp / "c"), now=lambda: NOW, **kw)  # type: ignore[arg-type]


def test_sync_saves_whitelisted_fields_and_caches_text(tmp_path: Path) -> None:
    repo = repo_with(UUID)
    stats = sync(repo, FakeHttp(), tmp_path).run()
    assert (stats.fetched, stats.remaining) == (1, 0)
    assert repo.nav_counts() == {"done": 1}
    assert repo.nav_category_counts() == {"IT > Utvikling": 1}
    assert TextCache(tmp_path / "c").get(nav_cache_key(UUID)) is not None


def test_contact_data_never_reaches_db_cache_or_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repo = repo_with(UUID)
    caplog.set_level(logging.DEBUG)
    sync(repo, FakeHttp(), tmp_path).run()
    dump = "\n".join(repo._conn.iterdump())  # noqa: SLF001
    dump += "".join(p.read_text() for p in (tmp_path / "c").rglob("*") if p.is_file())
    dump += caplog.text
    for secret in ("FAKE CONTACT NAME", "fake.contact@example.invalid", "99999999", TOKEN):
        assert secret not in dump


def test_inactive_and_404_are_deleted(tmp_path: Path) -> None:
    repo = repo_with("a", "b")
    http = FakeHttp({"a": (404, ""), "b": (200, detail_body("b", status="INACTIVE"))})
    stats = sync(repo, http, tmp_path).run()
    assert stats.removed == 2
    assert repo.nav_counts() == {}


def test_budget_stops_and_resume_continues(tmp_path: Path) -> None:
    repo = repo_with("a", "b", "c")
    ticks = iter([0.0, 0.0, 1.0, 99.0, 99.0, 99.0])
    first = sync(repo, FakeHttp(), tmp_path, clock=lambda: next(ticks)).run(budget_s=5)
    assert first.stopped == "time budget used" and first.fetched == 2 and first.remaining == 1
    second = sync(repo, FakeHttp(), tmp_path).run()
    assert second.fetched == 1 and second.remaining == 0


def test_breaker_trips_after_consecutive_failures(tmp_path: Path) -> None:
    repo = repo_with(*"abcdefgh")
    http = FakeHttp({u: (500, "") for u in "abcdefgh"})
    stats = sync(repo, http, tmp_path).run()
    assert stats.stopped == "too many failures in a row"
    assert len(http.calls) == 5


def test_rejected_private_token_is_an_error_without_retry(tmp_path: Path) -> None:
    repo = repo_with("a")
    http = FakeHttp({"a": (401, "")})
    with pytest.raises(OSError, match="rejected the token") as exc:
        sync(repo, http, tmp_path).run()
    assert TOKEN not in str(exc.value)
    assert len(http.calls) == 1


def test_public_token_is_refreshed_once_on_401(tmp_path: Path) -> None:
    calls: list[str] = []

    def fetch(token: str) -> HttpResponse:
        calls.append(token)
        return HttpResponse(url="https://x.test/", status=401 if token == "old" else 200, body="")  # type: ignore[arg-type]

    resp = with_token_retry(fetch, lambda: "old", lambda: "new")
    assert resp.status == 200 and calls == ["old", "new"]
    calls.clear()
    assert with_token_retry(fetch, lambda: "old", None).status == 401 and calls == ["old"]


class FeedHttp:
    def __init__(
        self, items: list[dict[str, str]], status: int = 200, next_url: str | None = None
    ) -> None:
        self.items, self.status, self.next_url = items, status, next_url
        self.next_id: str | None = None
        self.requests: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append((url, dict(headers or {})))
        body = json.dumps({"items": self.items, "next_url": self.next_url, "next_id": self.next_id})
        return HttpResponse(
            url=url,  # type: ignore[arg-type]
            status=self.status,
            body="" if self.status == 304 else body,
            etag='"v1"',
        )


def feed_item(uuid: str, status: str, municipal: str, masked: bool = False) -> dict[str, object]:
    entry = {
        "uuid": uuid, "status": status, "municipal": municipal,
        "title": "" if masked else "Data Engineer",
        "businessName": "" if masked else "Eksempel AS",
        "sistEndret": "2026-12-19T10:00:00+01:00",
    }  # fmt: skip
    return {"id": uuid, "title": "x", "date_modified": "2026-12-19T10:00:00+01:00",
            "_feed_entry": entry}  # fmt: skip


def test_coarse_filter_before_details_and_inactive_deleted_regardless_of_area() -> None:
    items = [
        feed_item("in", "ACTIVE", "OSLO"),
        feed_item("out", "ACTIVE", "TROMSØ"),
        feed_item("gone-far", "INACTIVE", "TROMSØ"),
        feed_item("masked", "ACTIVE", "OSLO", masked=True),
    ]
    http = FeedHttp(items)  # type: ignore[arg-type]
    src = NavFeedSource(
        http, SqliteRepository(":memory:"), lambda: TOKEN, now=lambda: NOW,
        municipalities=frozenset({"oslo"}),
    )  # fmt: skip
    batch = src.fetch_new()
    assert [r.source_id for r in batch.new] == ["in"]
    assert sorted(batch.inactive_ids) == ["gone-far", "masked"]
    assert all("/feedentry/" not in url for url, _ in http.requests)  # no detail call at all


def test_etag_saved_and_304_means_no_change() -> None:
    repo = SqliteRepository(":memory:")
    http = FeedHttp([], next_url="/api/v1/feed?poll=1")
    NavFeedSource(http, repo, lambda: TOKEN, now=lambda: NOW).fetch_new()  # sets the cursor
    NavFeedSource(FeedHttp([]), repo, lambda: TOKEN, now=lambda: NOW).fetch_new()  # polls it
    assert (repo.get_cursor(ETAG_NAME) or "").endswith('"v1"')
    http2 = FeedHttp([], status=304)
    batch = NavFeedSource(http2, repo, lambda: TOKEN, now=lambda: NOW).fetch_new()
    assert not batch.new and not batch.inactive_ids
    assert http2.requests[0][1].get("If-None-Match") == '"v1"'
    assert http2.requests[0][0] == BASE_URL + "/api/v1/feed?poll=1"  # polls the saved cursor


def test_nav_config_loads_and_it_filter_is_off_when_list_empty() -> None:
    cfg = load_nav_config(Path("config/nav.yaml"))
    assert "oslo" in cfg.municipality_set and "bærum" in cfg.municipality_set
    assert cfg.occupation_allow == [] and cfg.is_it(["Whatever > X"])


def test_migration_5_adds_detail_columns() -> None:
    repo = SqliteRepository(":memory:")
    cols = {r[1] for r in repo._conn.execute("PRAGMA table_info(nav_ads)")}  # noqa: SLF001
    assert {"details_state", "job_title", "occupations", "link", "application_url"} <= cols
    assert not any("contact" in c for c in cols)
    assert repo._conn.execute("PRAGMA user_version").fetchone()[0] >= 5  # noqa: SLF001
    repo._conn.execute(  # noqa: SLF001
        "INSERT INTO nav_ads (uuid, title, employer, municipal, last_seen)"
        " VALUES ('old','t','e','Oslo','2026-12-01')"
    )  # a row written the old way (without detail columns) must default to "details pending"
    assert repo.nav_pending(10) == ["old"]


def test_lock_is_exclusive(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    with nav_lock(path) as first, nav_lock(path) as second:
        assert first is True and second is False


def test_caught_up_only_when_feed_end_reached() -> None:
    repo = SqliteRepository(":memory:")
    more = NavFeedSource(
        FeedHttp([], next_url="/api/v1/feed/x"), repo, lambda: TOKEN, now=lambda: NOW, max_pages=1
    )
    http = FeedHttp([], next_url="/api/v1/feed/x")
    http.next_id = "more"
    more = NavFeedSource(http, repo, lambda: TOKEN, now=lambda: NOW, max_pages=1)
    more.fetch_new()
    assert more.caught_up is False  # page cap hit, feed continues
    end = NavFeedSource(FeedHttp([]), repo, lambda: TOKEN, now=lambda: NOW)
    end.fetch_new()
    assert end.caught_up is True
