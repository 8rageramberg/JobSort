"""One-off / resumable NAV sync: refresh the feed index, then fetch all pending ad details.

No time budget (paced at 1 request / 3 s per host, so ~70-90 min the first time). Safe to stop
with Ctrl-C and run again; it resumes. Holds data/nav_sync.lock so the daily job leaves NAV
alone meanwhile. Prints counts only. Run: `make nav-sync`.
"""

import sys

from jobbsorterer.config import Settings
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent
from jobbsorterer.logging_setup import configure_logging
from jobbsorterer.resolve.chain import refresh_nav_index
from jobbsorterer.resolve.nav_details import SyncStats
from jobbsorterer.resolve.nav_wiring import build_nav, nav_lock
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.storage.sqlite_repository import SqliteRepository


def main() -> int:
    configure_logging()
    s = Settings()
    http = PolicyHttpClient(build_user_agent(s.contact))
    repo = SqliteRepository(s.db_path)
    cache = TextCache(s.text_cache_dir)
    nav = build_nav(s, http, http, repo, cache)
    with nav_lock() as free:
        if not free:
            print("Another NAV sync is already running.")
            return 1
        # Walk the whole feed first: ads that closed later in the feed are removed before any
        # detail request, so no request is wasted on them.
        while True:
            batch = refresh_nav_index(nav.feed, repo, cache)
            print(f"feed pass ({len(batch.inactive_ids)} inactive removed): {repo.nav_counts()}",
                  flush=True)  # fmt: skip
            if nav.feed.caught_up:
                break

        def show(st: SyncStats) -> None:
            print(f"  fetched {st.fetched}, removed {st.removed}, failed {st.failed}, "
                  f"remaining {st.remaining}", flush=True)  # fmt: skip

        stats = nav.details.run(progress=show)
    print(f"done: {stats.stopped}; fetched {stats.fetched}, removed {stats.removed}, "
          f"failed {stats.failed}, remaining {stats.remaining}")  # fmt: skip
    return 0 if stats.remaining == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
