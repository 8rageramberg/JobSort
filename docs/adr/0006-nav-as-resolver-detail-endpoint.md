# ADR-0006: NAV as resolver 1, including the ad detail endpoint

Status: Superseded by ADR-0007 (was Accepted 2026-12-20, amended ADR-0002)

## Context
ADR-0002 parked NAV as a source because daily automated use calls for a private token. Step 9 needs full ad text to score properly. The NAV feed pages hold only title, employer, municipality and status; the text sits at the per-ad endpoint (`/api/v1/feedentry/<uuid>`), which also holds a contact list. Step 4 never called that endpoint, to be sure no contact data could be stored.

## Decision
- NAV is unparked as a lookup index for FINN postings, not as a source of postings. The daily run refreshes a local table `nav_ads` (uuid, title, employer, municipality, last seen; no text) from the feed, 45 days back on the first run, then from the saved cursor.
- A FINN posting is matched on company (strict gate) and job title (`resolve/matching.py`). Only a confident match triggers one detail request.
- The detail response is parsed in memory with a whitelist (title, description, application deadline, link). The contact list and every other field are never read. The raw response is never cached or written (`PolicyHttpClient.get_uncached`). Only the cleaned requirements text is kept, in `data/cache/text/`, at most 30 days.
- Inactive ads are removed from the index, their resolutions are marked `removed`, and their cached text is deleted at once (NAV terms).
- Token: the private token if `JOBBSORTERER_NAV_TOKEN` is set, otherwise NAV's public experiment token, fetched fresh each run. This is daily automated use of a token documented as experimental and revocable. The user was advised to request a private token by email (the user sends it). A failing NAV call trips a per-run circuit breaker and shows as a warning, never as a crash.

## Alternatives
- Wait for the private token before building (slower, same code).
- Cache the raw detail response (rejected: contact data on disk).
- Use NAV also as a source of postings (later option, not part of step 9).

## Consequences
- Coverage is limited to ads that exist at NAV; FINN-only ads stay manual.
- The public token can be revoked; resolution then falls back to title-only scoring and a warning.
- Tests cover: contact data appears nowhere in the database, cache files or fixtures' derived data; the detail request never touches the cache; inactive ads disappear with their text.
