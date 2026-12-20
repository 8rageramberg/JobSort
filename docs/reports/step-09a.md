## Step 9a: NAV resolver, extractor, resolutions, wiring | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- Step 9 gate not met: needs the 2-week measurement, the hand-checked sample and the coverage ADR (planned ADR-0007). Only 9a of 9a-9c is built (no registry, Brreg or careers-page resolver yet).
- Retry of unresolved ads on later runs is not built: a posting is saved once it is scored, so a later-appearing ad is not picked up. Deferred until the measurement shows how often ads appear late.
- `trafilatura` not added yet (nothing in 9a needs it; it arrives with the careers-page resolver in 9c). `rapidfuzz` was added (approved).
- Not yet seen in the scheduled daily run: today's run had already succeeded, so the first run with the resolver (and the 45-day NAV index fill, about 1.5 minutes of paced requests) is tomorrow's.
- The private NAV token is still not requested (user decision pending; the user sends the email).

Gate: not met (step-level). 9a evidence: `make check` green, 306 tests; real check `scripts/resolve_smoke.py` on 2026-12-20: NAV index 5,625 active ads (8,558 inactive dropped), 31 FINN postings from the last 2 days, 0 found, 0 ambiguous. 9 of the 31 are from employers that do have ads at NAV (Sporveien, Tolletaten, Skatteetaten, UiO, Etterretningstjenesten, Politiets IT-enhet, DFØ); none of their specific ads is at NAV (best title similarity 0.2-0.5; the closest headline pair, 0.80, was development vs technical support at the police, correctly not matched). The other 22 employers are not at NAV at all.
Done:
- NAV as a lookup index: `nav_ads` table (no text), refreshed from the feed each run; inactive ads removed at once together with their resolutions and cached text.
- `NavDetailResolver`: strict company gate (0.90) then title similarity (0.85), FINN headline as secondary evidence (near-exact only); one detail request per confident match, whitelist parsing, contact list never read, raw response never cached (`PolicyHttpClient.get_uncached`).
- Extractor (`resolve/extract.py`): NAV sections and heading-based pages to requirements + intro; `TextCache` (30 days, purge); `ResolverChain` (first found wins, per-run circuit breaker after 3 failures, 10-minute budget); `resolutions` table and `resolution_counts()` for the measurement.
- Daily run wiring: resolved text goes to the pre-filter (years, seniority) and the scorer; push and digest mark "title only" when a report mixes both kinds, digest shows the ad link and an updated bottom note.
- Matching rule found by a test: a title that is another title plus extra words ("Prosjektleder" / "Prosjektleder IT", "Senior X" / "X") can never be accepted automatically; at most ambiguous.
Decisions: [ADR-0006](../adr/0006-nav-as-resolver-detail-endpoint.md) (amends ADR-0002).
Deviations from plan: retry deferred (above); the user-agent question (contact address) was answered by leaving it empty, the default.
Tests: green, 306 passed (56 new: matching table, extraction, NAV parsing with a synthetic fixture holding fake contact data, resolver, cache, chain, breaker, removal of inactive ads, "nothing with contact data or text reaches the database", `get_uncached` bypasses cache and respects robots.txt and the finn.no denylist, pipeline wiring, notification markers). No existing test changed apart from fake helpers in `tests/unit/test_pipeline.py` (`FakeRepo`, `FakeSource`) in the previous commit.
Limit usage: 0 `claude -p` calls (about 130 NAV requests through the guard, paced).
Risks found: NAV coverage for these FINN searches looks close to zero (the postings are mostly private IT companies and public-sector ads that are not at NAV), so resolvers 2-4 carry the step; the public NAV token is experimental; one first-time index fill adds about 1.5 minutes to a run; NAV titles are a mix of job titles and headlines, so matching on titles alone would miss some true matches (headline evidence added).
Next step needs: a decision on emailing NAV for a private token (user sends it); otherwise only time (tomorrow's run shows the index fill and resolver in the log). Not proposing the next sub-step while this one is PARTIAL.
