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
from jobbsorterer.domain.models import PostingRef, SourceBatch

BASE_URL = "https://pam-stilling-feed.nav.no"
FEED_PATH = "/api/v1/feed"
PUBLIC_TOKEN_PATH = "/api/publicToken"
CURSOR_NAME = "nav_feed_next_url"


class CursorStore(Protocol):
    """Where the feed position is remembered between runs."""

    def get_cursor(self, name: str) -> str | None:
        """Return the saved cursor or None."""
        ...

    def set_cursor(self, name: str, value: str) -> None:
        """Save the cursor."""
        ...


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
    ) -> None:
        self._http = http
        self._cursors = cursors
        self._token = token
        self._lookback = timedelta(days=lookback_days)
        self._max_pages = max_pages
        self._now = now

    def fetch_new(self) -> SourceBatch:
        """Read up to ``max_pages`` pages from the saved cursor and save the new cursor."""
        headers: dict[str, str] = {
            "Authorization": f"Bearer {self._token()}",
            "Accept": "application/json",
        }
        url = self._cursors.get_cursor(CURSOR_NAME)
        if url is None:
            url = FEED_PATH
            since = format_datetime(self._now() - self._lookback, usegmt=True)
            headers["If-Modified-Since"] = since
        batch = SourceBatch()
        for _ in range(self._max_pages):
            page = self._read_page(url, headers)
            self._collect(page, batch)
            next_url = page.get("next_url")
            if not isinstance(next_url, str) or not next_url:
                break
            url = next_url
            self._cursors.set_cursor(CURSOR_NAME, url)
            headers.pop("If-Modified-Since", None)
            if page.get("next_id") is None:
                break  # end of feed: next_url is the page to poll next time
        return batch

    def _read_page(self, path: str, headers: Mapping[str, str]) -> dict[str, Any]:
        resp = self._http.get(BASE_URL + path, headers)
        if resp.status in (401, 403):
            raise OSError(f"NAV feed rejected the token (HTTP {resp.status}); it may have rotated")
        if resp.status != 200:
            raise OSError(f"NAV feed answered HTTP {resp.status}")
        try:
            page = json.loads(resp.body)
        except json.JSONDecodeError as exc:
            raise OSError("NAV feed returned invalid JSON") from exc
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise OSError("NAV feed page has no items list")
        return page

    @staticmethod
    def _collect(page: Mapping[str, Any], batch: SourceBatch) -> None:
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
