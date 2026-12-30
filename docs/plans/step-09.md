# Step 9 plan v2: two loops, one output

Status: PROPOSED (replaces the earlier plan), waiting for the user's approval. Nothing of v2 is built.
Gate (PLAN.md): coverage numbers in an ADR; mismatch rate below the user's threshold on a hand-checked sample after a 2-week measurement.

## 0. Idea
- NAV loop: NAV is its own source of postings (Oslo + Akershus, IT/data), scored on full text.
- FINN loop: as today (alert email, scored on metadata).
- They meet in one place: every FINN ref is checked against the local NAV store before scoring. A confident match becomes ONE posting with both links, scored on NAV's full text. No match: scored on metadata, marked "FINN only".
- Careers-page, registry and Brreg resolvers are postponed until after the 2-week measurement. `trafilatura` is therefore not added.

## 1. What already exists (9a) and what changes
| Piece | 9a today | In v2 |
|---|---|---|
| NAV feed reader (`NavFeedSource`) | built in step 4, wired in 9a only as a lookup index (all municipalities, no details) | unparked as a real source; coarse filter before details; 60-day first sync |
| Local NAV store | `nav_ads` (title, employer, municipality; no text) | extended: occupation, link, applicationUrl, deadline, status, details-fetched flag; Oslo + Akershus only |
| Detail fetch | only for a matched FINN ad | for every ad that passes the coarse filter; IT/data filter after; contactList never read, raw response never cached |
| Matching (company gate, title similarity) | in `resolve/matching.py` | kept; used in both directions (FINN to NAV, NAV to existing FINN posting) |
| Text extractor, 30-day text cache, rapidfuzz | built | reused unchanged |
| Resolver chain | NAV only | stays NAV only; renamed in code to "NAV store check" |
| ADR | ADR-0006 (NAV as lookup index) | superseded by ADR-0007 (NAV as source and check); ADR-0002 marked superseded; the coverage ADR becomes ADR-0009 (0008 went to the job-inbox watch) |

## 2. NAV source
Token: `JOBBSORTERER_NAV_TOKEN` if set (private), else the public token fetched fresh each run from `/api/publicToken`; one retry on 401 (a private token that gets 401 is an error and a health alert, not a retry). Never logged (already a rule; test covers the whole run).

Sync:
- First run: 60 days back via `If-Modified-Since` in RFC-1123 format (`Sat, 19 Dec 2026 ...` as already used by `NavFeedSource`; a test pins the format). Later runs continue from the saved `next_url`, with `If-None-Match` carrying the stored ETag; HTTP 304 = no change, nothing to do.
- Needs one model change: `HttpResponse` gets an `etag` field (and 304 is passed through), so the source can store it with the cursor. Schemas regenerated.
- Stops at end of feed (`next_url` null or `next_id` null; I will check both against the live feed). The next daily run continues. No sleep loops; the only waiting is the guard's 3 s pacing per request.

Coarse filter before any detail request (feed fields only): municipality in Oslo or Akershus, case-insensitive. In the live feed (45 days) 1,377 of 5,606 active ads passed this (Oslo 863, Bærum 127, Lillestrøm 86, Lørenskog 71, Asker 56, Nordre Follo 37, Ullensaker 37, Ås 24, Vestby 20, and 9 smaller). The municipality list lives in `config/nav.yaml` (Oslo plus the 19 Akershus municipalities as of 2024: Asker, Aurskog-Høland, Bærum, Eidsvoll, Enebakk, Frogn, Gjerdrum, Hurdal, Lillestrøm, Lørenskog, Nannestad, Nes, Nesodden, Nittedal, Nordre Follo, Rælingen, Ullensaker, Vestby, Ås); the detail's `workLocations.county` double-checks it.

After details: `occupationCategories` must be IT/data-related. I do not know NAV's exact category labels, so the first build step prints the real level-1/level-2 values with counts (public metadata only) and you approve the allow-list in `config/nav.yaml` before it is switched on. Only then: normal pre-filter (seniority, years, location, deadline) and the scorer.

Details are read from `ad_content` with a whitelist (title, jobtitle, description, deadline, link, applicationUrl, employer name, municipality, occupation categories). `contactList` is never read or stored; the raw response is never cached or written (`get_uncached`, from 9a).

Deletion:
- INACTIVE ads are deleted regardless of municipality (store row, resolution, cached text; the posting row keeps only derived data and is marked removed so it is not shown again).
- Actively stopped ads (masked title/employer) are deleted locally and never written over an existing row with empty fields (a test pins this).

## 3. First-sync cost (a real constraint)
About 1,400-1,800 Oslo + Akershus ads in 60 days need a detail request each before the IT filter can apply. At the polite 1 request per 3 s that is roughly 70-90 minutes once. Steady state is about 30 new ads a day, about 90 seconds.
Proposal: a resumable queue ("details pending", newest first) with a per-run budget of 10 minutes for the scheduled job, plus a one-off `make nav-sync` that I run in the background for the first fill so the daily job is never blocked. Faster than 1 request per 3 s is not allowed by the data rules, so I will not offer it.

Scoring the backlog: the first sync will produce a few hundred IT ads from the last 60 days. Proposal: score only ads still active, newest first, at most 100 per day (the existing per-call cap), and say so in the digest ("backlog: N left"). The push counts only postings that are new that day, so day one is not a flood of old ads. Decision for you below.

## 4. FINN to NAV check (before scoring a FINN ref)
- Match on employer + job title with `rapidfuzz`: company must match (>= 0.90, strict), then title similarity >= 0.85 accepts; 0.70-0.85 or two close candidates = ambiguous, treated as "FINN only". A title that is another title plus extra words never auto-accepts.
- Your brief says the HTML job title, not the headline. I use the job title as primary. One deviation to decide: NAV's own `title` is often the ad headline ("Vil du bidra med teknisk support i politiet?") and only the detail's `jobtitle` is a clean job title. So I keep the FINN headline as secondary evidence, but only as a near-exact copy (penalty 0.07), and compare against NAV's `jobtitle` when it is known. Say if you want headline matching switched off.
- Confident match: ONE posting with both links, scored on NAV's full text.
- No match: scored on metadata as today, marked "FINN only" (digest and push).
- Never twice, in either order:
  - FINN ref arrives and the NAV ad is already scored (it was published days earlier): no new scoring and no new push; the FINN link is attached to the existing posting.
  - NAV ad arrives after a FINN-only posting was already scored on metadata: the NAV ad is matched against recent FINN-only postings first; on a match it is attached (no second push). Whether to quietly re-score it on the full text is a decision below.

## 5. Links
| Posting | Links shown |
|---|---|
| NAV (NAV-only) | NAV's ad page (`link`); `applicationUrl` only if `link` is missing; nothing else |
| FINN-only | the FINN link |
| Merged | both |
Digest: one line per link, merged postings show both. Push: ntfy allows at most 3 buttons, so the push shows one button per top item (the NAV link for NAV-only and merged postings, FINN for FINN-only); the digest shows both. Storage change: a `posting_links` table (posting hash, kind nav/finn, url) replaces the single `source_url`.

## 6. Notifications
NAV-only postings join the same ranking in the digest and push ("NAV" or "FINN" or "FINN+NAV" tag per item). Postings already scored are never pushed again.

## 7. Measurement for 2 weeks, then ADR-0009
From the `resolutions` table (no text) via `scripts/resolution_report.py`:
- share of FINN refs matched to NAV (plus ambiguous and FINN only);
- NAV-only postings per day (after the IT filter and pre-filter), details requested per day, run time;
- mismatch rate: the script exports about 40 merged pairs (FINN title + company beside the NAV ad's title + company + link) to `data/resolution_sample.yaml`; you mark `correct: yes/no`. Proposed threshold: at most 5 % mismatches on at least 40 pairs (your call; if fewer than 40 matches exist after two weeks we use all of them and say so).
Honest expectation from today's real check: 0 of 31 FINN postings matched; most of them are private IT firms that do not post at NAV. The NAV loop (NAV-only postings) is where NAV may add the most value.

## 8. Data rules and tests
- NAV terms (arbeidsplassen.nav.no/vilkar-api) accepted by the user for personal use; FINN is never fetched (denylist unchanged).
- New or extended policy tests, offline with fixtures: no `contactList` content in the database, cache files, logs or notifications; inactive ads deleted regardless of municipality; masked ads never overwrite; raw detail response never touches the cache; token never in logs or errors (including a full run with log capture); ETag/304 handling; RFC-1123 header format; 401 retry once (public) and no retry (private); coarse filter runs before any detail request (a fake client asserts zero detail calls for non-Oslo/Akershus ads); matching table; both merge orders; "never pushed twice".
- Existing import-isolation test already forbids httpx outside the guard.

## 9. Order of work (a report after each)
- 9b: NAV source and store (token, sync, ETag, coarse filter, details, category list for your approval, deletion, `make nav-sync`).
- 9c: matching in both directions, `posting_links`, merged postings, "FINN only" marking, links in digest and push.
- Then the 2-week measurement and ADR-0009.

## 10. Decisions I need from you
1. Approve this plan.
2. Municipality list: Oslo + all Akershus, as you said. This is wider than the pre-filter's location rule (`config/filters.yaml`: Oslo, Bærum, Asker, Lillestrøm, Lørenskog, Nordre Follo, Oppegård, Ski, Nittedal, Skedsmo), so ads in e.g. Ullensaker or Ås would be fetched and then dropped. Do you want the pre-filter list widened to match (my recommendation; it also affects FINN postings), or the NAV list narrowed to the pre-filter's?
3. Headline as secondary matching evidence: keep (near-exact only) or off?
4. First-sync backlog: score newest first, at most 100 a day (recommended), or only ads from the last 14 days?
5. NAV ad that arrives after its FINN twin was already scored: attach link only (recommended) or also re-score quietly on the full text?
6. Push shows one button per item (digest shows both links): OK?
7. Run the one-off `make nav-sync` (about 70-90 minutes of paced requests in the background) as soon as 9b is built: OK?
Cost: nothing. No `claude -p` calls for fetching or matching; scoring stays one call a day.
