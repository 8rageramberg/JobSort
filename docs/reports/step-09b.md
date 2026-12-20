## Step 9b: NAV source and store | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- One-off NAV sync (`make nav-sync`) not yet run: the user approved running it in the background; it starts after this commit is pushed. Until it has run, the category list and any gate numbers on real data are missing.
- IT/data occupation filter is deliberately OFF (`occupation_allow: []`) until the user has seen the real category counts and approved.

Gate: not met yet, needs the sync. Evidence so far: `make check` green, 318 tests (12 new in `tests/unit/test_nav_store.py`).
Done:
- NAV feed: ETag/If-None-Match, If-Modified-Since (RFC 1123) on first run, public-token refresh once on 401 (none for the private token), coarse Oslo + Akershus filter before any detail call; inactive/masked ads deleted regardless of area.
- Detail sync (`resolve/nav_details.py`): resumable, newest first, time budget, breaker after 5 failures, 404/inactive deleted, whitelisted fields only, text in the 30-day cache; `contactList` never read.
- Migration 5, repository methods, `config/nav.yaml`, file lock, `make nav-sync`, `make nav-categories`.
- Wired into the daily run (budget 600 s/day), index lookback 60 days.
- `config/filters.yaml` locations widened to Oslo + all Akershus (affects FINN postings too, as decided).
Decisions: ADR-0007 (supersedes ADR-0006; ADR-0002 marked superseded).
Deviations from plan: none.
Tests: green; new coverage: sync budget/resume/breaker/deletion, no contact data in DB/cache/logs, token retry rules, ETag/304, coarse filter without detail calls, config, migration, lock. Justified test edits: `test_nav_feed.py` helper `source()` typing only (explicit `max_pages` instead of `**kw`), no assertion changed.
Limit usage: 0
Risks found: public token is experimental and revocable; first sync is ~1,400-1,800 requests.
Next step needs: let the sync finish, review `make nav-categories`, approve the allow-list. Do not start 9c until the report is accepted.
