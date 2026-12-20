"""ResolverChain: tries resolvers in order and records how each posting was resolved.

What: for each posting, return cached text if there is some, else ask the resolvers in turn
(first ``found`` wins). Every outcome (found / ambiguous / none) is saved in ``resolutions``
for the 2-week coverage measurement. A resolver that fails 3 times in a row is skipped for
the rest of the run (circuit breaker); a time budget defers the rest to the next run.
Errors: none raised; network and policy errors are logged by class name only.
"""

import logging
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from jobbsorterer.domain.interfaces import PolicyViolation, Source, TextResolver
from jobbsorterer.domain.models import PostingRef, ResolvedText, SourceBatch
from jobbsorterer.resolve.text_cache import TextCache

log = logging.getLogger("jobbsorterer.resolve")
BREAKER_FAILURES = 3


class ResolutionStore(Protocol):
    """The repository methods the chain and the NAV refresh use."""

    def save_resolution(
        self,
        ref: PostingRef,
        status: str,
        resolver: str | None = None,
        confidence: float | None = None,
        text_url: str | None = None,
        text_hash: str | None = None,
        match_id: str | None = None,
    ) -> None: ...
    def upsert_nav_ads(self, refs: Sequence[PostingRef]) -> None: ...
    def remove_nav_ads(self, uuids: Sequence[str]) -> list[str]: ...


def refresh_nav_index(source: Source, store: ResolutionStore, cache: TextCache) -> SourceBatch:
    """Update the NAV index from the feed; inactive ads vanish at once, with their text."""
    batch = source.fetch_new()
    store.upsert_nav_ads(batch.new)
    for source_id in store.remove_nav_ads(batch.inactive_ids):
        cache.delete(source_id)
    for uuid in batch.inactive_ids:
        cache.delete(f"nav-{uuid}")  # the ad's own cached text (NAV-only postings)
    return batch


class ResolverChain:
    """Resolve postings to ad text; see the module docstring."""

    def __init__(
        self,
        resolvers: Sequence[TextResolver],
        store: ResolutionStore,
        cache: TextCache,
        prepare_steps: Sequence[Callable[[], object]] = (),
        max_seconds: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resolvers = resolvers
        self._store = store
        self._cache = cache
        self._steps = prepare_steps
        self._max_seconds = max_seconds
        self._clock = clock
        self._started = clock()
        self._failures: dict[int, int] = {}

    def prepare(self) -> list[str]:
        """Purge old text and refresh indexes; return warnings for the report."""
        self._started = self._clock()
        self._cache.purge()
        warnings: list[str] = []
        for step in self._steps:
            try:
                step()
            except (OSError, PolicyViolation) as exc:
                log.warning("resolver prepare failed: %s", type(exc).__name__)
                warnings.append("⚠ NAV index not refreshed today; the last one is used")
        return warnings

    def resolve(self, ref: PostingRef) -> ResolvedText | None:
        """Cached or freshly found text for ``ref``; None means manual."""
        if not ref.source_id:
            return None
        cached = self._cache.get(ref.source_id)
        if cached is not None:
            return cached
        if self._clock() - self._started > self._max_seconds:
            return None  # out of time: not recorded, so a later run can try again
        status = "manual"
        for number, resolver in enumerate(self._resolvers):
            if self._failures.get(number, 0) >= BREAKER_FAILURES:
                continue
            try:
                result = resolver.resolve(ref)
            except (OSError, PolicyViolation) as exc:
                self._failures[number] = self._failures.get(number, 0) + 1
                log.warning("resolver failed: %s", type(exc).__name__)
                continue
            self._failures[number] = 0
            if result.status == "found" and result.text is not None:
                r = result.text.resolved
                self._cache.put(ref.source_id, result.text)
                self._store.save_resolution(
                    ref, "found", r.resolver, r.match_confidence, str(r.text_url), r.text_hash,
                    match_id=str(r.text_url).rstrip("/").rsplit("/", 1)[-1],
                )  # fmt: skip
                return result.text
            if result.status == "ambiguous":
                status = "ambiguous"
        self._store.save_resolution(ref, status)
        return None
