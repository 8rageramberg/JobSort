"""NavDetailSync: fetches the details of indexed NAV ads, resumably and politely.

What: takes ads whose details are pending (newest first), fetches each one's detail through
``get_uncached`` and saves only the whitelisted fields (job title, categories, link,
application URL, deadline) plus the cleaned requirements text in the 30-day text cache.
Why: the IT/data filter and full-text scoring need details, and the feed does not carry them.
Data rules (ADR-0007): ``contactList`` is never read, the raw response is never written, an
inactive or missing ad is deleted at once (store row, resolutions, cached text), the token is
never logged, and every request is paced by the guard (1 per 3 s per host).
Errors: ``OSError`` if NAV rejects the token even after the one allowed refresh (the run
stops); other per-ad failures are counted and the run stops after 5 in a row (breaker).
"""

import hashlib
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol

from jobbsorterer.domain.interfaces import PolicyViolation, UncachedHttpClient
from jobbsorterer.domain.models import (
    HttpResponse,
    PostingRef,
    ResolvedPosting,
    ResolvedText,
)
from jobbsorterer.resolve.extract import to_clean_posting
from jobbsorterer.resolve.nav_detail import (
    BASE_URL,
    DETAIL_PATH,
    NavAd,
    nav_headers,
    parse_nav_detail,
)
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.sources.nav_feed import with_token_retry

log = logging.getLogger("jobbsorterer.nav")
BREAKER_FAILURES = 5


def nav_cache_key(uuid: str) -> str:
    """Text-cache key of a NAV ad (the FINN-side cache uses the FINN id)."""
    return f"nav-{uuid}"


class DetailStore(Protocol):
    """Repository methods used here."""

    def nav_pending(self, limit: int) -> list[str]: ...
    def nav_save_details(
        self,
        uuid_: str,
        job_title: str | None,
        occupations: Sequence[str],
        link: str | None,
        application_url: str | None,
        deadline: date | None,
    ) -> None: ...
    def nav_counts(self) -> dict[str, int]: ...
    def remove_nav_ads(self, uuids: Sequence[str]) -> list[str]: ...
    def nav_row(self, uuid_: str) -> tuple[str, str, str | None] | None: ...


@dataclass
class SyncStats:
    """What one sync run did (counts only)."""

    fetched: int = 0
    removed: int = 0
    failed: int = 0
    remaining: int = 0
    stopped: str = "queue empty"


class NavDetailSync:
    """Fetch pending ad details within a time budget."""

    def __init__(
        self,
        store: DetailStore,
        http: UncachedHttpClient,
        token: Callable[[], str],
        cache: TextCache,
        refresh_token: Callable[[], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        batch: int = 50,
    ) -> None:
        self._store = store
        self._http = http
        self._token = token
        self._refresh = refresh_token
        self._cache = cache
        self._clock = clock
        self._now = now
        self._batch = batch

    def run(
        self, budget_s: float | None = None, progress: Callable[[SyncStats], None] | None = None
    ) -> SyncStats:
        """Process pending ads until the queue is empty, the budget ends, or the breaker trips."""
        stats = SyncStats()
        started = self._clock()
        failures = 0
        while True:
            pending = self._store.nav_pending(self._batch)
            if not pending:
                break
            for uuid in pending:
                if budget_s is not None and self._clock() - started >= budget_s:
                    stats.stopped = "time budget used"
                    return self._done(stats)
                try:
                    self._one(uuid, stats)
                    failures = 0
                except (OSError, PolicyViolation) as exc:
                    if "rejected the token" in str(exc):
                        raise
                    stats.failed += 1
                    failures += 1
                    log.warning("nav detail failed: %s", type(exc).__name__)
                    if failures >= BREAKER_FAILURES:
                        stats.stopped = "too many failures in a row"
                        return self._done(stats)
                if progress and (stats.fetched + stats.removed) % 25 == 0:
                    progress(self._done(stats))
        return self._done(stats)

    def _done(self, stats: SyncStats) -> SyncStats:
        stats.remaining = self._store.nav_counts().get("pending", 0)
        return stats

    def _one(self, uuid: str, stats: SyncStats) -> None:
        url = BASE_URL + DETAIL_PATH + uuid

        def fetch(token: str) -> HttpResponse:
            return self._http.get_uncached(url, nav_headers(token))

        resp = with_token_retry(fetch, self._token, self._refresh)
        if resp.status in (401, 403):
            raise OSError(f"NAV rejected the token (HTTP {resp.status}); it may have rotated")
        if resp.status == 404:
            self._remove(uuid, stats)
            return
        if resp.status != 200:
            raise OSError(f"NAV detail answered HTTP {resp.status}")
        try:
            ad = parse_nav_detail(resp.body)
        except ValueError:
            raise OSError("NAV detail was not valid JSON") from None
        if ad is None:  # inactive or unusable: delete at once
            self._remove(uuid, stats)
            return
        self._store.nav_save_details(
            uuid, ad.job_title, ad.occupations, ad.link, ad.application_url, ad.deadline
        )
        self._cache_text(uuid, ad)
        stats.fetched += 1

    def _remove(self, uuid: str, stats: SyncStats) -> None:
        for finn_id in self._store.remove_nav_ads([uuid]):
            self._cache.delete(finn_id)
        self._cache.delete(nav_cache_key(uuid))
        stats.removed += 1

    def _cache_text(self, uuid: str, ad: NavAd) -> None:
        row = self._store.nav_row(uuid)
        if row is None:
            return
        title, employer, municipal = row
        try:
            clean = to_clean_posting(ad.html, ad.deadline)
        except ValueError:
            return  # an ad without usable text is still indexed, just without cached text
        ref = PostingRef(
            source="nav", title=title, company=employer, location=municipal,
            seen_at=self._now(), source_id=uuid,
        )  # fmt: skip
        resolved = ResolvedPosting(
            ref=ref,
            text_url=ad.link,  # type: ignore[arg-type]
            resolver="nav",
            match_confidence=1.0,
            text_hash=hashlib.sha256(clean.requirements.encode()).hexdigest(),
        )
        self._cache.put(nav_cache_key(uuid), ResolvedText(resolved=resolved, clean=clean))
