"""Builds the NAV parts (token, feed source, detail sync) the same way for every caller.

Used by the daily run, ``scripts/nav_sync.py`` and ``scripts/nav_categories.py``.
Token: the private ``JOBBSORTERER_NAV_TOKEN`` if set (a 401 is then an error, not retried),
otherwise NAV's public token, fetched fresh once per run and refreshed once on a 401.
The token is never logged and only ever sent to NAV (the guard sends it to the URL given).
"""

import fcntl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from jobbsorterer.config import Settings
from jobbsorterer.domain.interfaces import HttpClient, UncachedHttpClient
from jobbsorterer.resolve.nav_config import NavConfig, load_nav_config
from jobbsorterer.resolve.nav_details import NavDetailSync
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.sources.nav_feed import NavFeedSource, fetch_public_token
from jobbsorterer.storage.sqlite_repository import SqliteRepository

LOCK_PATH = Path("data/nav_sync.lock")


@dataclass
class NavParts:
    """Everything needed to talk to NAV, sharing one token holder."""

    config: NavConfig
    token: Callable[[], str]
    refresh: Callable[[], str] | None
    feed: NavFeedSource
    details: NavDetailSync


def build_nav(
    settings: Settings,
    http: HttpClient,
    uncached: UncachedHttpClient,
    repo: SqliteRepository,
    cache: TextCache,
    config_path: Path = Path("config/nav.yaml"),
) -> NavParts:
    """Wire the NAV feed source and detail sync."""
    config = load_nav_config(config_path)
    box: list[str] = []

    def public() -> str:
        return fetch_public_token(http)

    if settings.nav_token is not None:
        private = settings.nav_token.get_secret_value()
        token: Callable[[], str] = lambda: private  # noqa: E731
        refresh: Callable[[], str] | None = None  # a rejected private token is an error
    else:

        def token() -> str:
            if not box:
                box.append(public())
            return box[0]

        def refresh() -> str:
            box[:] = [public()]
            return box[0]

    feed = NavFeedSource(
        http,
        repo,
        token,
        lookback_days=settings.nav_index_lookback_days,
        max_pages=40,
        municipalities=config.municipality_set,
        refresh_token=refresh,
    )
    details = NavDetailSync(repo, uncached, token, cache, refresh_token=refresh)
    return NavParts(config, token, refresh, feed, details)


@contextmanager
def nav_lock(path: Path = LOCK_PATH) -> Iterator[bool]:
    """Try to take the NAV sync lock; yields False if another process (e.g. the one-off
    ``make nav-sync``) holds it, so the daily job leaves the NAV work to that process."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
