# Step 9 plan: find the real posting

Status: PROPOSED, waiting for the user's approval. Nothing is built.
Gate (PLAN.md): coverage numbers in an ADR; mismatch rate below the user's threshold on a hand-checked sample after a 2-week measurement.

## 0. Why
Today scoring sees only the FINN email metadata (job title, company, location). Step 9 finds the full ad elsewhere so the scorer and pre-filter see requirements text (experience years, "krav", deadline). FINN is never fetched; the link to the found ad is shown next to the FINN link.

Input: `PostingRef` (job title, headline, company, location). Output: `ResolvedPosting` (text_url, resolver, match_confidence, text_hash) plus `CleanPosting` (requirements, about, deadline). Unfound = "manual": scored on metadata only and marked "(title only)" in digest and push.

## 1. NAV first (resolver 1)
Why it was parked (ADR-0002): daily automated use needs a private token from NAV (email with the user's contact details and consent to NAV's terms). The public token (`/api/publicToken`, rotating, documented "for experiments") must not drive scheduled runs, and the user did not want to email NAV then. The code stayed (`NavFeedSource`, cursor, inactive removal).

Two facts that change the picture:
- The feed pages hold only title, employer, municipality and status. The ad text sits at the per-ad endpoint (`/api/v1/feedentry/<uuid>`), which also holds contact lists. Step 4 deliberately never called it. Using NAV as a resolver means calling it for matched ads only. This amends ADR-0002 and needs your OK (ADR-0006): the response is parsed in memory, only title, employer, location, deadline, description and the application URL are kept, the contact list is never read, and the raw response is never cached or written to disk (new `use_cache=False` option in `PolicyHttpClient.get`).
- NAV is a lookup index here, not a posting source: the daily feed pass fills a local table `nav_ads` (uuid, title, employer, municipality, status, last_seen; no text). Inactive ads are removed from it, from the text cache and from resolutions at once (NAV terms). Using NAV also as a source of new postings (public-sector ads that never reach FINN) is a later option, not part of this step.

Proposal: unpark it as resolver 1 with the public token, one feed pass a day (small: If-Modified-Since + cursor), detail fetches only for matches. Honest limit: that is daily automated use of an experimental token. It works for building and measuring, but it can be revoked, and a circuit breaker turns that into a health alert, not a crash.

Should you email NAV for a private token? Yes, I recommend it now: it is free, approval takes days, and then the measurement runs on a stable footing. You must send it yourself (your name, contact details, consent to their terms); I will not. I can draft the text for you.

Matching against `nav_ads`: see section 2.

## 2. The rest of the chain and how each matches
Order, stop at the first confident match:

| # | Resolver | How it finds the ad | Matching |
|---|---|---|---|
| 1 | NAV | local `nav_ads` index, then one detail fetch | company gate, then title similarity |
| 2 | Company registry `config/companies.yaml` | company -> ATS + slug; read the ATS's public job list | same, against the list's titles |
| 3 | Discovery (once per company) | company name -> Enhetsregisteret (`data.brreg.no`, open API, no key) -> homepage -> career links or known ATS domains; result saved to `companies.yaml` as `verified: false` | company-name match against Brreg; ambiguous = skip |
| 4 | Careers page | fetch the career/job-list page, find a link whose text matches the job title, fetch that ad | same |
| - | Manual | nothing confident | link only |

ATS support starts with those I expect to have public JSON (Greenhouse, Lever, Recruitee) and is verified against each one's robots.txt and terms before use; Teamtailor, Jobylon, Webcruiter, Easycruit are checked in step 9, not assumed.

Matching and confidence (provisional, tuned on your sample):
- Normalise both sides: lowercase, fold æøå, strip legal suffixes (AS, ASA, SA, NUF, "Norge"), punctuation, stop words ("m/k", "(deltid)").
- Company must match (similarity >= 0.90) or the candidate is rejected; this is a hard gate.
- Title similarity = token-set ratio of job titles (FINN headline as secondary evidence). Accept at >= 0.85 with the company gate passed; municipality equal is a tie-breaker.
- Two candidates within 0.05 of each other, or 0.70-0.85, = "ambiguous", treated as manual (counted separately). A wrong match scores the wrong job, so precision beats recall. No LLM verification (costs limit).
- Confidence = title similarity, stored with the match.

Extraction (`Extractor`): clean text, then find the requirements section by headings (Kvalifikasjoner, Krav, Vi søker, Du har, Requirements, Qualifications), a short "about", deadline if present; capped at the existing per-posting character limit. Unfound structure falls back to the first part of the text.

Retries: an unresolved ad is retried on the next runs within the 2-day lookback (careers pages often lag the FINN ad), up to 3 times.

## 3. What is measured for two weeks
Logged per posting in a `resolutions` table (hash, resolver, status found/ambiguous/manual, confidence, attempts, date; no text) and reported by `scripts/resolution_report.py`:
- share found per resolver, share ambiguous, share manual (risk row in PLAN.md: manual above 50 % = plan B);
- seconds per run (a per-run time budget defers the rest to the next trigger);
- mismatch rate: the script exports about 40 found pairs (FINN title + company next to the matched ad's title + company + link, resolvers mixed) to `data/resolution_sample.yaml`; you mark `correct: yes/no`. Mismatch = no / total.
- proposed threshold: at most 5 % mismatches on at least 40 pairs. Your call.
Numbers go into ADR-0007 (coverage).

## 4. Data rules per source and how tests cover them
| Source | robots.txt | Pacing | Cache | Notes |
|---|---|---|---|---|
| NAV feed and detail | checked by the guard (an absent robots.txt = allow, RFC 9309) | 1 req / 3 s per host | feed pages: ETag cache; detail: no cache; text kept locally max 30 days | inactive removed at once; contact data never read or stored |
| Brreg | checked | 1 req / 3 s | company facts cached 30 days | open public data, no posting text |
| ATS and careers pages | checked per domain; disallowed = domain dropped, recorded in `companies.yaml`, no workaround | 1 req / 3 s per domain | text max 30 days under `data/cache/text/` | JS-only pages = manual (no Playwright now) |
| finn.no | never | never | never | denylist in the guard |

New tests (all offline with recorded fixtures):
- existing import-isolation test already fails if any new module imports httpx/requests;
- resolvers only talk to the `HttpClient` interface; a career page that links to finn.no is ignored (the guard raises `PolicyViolation`, the resolver treats it as not found and never follows);
- NAV detail fixture with fake contact data: it appears nowhere in the database, cache files or logs;
- robots.txt disallow drops the domain; 30-day text purge works; text files live only under `data/cache/text/`;
- matching table (30+ title/company pairs including look-alikes, suffixes, æøå) with the thresholds above; ambiguity cases;
- digest and push contain no posting text (existing push test extended), only derived data and the link;
- personal-data test unchanged.

## 5. Order of work
- 9a: NAV index, NAV detail resolver, extractor, `resolutions` table, wiring into the daily run, "(title only)" marking.
- 9b: company registry and 1-2 ATS adapters.
- 9c: Brreg discovery and the careers-page resolver.
- Then the 2-week measurement (logging starts with 9a), `resolution_report.py`, your hand-check, ADR-0007.
Each sub-step ends with the usual report; I stop after each for your go-ahead.

## 6. What I need from you
1. Approve this plan (or edit it).
2. Approve the NAV detail-endpoint change (ADR-0006) and unparking NAV as a lookup index on the public token.
3. Decide whether to email NAV for a private token (recommended; you send it).
4. New dependencies (CLAUDE.md: ask first): `trafilatura` (HTML to clean text; free, pure Python) and `rapidfuzz` (fuzzy matching; free). I can avoid `rapidfuzz` by using the standard library's `difflib`, with slightly worse matching and no new dependency; my recommendation is to approve both.
5. Whether the User-Agent may carry a contact address for employer sites (PLAN.md says so; today it carries none and the optional `JOBBSORTERER_CONTACT` is empty). Anonymous is polite but gives site owners no way to reach you.
6. After about a week: label about 40 matched pairs, and set your mismatch threshold.

Money: nothing costs money. A paid search API is plan C only if the manual share stays above 50 % after two weeks, with a hard monthly cap in code, and I will not add one without asking.
Subscription: resolving uses plain Python, no `claude -p` calls. Scoring stays one call per day, with somewhat longer input (requirements text); the existing size caps apply.

## 7. Honest expectations
- Ads that exist only on FINN ("Enkel søknad") can never be found; they stay manual by design.
- NAV mostly covers public-sector and larger employers; many private-company ads will rely on resolvers 2-4, which are the least predictable.
- A realistic first outcome is partial coverage; the measurement exists to find out how partial.
