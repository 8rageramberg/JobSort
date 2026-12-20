# ADR-0007: NAV as its own source and as a check for FINN postings

Status: Accepted (2026-12-20). Supersedes ADR-0006. Marks ADR-0002 as superseded.

## Context
ADR-0002 parked NAV as a source; ADR-0006 used NAV only as a lookup index to find full text for FINN postings. Measured against real data: 0 of 31 FINN postings had a NAV twin (22 employers are not at NAV, 9 are at NAV with different ads). NAV's main value is therefore as its own source of postings, with the FINN match mainly preventing duplicates.

## Decision
- Two loops, one output: a NAV loop (feed, coarse municipality filter Oslo + Akershus, details, IT/data occupation filter, scoring on full text) and the existing FINN loop. They meet in one place (step 9c): a FINN posting is checked against the local NAV store before scoring.
- Feed: ETag/If-None-Match on the cursor page, If-Modified-Since on first run, 60 days lookback. Ads outside the area are never stored and never get a detail request. Inactive or masked ads are deleted regardless of area.
- Details: `/api/v1/feedentry/<uuid>` through `get_uncached`; only whitelisted fields are read (job title, occupation categories, link, application URL, deadline, cleaned text). `contactList` is never read, stored or logged. Text lives in the 30-day text cache (`nav-<uuid>`); the DB holds metadata only.
- Token: the private `JOBBSORTERER_NAV_TOKEN` when set (a rejection is an error); otherwise the public token, refreshed once on 401.
- The occupation allow-list stays empty (filter off) until the user has seen the real category counts (`make nav-categories`) and approved.
- Detail fetching is resumable and budgeted (`daily_detail_budget_s`); the one-off backfill is `make nav-sync`. A file lock keeps the two from fetching at once.

## Alternatives
- Keep NAV as lookup only (ADR-0006): wastes NAV's own postings.
- Fetch details for all of Norway: ~4x the requests for ads the user cannot use.

## Consequences
- First sync is ~1,400-1,800 paced detail requests (about 70-90 min), then a handful per day.
- Depends on NAV's public experiment token until the private one arrives; a revoked public token stops NAV, not FINN.
- Data rules unchanged: no contact data, no FINN text, 30-day text cache, derived data only outward.
