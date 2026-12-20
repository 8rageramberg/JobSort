"""Manual check of resolver 1 (NAV) against the real feed. Throwaway database and cache.

Fills the NAV index, resolves the postings from your recent FINN alerts, and prints the
matches (FINN title/company next to the NAV ad's) with the confidence. No ad text is printed
and nothing is kept: the temp folder is deleted at the end.
Run: `uv run python scripts/resolve_smoke.py`.
"""

import tempfile
from pathlib import Path

from jobbsorterer.config import Settings
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent
from jobbsorterer.resolve.chain import ResolverChain, refresh_nav_index
from jobbsorterer.resolve.matching import Candidate, decide
from jobbsorterer.resolve.nav_detail import NavDetailResolver
from jobbsorterer.resolve.text_cache import TextCache
from jobbsorterer.sources.finn_email import FinnEmailSource
from jobbsorterer.sources.nav_feed import NavFeedSource, fetch_public_token
from jobbsorterer.storage.sqlite_repository import SqliteRepository


def main() -> None:
    s = Settings()
    user = s.user_email.get_secret_value() if s.user_email else None
    pw = s.gmail_app_password.get_secret_value() if s.gmail_app_password else None
    refs = FinnEmailSource(user, pw, since_days=s.finn_lookback_days).fetch_new().new
    http = PolicyHttpClient(build_user_agent(s.contact))
    token = fetch_public_token(http)
    with tempfile.TemporaryDirectory() as tmp:
        repo = SqliteRepository(Path(tmp) / "smoke.db")
        repo.start_run()
        cache = TextCache(Path(tmp) / "text")
        source = NavFeedSource(http, repo, lambda: token, lookback_days=s.nav_index_lookback_days,
                               max_pages=30)  # fmt: skip
        batch = refresh_nav_index(source, repo, cache)
        ads = repo.nav_ads()
        print(f"NAV index: {len(ads)} active ads ({len(batch.inactive_ids)} inactive dropped)")
        index = [Candidate(a, t, e, m) for a, t, e, m in ads]
        chain = ResolverChain([NavDetailResolver(lambda: index, http, lambda: token)], repo, cache)
        found = 0
        for ref in refs:
            d = decide(ref.title, ref.company, ref.location, index, ref.headline)
            got = chain.resolve(ref)
            found += got is not None
            if d.status != "none":
                nav = d.candidate
                tag = "FOUND" if got else d.status.upper()
                nav_text = f"{nav.title} @ {nav.company}" if nav else "-"
                finn_text = f"{ref.title} @ {ref.company}"
                print(f"{tag:9} {d.confidence:.2f} | FINN: {finn_text} | NAV: {nav_text}")
        print(f"\nFINN postings: {len(refs)}, found in NAV: {found}")
        print("resolutions:", repo.resolution_counts())
        texts = [p.read_text() for p in (Path(tmp) / "text").glob("*.json")]
        print(f"cached texts: {len(texts)} (deleted with the temp folder)")


if __name__ == "__main__":
    main()
