## Step 4: NAV source | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- none

Gate: met. Real feed: `uv run python scripts/nav_smoke.py` read one page (677 active, 323 inactive/masked, 1000 items), stored it twice into a throwaway DB with no duplicates. Offline: `tests/unit/test_nav_feed.py` (11 tests, recorded pages in `tests/fixtures/nav/`), 69 tests green, `make check` green.
Done:
- `NavFeedSource` (`src/jobbsorterer/sources/nav_feed.py`): bearer token, `If-Modified-Since` start (3-day lookback), pagination via `next_url`, cursor persisted in SQLite, per-run page cap
- Inactive removal: INACTIVE and masked (title/employer stripped) entries are reported in `SourceBatch.inactive_ids`; `SqliteRepository.remove_inactive` deletes them
- Contact info never stored: the source never requests the per-ad detail endpoint (test enforces)
- Token never leaks: `PolicyHttpClient` errors no longer chain the original exception (found when a bad header printed the Authorization value); test added
- Migration 2 (`source_id`, `cursors`); `PostingRef.source_id`; `Source.fetch_new()` now returns `SourceBatch`; schemas re-exported
Decisions: no new ADR. Used NAV's documented public experiment token for development (no signup, no personal data sent).
Deviations from plan: none. No new dependencies.
Tests: green; 69 total, 17 new
Limit usage: 0 claude -p calls (3 real HTTP requests to nav.no via the guard)
Risks found:
- The public token is documented "for experiments" and "rotates at irregular intervals / may be revoked". A daily automated run (step 7) should use a private token. NAV issues those by email, with contact details and agreement to the terms.
- Dedupe by title+company(+deadline) merges recruiter reposts (good, saves tokens) but also the same ad posted for different locations (about 17 of 955 in the sample). Revisit when deadlines are known (step 6/7).
- NAV terms require inactive ads to be removed immediately: the pipeline (step 7) must call `remove_inactive` on every run.
- Feed items carry no deadline or description; both need the per-ad endpoint, to be fetched for postings that pass the pre-filter (the 30-day text cache rule applies).
Next step needs: the user's decision on the NAV private token (email NAV, user's own contact details and consent to terms; Claude will not send it). Step 5 (Pre-filter) can start without it.
