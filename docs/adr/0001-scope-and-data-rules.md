# ADR-0001: Scope and data rules

Status: Accepted (2026-12-18)

## Context
Jobbsorterer scores job postings against the user's profile so the user reviews a ranked list. FINN is the main source of postings, but automated access to FINN is not permitted without permission. The system must be explainable openly, cost nothing beyond the user's Claude subscription, and keep personal data out of the repo.

## Decision
- **Scope**: daily collection from permitted sources (NAV feed, employer career pages), scoring with Claude, storage of derived data only, delivery as a digest and an iPhone gate.
- **FINN**: used only through the email alert the user already receives. `PolicyHttpClient` refuses all requests to `*.finn.no`; links in alert emails are never followed. FINN posting text is never stored.
- **Network**: all traffic goes through `PolicyHttpClient` (denylist, robots.txt, max 1 request per 3 s per domain, cache). No other module imports `httpx` or `requests`. If robots.txt disallows, the source is dropped for that domain.
- **NAV**: inactive postings are removed; contact information is never stored.
- **Storage**: title, company, location, deadline, source URL, assessment, hash. NAV/employer text may be cached locally for at most 30 days.
- **Gate/API**: derived data only (assessment, metadata, link), never posting text.
- **Personal data**: the user's email address and name never enter the repo; fixtures are scrubbed; a test fails if the address appears in tracked files.
- **Cost**: everything runs on the user's Claude subscription (`claude -p`). `ANTHROPIC_API_KEY` must never be set; `scripts/check_env.py` enforces this.

## Alternatives considered
- Scraping FINN directly: rejected, not permitted and not defensible in an interview.
- Paid search API: plan C only, with a hard monthly cap, if coverage in step 9 is too low.
- Scoring through the Anthropic API: plan B (`ApiScorer`) only on the user's request, with a separate key `JOBBSORTERER_ANTHROPIC_KEY`.

## Consequences
- FINN-only postings are never automated and reach the user as a manual link.
- Coverage depends on how many postings also exist at NAV or employers (measured in step 9).
- Rules are enforced in code and tested in CI, so violations break the build.
