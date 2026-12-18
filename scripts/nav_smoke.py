"""Manual smoke run against the real NAV feed (one page, throwaway database).

Not part of `make check` (no network in tests). Run: `uv run python scripts/nav_smoke.py`.
Uses JOBBSORTERER_NAV_TOKEN if set, otherwise NAV's documented public experiment token.
"""

import tempfile
from pathlib import Path

from jobbsorterer.config import Settings
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent
from jobbsorterer.sources.nav_feed import NavFeedSource, fetch_public_token
from jobbsorterer.storage.sqlite_repository import SqliteRepository


def main() -> None:
    settings = Settings()
    http = PolicyHttpClient(build_user_agent(settings.contact))
    private = settings.nav_token
    token = private.get_secret_value() if private else fetch_public_token(http)
    with tempfile.TemporaryDirectory() as tmp:
        repo = SqliteRepository(Path(tmp) / "smoke.db")
        batch = NavFeedSource(http, repo, lambda: token, lookback_days=1, max_pages=1).fetch_new()
        print(f"active postings: {len(batch.new)}, inactive/masked: {len(batch.inactive_ids)}")
        for ref in batch.new[:3]:
            print(f"  {ref.title} | {ref.company} | {ref.location}")
        repo.start_run()
        for ref in batch.new:
            repo.save(ref, None, None)
        repo.finish_run("ok")
        repo.start_run()
        for ref in batch.new:
            repo.save(ref, None, None)
        repo.finish_run("ok")
        print(f"stored after two identical runs: {repo.count_postings()} (dupes collapsed)")
        print(f"removed inactive: {repo.remove_inactive('nav', batch.inactive_ids)}")


if __name__ == "__main__":
    main()
