"""NavFeedSource: postings from NAV's public job vacancy feed (pam-stilling-feed).

What: reads the feed pages (title, employer, municipality, status) through the
``HttpClient`` guard and delivers active postings plus ids of inactive/masked ones.
Why: NAV is the lawful, free main source (ADR-0001). Inactive postings must be removed
at once (NAV terms) and contact information is never stored: this source never requests
the per-ad detail endpoint, where contact lists live.
Errors: ``OSError`` if the feed rejects the token, answers with an error, or returns
malformed data. ``PolicyViolation`` is propagated from the guard. The token is never logged.
"""

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Any, Protocol

from pydantic import ValidationError

from jobbsorterer.domain.interfaces import HttpClient
from jobbsorterer.domain.models import HttpResponse, PostingRef, SourceBatch

BASE_URL = "https://pam-stilling-feed.nav.no"
FEED_PATH = "/api/v1/feed"
PUBLIC_TOKEN_PATH = "/api/publicToken"
CURSOR_NAME = "nav_feed_next_url"
ETAG_NAME = "nav_feed_etag"  # stored as "<url>\t<etag>": an ETag belongs to one page


class CursorStore(Protocol):
    """Where the feed position is remembered between runs."""

    def get_cursor(self, name: str) -> str | None:
        """Return the saved cursor or None."""
        ...

    def set_cursor(self, name: str, value: str) -> None:
        """Save the cursor."""
        ...


def with_token_retry(
    fetch: Callable[[str], HttpResponse],
    token: Callable[[], str],
    refresh: Callable[[], str] | None,
) -> HttpResponse:
    """Call ``fetch(token)``; on 401/403 get a fresh public token and retry exactly once.

    ``refresh`` is None for a private token (a rejected private token is an error, not retried).
    """
    resp = fetch(token())
    if resp.status in (401, 403) and refresh is not None:
        resp = fetch(refresh())
    return resp


def fetch_public_token(http: HttpClient) -> str:
    """Get NAV's documented public experiment token (rotates at irregular intervals)."""
    resp = http.get(BASE_URL + PUBLIC_TOKEN_PATH)
    if resp.status != 200:
        raise OSError(f"NAV public token endpoint answered HTTP {resp.status}")
    lines = [ln.strip() for ln in resp.body.splitlines() if ln.strip()]
    if not lines or " " in lines[-1]:
        raise OSError("NAV public token endpoint returned an unexpected format")
    return lines[-1]


class NavFeedSource:
    """``Source`` backed by the NAV feed."""

    def __init__(
        self,
        http: HttpClient,
        cursors: CursorStore,
        token: Callable[[], str],
        *,
        lookback_days: int = 3,
        max_pages: int = 20,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        municipalities: frozenset[str] | None = None,
        refresh_token: Callable[[], str] | None = None,
    ) -> None:
        self._municipalities = municipalities  # casefolded names; None = every municipality
        self._refresh = refresh_token
        self._http = http
        self._cursors = cursors
        self._token = token
        self._lookback = timedelta(days=lookback_days)
        self._max_pages = max_pages
        self._now = now
        self.caught_up = False  # True when the last fetch_new reached the end of the feed

    def fetch_new(self) -> SourceBatch:
        """Read up to ``max_pages`` pages from the saved cursor and save the new cursor.

        With a saved cursor the first page is requested with ``If-None-Match``; HTTP 304 means
        nothing changed. The run ends at the end of the feed (no ``next_url``/``next_id``); the
        next daily run continues from the saved cursor. No waiting other than the guard's pacing.
        """
        extra: dict[str, str] = {"Accept": "application/json"}
        url = self._cursors.get_cursor(CURSOR_NAME)
        if url is None:
            url = FEED_PATH
            since = format_datetime(self._now() - self._lookback, usegmt=True)  # RFC 1123
            extra["If-Modified-Since"] = since
        else:
            etag = self._stored_etag(url)
            if etag:
                extra["If-None-Match"] = etag
        batch = SourceBatch()
        self.caught_up = False
        for _ in range(self._max_pages):
            page = self._read_page(url, extra)
            if page is None:  # 304: unchanged since the last run
                self.caught_up = True
                break
            self._collect(page, batch)
            next_url = page.get("next_url")
            if not isinstance(next_url, str) or not next_url:
                self.caught_up = True
                break
            url = next_url
            self._cursors.set_cursor(CURSOR_NAME, url)
            extra.pop("If-Modified-Since", None)
            extra.pop("If-None-Match", None)
            if page.get("next_id") is None:
                self.caught_up = True
                break  # end of feed: next_url is the page to poll next time
        return batch

    def _stored_etag(self, url: str) -> str | None:
        stored = self._cursors.get_cursor(ETAG_NAME)
        if stored and "\t" in stored:
            saved_url, etag = stored.split("\t", 1)
            return etag if saved_url == url else None
        return None

    def _read_page(self, path: str, extra: Mapping[str, str]) -> dict[str, Any] | None:
        def fetch(token: str) -> HttpResponse:
            return self._http.get(BASE_URL + path, {"Authorization": f"Bearer {token}", **extra})

        resp = with_token_retry(fetch, self._token, self._refresh)
        if resp.status == 304:
            return None
        if resp.status in (401, 403):
            raise OSError(f"NAV feed rejected the token (HTTP {resp.status}); it may have rotated")
        if resp.status != 200:
            raise OSError(f"NAV feed answered HTTP {resp.status}")
        if resp.etag:
            self._cursors.set_cursor(ETAG_NAME, f"{path}\t{resp.etag}")
        try:
            page = json.loads(resp.body)
        except json.JSONDecodeError as exc:
            raise OSError("NAV feed returned invalid JSON") from exc
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise OSError("NAV feed page has no items list")
        return page

    def _collect(self, page: Mapping[str, Any], batch: SourceBatch) -> None:
        for item in page["items"]:
            entry = item.get("_feed_entry") or {}
            uuid = entry.get("uuid") or item.get("id")
            if not isinstance(uuid, str):
                continue
            title = (entry.get("title") or item.get("title") or "").strip()
            company = (entry.get("businessName") or "").strip()
            # Stopped ads are masked by NAV (title/employer removed): treat as inactive.
            if entry.get("status") != "ACTIVE" or not title or not company:
                batch.inactive_ids.append(uuid)
                continue
            municipal = (entry.get("municipal") or "").strip()
            if (
                self._municipalities is not None
                and municipal.casefold() not in self._municipalities
            ):
                continue  # coarse filter: outside the wanted area, never stored, no details fetched
            try:
                batch.new.append(
                    PostingRef(
                        source="nav",
                        title=title,
                        company=company,
                        location=(entry.get("municipal") or "").title() or None,
                        seen_at=datetime.fromisoformat(
                            entry.get("sistEndret") or item["date_modified"]
                        ),
                        source_id=uuid,
                    )
                )
            except (ValidationError, KeyError, ValueError):
                batch.inactive_ids.append(uuid)  # unusable entry: never keep it
