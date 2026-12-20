import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobbsorterer.domain.interfaces import Source
from jobbsorterer.domain.models import HttpResponse
from jobbsorterer.sources.nav_feed import (
    BASE_URL,
    CURSOR_NAME,
    NavFeedSource,
    fetch_public_token,
)
from jobbsorterer.storage.sqlite_repository import SqliteRepository

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "nav"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
TOKEN = "SECRET.JWT.TOKEN"


def page(name: str) -> dict[str, object]:
    data: dict[str, object] = json.loads((FIX / name).read_text())
    return data


class FakeHttp:
    """Serves recorded feed pages by path; records every request."""

    def __init__(self, pages: dict[str, str], status: int = 200) -> None:
        self.pages = pages
        self.status = status
        self.requests: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append((url, dict(headers or {})))
        path = url.removeprefix(BASE_URL)
        body = self.pages.get(path, "{}")
        return HttpResponse(url=url, status=self.status, body=body)  # type: ignore[arg-type]


def two_pages() -> FakeHttp:
    p1, p2 = page("feed_page_1.json"), page("feed_page_2.json")
    return FakeHttp(
        {
            "/api/v1/feed": json.dumps(p1),
            str(p1["next_url"]): json.dumps(p2),
        }
    )


def source(http: FakeHttp, repo: SqliteRepository, max_pages: int = 20) -> NavFeedSource:
    return NavFeedSource(http, repo, lambda: TOKEN, now=lambda: NOW, max_pages=max_pages)


def test_conforms_to_source_protocol_and_delivers_active_postings() -> None:
    repo = SqliteRepository(":memory:")
    src: Source = source(two_pages(), repo)
    batch = src.fetch_new()
    p1, p2 = page("feed_page_1.json"), page("feed_page_2.json")
    n_items = len(p1["items"]) + len(p2["items"])  # type: ignore[arg-type]
    assert len(batch.new) + len(batch.inactive_ids) == n_items
    assert all(r.source == "nav" and r.source_id for r in batch.new)
    assert all(r.company and r.title for r in batch.new)


def test_inactive_and_masked_ads_are_reported_for_removal() -> None:
    batch = source(two_pages(), SqliteRepository(":memory:")).fetch_new()
    p2_items = page("feed_page_2.json")["items"]
    inactive_uuid = p2_items[0]["_feed_entry"]["uuid"]  # type: ignore[index]
    masked_uuid = p2_items[1]["_feed_entry"]["uuid"]  # type: ignore[index]
    assert {inactive_uuid, masked_uuid} <= set(batch.inactive_ids)
    assert inactive_uuid not in {r.source_id for r in batch.new}
    assert masked_uuid not in {r.source_id for r in batch.new}


def test_first_run_sends_bearer_and_if_modified_since_then_follows_next_url() -> None:
    http, repo = two_pages(), SqliteRepository(":memory:")
    source(http, repo).fetch_new()
    first_url, first_headers = http.requests[0]
    assert first_url == BASE_URL + "/api/v1/feed"
    assert first_headers["Authorization"] == f"Bearer {TOKEN}"
    assert first_headers["If-Modified-Since"] == "Tue, 15 Dec 2026 12:00:00 GMT"  # 3 days back
    assert len(http.requests) == 2
    assert "If-Modified-Since" not in http.requests[1][1]


def test_cursor_is_saved_and_next_run_resumes_from_it() -> None:
    http, repo = two_pages(), SqliteRepository(":memory:")
    source(http, repo).fetch_new()
    assert repo.get_cursor(CURSOR_NAME) == "/api/v1/feed/END-PAGE-ID"
    http2 = FakeHttp({"/api/v1/feed/END-PAGE-ID": json.dumps(page("feed_page_2.json"))})
    source(http2, repo).fetch_new()
    assert http2.requests[0][0] == BASE_URL + "/api/v1/feed/END-PAGE-ID"
    assert "If-Modified-Since" not in http2.requests[0][1]


def test_max_pages_caps_a_run_and_keeps_cursor_for_next_time() -> None:
    http, repo = two_pages(), SqliteRepository(":memory:")
    source(http, repo, max_pages=1).fetch_new()
    assert len(http.requests) == 1
    assert repo.get_cursor(CURSOR_NAME) == str(page("feed_page_1.json")["next_url"])


def test_never_requests_ad_details_where_contact_info_lives() -> None:
    http = two_pages()
    source(http, SqliteRepository(":memory:")).fetch_new()
    assert not any("feedentry" in url for url, _ in http.requests)


def test_location_is_title_cased() -> None:
    batch = source(two_pages(), SqliteRepository(":memory:")).fetch_new()
    assert all(r.location is None or r.location != r.location.upper() for r in batch.new)


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_token_raises_without_leaking_it(status: int) -> None:
    with pytest.raises(OSError) as info:
        source(FakeHttp({}, status=status), SqliteRepository(":memory:")).fetch_new()
    assert TOKEN not in str(info.value)
    assert "rotated" in str(info.value)


def test_server_error_and_bad_payloads_raise_oserror() -> None:
    repo = SqliteRepository(":memory:")
    with pytest.raises(OSError):
        source(FakeHttp({}, status=500), repo).fetch_new()
    with pytest.raises(OSError):
        source(FakeHttp({"/api/v1/feed": "not json"}), repo).fetch_new()
    with pytest.raises(OSError):
        source(FakeHttp({"/api/v1/feed": "{}"}), repo).fetch_new()


def test_public_token_parsing() -> None:
    body = "Current public token for Nav Job Vacancy Feed:\neyJ.abc.def\n"
    http = FakeHttp({"/api/publicToken": body})
    assert fetch_public_token(http) == "eyJ.abc.def"
    with pytest.raises(OSError):
        fetch_public_token(FakeHttp({"/api/publicToken": "Something went wrong"}))
