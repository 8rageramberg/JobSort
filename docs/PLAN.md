# Jobbsorterer: project plan

As of 2026-12-18. Source of truth for agents; keep in sync with `docs/STATUS.md`.

## 1. Summary
A daily job sorter that scores job postings against the user's profile, so the user reviews a ranked list instead of reading every ad.
- Cost: nothing beyond the user's Claude subscription. All fetching is plain Python with no paid search APIs; Claude Code (`claude -p`) scores the day's cleaned postings in one call on the user's Mac.
- FINN is used only through the email alert the user already receives, so the whole system can be described openly in a job interview.
- Biggest uncertainty: coverage, i.e. how many FINN postings also exist at NAV or on the employer's own site. Measured in step 9.

| Strengths | Weaknesses |
|---|---|
| Lawful, explainable data flow, enforced in code | FINN-only postings ("Enkel søknad") are never automated |
| Near-zero running cost; deterministic fetching | Email formats and career sites can change without notice |
| Learns from feedback, traceable per prompt version | LLM scores can be confidently wrong; needs an eval set |
| Strong portfolio project: full pipeline, eval, CI | Needs documentation discipline to keep agents on track |

## 2. Free data collection, no search API
Find each posting by trying free sources in a fixed order; only unresolved ones reach the user as a link.
1. **NAV feed** (free, public or private token). Fuzzy match on title + company with `rapidfuzz` against a local copy. Gives full text.
2. **Company registry in the repo** (`config/companies.yaml`): company -> applicant tracking system (ATS) + slug. Fetch postings from the ATS's public page or API (Greenhouse and Lever have public job APIs; Teamtailor, Recruitee, Jobylon, Webcruiter, Easycruit to be verified in step 9).
3. **Discovery for new companies**: company name -> Enhetsregisteret (data.brreg.no, open API, no key) -> homepage -> look for career page links or known ATS domains. Result is saved to `companies.yaml`, so each company is looked up once.
4. **Fetch and clean**: `httpx` + `trafilatura` gives clean text for free. Playwright only as plan B for JavaScript-only pages.
5. **Not found** -> link in the digest marked "manual". The user opens it.

Fetch rules: check `robots.txt` per domain (`urllib.robotparser`), max 1 request per 3 seconds per domain, own User-Agent with contact email, cache with ETag.
A paid search API is plan C, only if coverage in step 9 is too low, with a hard monthly cap in code.

## 3. Architecture, data flow and data rules
All network traffic goes through one class, `PolicyHttpClient`, which enforces the rules in code. Everything else sits behind interfaces (`typing.Protocol`), wired together by one orchestrator (`pipeline.py`).

Flow: FINN alert (email only) + NAV feed -> resolver chain -> extractor -> pre-filter (0 tokens) -> Claude scores -> SQLite (derived data only) -> digest + iPhone gate -> user feedback -> weekly preference memo -> back into scoring.

| Interface | Implementations | Responsibility |
|---|---|---|
| `Source` | `NavFeedSource`, `FinnEmailSource` | Deliver new posting references (`PostingRef`) |
| `Resolver` | `NavMatchResolver` -> `RegistryResolver` -> `DiscoveryResolver` -> `ManualResolver` | Find full text; chain, first hit wins |
| `HttpClient` | `PolicyHttpClient` | Only way out to the network: denylist, robots.txt, pacing, cache |
| `Extractor` | `TrafilaturaExtractor`, `SectionExtractor` | HTML -> clean text -> requirements section only |
| `PreFilter` | `RuleFilter` (rules in YAML) | Drop the obviously irrelevant without tokens |
| `Scorer` | `ClaudeCodeScorer` (default, subscription), `ApiScorer` (plan B) | Score vs profile, structured JSON, all of today's postings in one call |
| `Enricher` | `CommuteEnricher` (Entur) | Travel time from home and planned home (Oslo) |
| `Repository` | `SqliteRepository` | Storage, idempotency, migrations |
| `Publisher` | `DigestEmailPublisher`, `GatePublisher` | Daily digest and JSON for iPhone |
| `FeedbackStore` | `SqliteFeedbackStore` | Thumbs up/down and reason |

Data rules (enforced in code, tested in CI):
- **FINN**: email alert only. `PolicyHttpClient` refuses all requests to `*.finn.no`; links in the email are never followed. A test fails if any code tries.
- **NAV**: inactive postings removed, contact info never stored.
- **Employer sites**: robots.txt respected, max 1 request per 3 s per domain.
- **Storage**: title, company, location, deadline, source URL, assessment, hash. NAV/employer text may be cached locally up to 30 days for re-scoring and eval. FINN text is never stored.
- **iPhone gate**: derived data only (assessment, metadata, link), never posting text.
- **Personal data**: the user's email address and name never enter the repo; fixtures are scrubbed.

## 4. Data model and JSON format
All data are Pydantic models with exported JSON Schema; the same schema serves validation, storage, LLM output and the iPhone API.

| Model | Fields (short) | Note |
|---|---|---|
| `PostingRef` | `source`, `title`, `company`, `location`, `seen_at`, `finn_url?` | From email or NAV. `finn_url` is shown to the user, never fetched |
| `ResolvedPosting` | `ref`, `text_url`, `resolver`, `match_confidence`, `text_hash` | `text_url` is never a FINN address |
| `CleanPosting` | `requirements`, `about`, `deadline?`, `salary_text?`, `language` | What the LLM sees |
| `Assessment` | `score`, `category`, `match`, `gaps`, `salary`, `deadline`, `prompt_version`, `model` | LLM output, validated against schema |
| `Commute` | `from_home_min`, `from_oslo_min` | From Entur |
| `Feedback` | `posting_id`, `vote` (+1/-1), `tags[]`, `note?` | From digest or iPhone |

LLM input is compact JSON, e.g.:
```json
[{"id":"a1","t":"Junior ML Engineer","c":"Company AS","loc":"Oslo","req":"MSc in ...; Python; experience with ...","dl":"2027-01-15"}]
```
Output, one item per posting:
```json
[{"id":"a1","score":7,"cat":"llm","match":"Strong on Python and LLM evaluation.","gaps":["2 years experience"],"sal":null,"senior_risk":false}]
```

## 5. Feedback loop and learning
No fine-tuning: feedback becomes a short preference memo and a few examples in the prompt, versioned in git.
1. **Collect**: every posting in the digest has thumbs up/down and optional tags (`too_senior`, `wrong_location`, `boring_domain`, `exciting`, `salary_ok`). Stored as `Feedback`.
2. **Distil (weekly)**: one extra `claude -p` call reads last week's feedback (compact) and the previous memo, writes a new memo of max 150 words to `prompts/preferences/YYYY-Www.md`, committed. The git diff shows what was learned.
3. **Use**: the memo goes into the system prompt, plus 4 short examples (2 liked, 2 disliked) from recent weeks.
4. **Suggest rules**: when several rejections share a pattern (e.g. "Senior" in title), the system proposes a change to `config/filters.yaml` as a pull request. The user approves; hard rules never change by themselves.
5. **Measure**: the user's votes form an eval set. Metrics: share of liked postings in the top 10 (precision@10) and agreement between score >= 7 and thumbs up. A new memo or prompt is only adopted if the metric does not drop.
Plan B if the memo is unstable: local embedding model (`sentence-transformers`, free) giving similarity to previously liked postings as an extra signal.

## 6. Step-by-step plan with gates
Start at step 0 and never move on before the step's gate is met. NAV is parked (ADR-0002), so FINN email (step 7) is the first live source and the daily run is step 8. Until step 9 finds the full posting text, scoring in the daily run uses only email metadata (title, company, location) and says so in the digest. Steps 10-12 make it smart and mobile.

| Step | Deliverable | Gate: must be met before next step | Plan B |
|---|---|---|---|
| 0. Setup | Repo with `uv`, `ruff`, `mypy --strict`, `pytest`, pre-commit, GitHub Actions CI, `CLAUDE.md`, `docs/` (ADR, STATUS, RUNBOOK, CHANGELOG, reports), ADR-0001 scope and data rules, `.env.example`, env check (`scripts/check_env.py`), `make doctor` | CI green; `make check` runs everything locally and fails if `ANTHROPIC_API_KEY` is set; `make doctor` gets "OK" from `claude -p` | - |
| 1. Domain | Pydantic models, interfaces (`Protocol`), config via `.env`, structured logging | JSON Schema exported to `schemas/`; validation tests green | - |
| 2. Network guard | `PolicyHttpClient`: denylist, robots.txt, pacing, cache, retries with backoff | Test proves `finn.no` is refused; no other module uses `httpx` directly | - |
| 3. Storage | `SqliteRepository`, versioned migrations, run log | Two consecutive runs produce no duplicates | JSONL files |
| 4. NAV source (parked, ADR-0002) | Token, pagination, cursor, inactive removal, recordings for tests | Runs against real feed locally; tests run offline | Private token from NAV |
| 5. Pre-filter | `config/filters.yaml`, at least 20 table-driven edge cases | Report shows what is dropped and why | - |
| 6. Scoring v1 | Versioned prompts, `ClaudeCodeScorer` (`claude -p`, all of today's postings in one call, JSON validated against schema, one retry on invalid output), cap on postings per call, experience cap (section 8), 30 hand-labelled postings | Agreement with the user's own labels (`by: user`) measured: within +-2 of label >= 80 %, top-5 overlap >= 3 (details in `tests/golden/README.md`); `claude -p` usage per run logged | `ApiScorer` (Haiku + batch) |
| 7. FINN email | Dedicated Gmail, Gmail API read-only, label, parser with real (scrubbed) emails as recordings | 10 of 10 sample emails parsed; no links followed | IMAP with app password |
| 8. Daily run | Digest by email, launchd on Mac every morning, health check (incl. "not logged in to Claude Code") | 3 successful days in a row | Job runs when the Mac wakes |
| 9. Find the posting | Chain NAV match -> registry -> Brreg discovery -> manual; 2-week measurement | Coverage numbers in an ADR; mismatch rate below user's threshold on a hand-checked sample | FINN permission, or search API with cap |
| 10. Feedback | Votes, weekly preference memo, eval harness, `make golden-promote` (golden set grows from rated postings, `tests/golden/README.md`) | precision@10 measured before and after | Embedding similarity |
| 11. Enrichment | Entur travel time (2 origins), salary and deadline | Travel time for 10 known addresses matches the Entur app | Straight-line distance |
| 12. iPhone gate | Read API for today's list + write API for votes | iPhone app fetches the list and sends one vote | FastAPI + Tailscale |
| 13. Optional | FINN source behind a flag, only after written permission | Permission archived in `docs/` | - |

## 7. Testing, CI and fail-safes
CI runs on every push and blocks anything that breaks the rules, with no network and no LLM usage. Real LLM and source calls only happen in a separate, manual job.

| Layer | What | When |
|---|---|---|
| Lint and types | `ruff`, `mypy --strict` | Every push |
| Unit tests | Pure logic: filter, matching, parsing, schema | Every push |
| Contract tests | Parsers against stored recordings (`tests/fixtures/`: NAV JSON, emails, career pages) | Every push |
| Policy tests | `finn.no` refused; robots.txt respected; no `httpx` import outside the guard; gate leaks no posting text; no personal data in tracked files | Every push |
| LLM tests | Schema, limit guard and error handling with a fake client | Every push |
| Prompt eval | Golden set against the real model; blocks a prompt version with worse agreement | Manual, via `claude -p` on the subscription |
| Smoke test | Full chain against real sources, 5 postings | After deploy |

Fail-safes:
- **Limit guard**: cap on postings and characters per daily call. If the subscription limit is hit, the digest is sent without scores and with a clear warning; scoring runs the next day.
- **Circuit breaker per source**: 3 failures in a row disable that source for the day; others continue.
- **Health check**: 0 postings from a source that usually has hits, or parse rate below 80 %, triggers an alert. Most common sign that an email format or page changed.
- **Idempotency**: every run has an ID; the same posting is never scored twice (hash of title, company, deadline).
- **Dead-letter queue**: failed postings stored with reason and retried next day, max 3 times.
- **Last good digest**: if the whole run fails, yesterday's digest is sent marked "stale" with the error.

## 8. Prompt structure and token economy
Scoring runs on the Claude subscription via `claude -p`, once a day with all of today's postings in one call. It costs no money but counts toward the same limits as the user's other Claude use, so every token saved is limit saved.

Fixed structure of the scoring prompt (stored in `prompts/score/vNNN.md`; version logged on every `Assessment`):
1. **System (fixed file, sent with the call)**: role in one sentence, rubric (what 1, 5 and 9 mean), hard rules (location, seniority), profile (max 200 words), preference memo (max 150 words).
2. **Examples**: 4 short examples with ground truth from the user's feedback.
3. **Postings, all in one call**: compact JSON (section 4), requirements section only.
4. **Output**: one JSON list (`--output-format json`), validated against the schema in Python. Invalid output gets one retry, then an error note in the digest.

Scoring rules set by the user (go into the rubric in step 6, tested with the fake client):
- **Experience cap**: if the posting requires any professional experience (1-2 years, or "relevant experience" stated as a requirement), the score is at most 5/10 ("mid fit at best"), however well everything else matches.
- Experience listed as preferred ("er en fordel", "ønskelig", "nice to have") does not trigger the cap. Neither does a posting that accepts a master's degree instead of experience.
- The cap and its reason are shown in the `match` text.
- The pre-filter (step 5) already drops 3+ years; this cap covers what passes it. Junior/graduate/trainee/nyutdannet postings always reach the scorer.

Token rules:
- Pre-filter in Python before the LLM; target: under a third of postings reach the model.
- Send only the requirements section ("who we are looking for", qualifications), not the whole ad.
- All of today's postings in one call, so Claude Code's fixed start-up cost is paid once. Run the call with no tools, so the agent does not start reading files or fetching pages.
- Short field names in input and output; `match` max 2 sentences, `gaps` max 3 items.
- Uncertain matches are decided in the same daily call; the preference memo is one extra call per week. Choose a lighter model with `--model` where it is good enough.
- No agent fetches pages. All fetching and cleaning happens in Python.

## 9. iPhone gate (API)
A fixed API contract (`/v1`) that does not change even if the backend does. Plan A needs no server and is free.
- `GET /v1/postings?since=<date>&min_score=<n>` -> list of title, company, location, score, match, gaps, deadline, travel time, link
- `POST /v1/feedback` -> `{posting_id, vote, tags}`

| Variant | Read | Write (votes) | Cost | Downside |
|---|---|---|---|---|
| A: GitHub as backend | Daily job on the Mac pushes `gate/v1/postings.json` to a private repo; app reads via GitHub API with read token | App sends `repository_dispatch`; an Action stores the vote in `feedback/` | Free | Votes arrive with a few minutes' delay |
| B: FastAPI on Mac | Local API over SQLite, reached from iPhone via Tailscale | Direct | Free | Mac must be on |
| C: Small cloud service | E.g. Cloudflare Worker with storage | Direct | Free tier to be verified | One more service to maintain |

Any variant: least-privilege token, no posting text in the gate, and a contract test in CI that `postings.json` validates against the schema.

## 10. Documentation and decision log
Four files let the user explain what was done and why a year from now: `STATUS.md` (now), ADRs (decisions), `RUNBOOK.md` (when something fails), `CHANGELOG.md` (what was delivered).

```text
jobbsorterer/
  CLAUDE.md               rules for agents
  Makefile                check, test, eval, doctor, run
  pyproject.toml
  config/                 filters.yaml, profile.md, companies.yaml
  prompts/                score/vNNN.md, preferences/YYYY-Www.md
  schemas/                exported JSON Schema
  src/jobbsorterer/
    domain/               models and interfaces
    sources/  resolvers/  http/  extract/  filter/
    scoring/  enrich/  storage/  publish/  feedback/
    pipeline.py           orchestrator
  tests/
    unit/  contract/  policy/  fixtures/  golden/
  docs/
    PLAN.md  STATUS.md  RUNBOOK.md  CHANGELOG.md
    adr/0001-scope-and-data-rules.md
    reports/step-NN.md    agent reports, verbatim
```
- **ADR** for every decision that is expensive to change: source, storage, gate hosting, model choice, data rules. Template: context, decision, alternatives considered, consequences, status.
- **Docstrings** on all interfaces and public classes: what, why, which errors can occur.
- **Reports** from every step are saved in `docs/reports/`, so history does not live only in chats.
- **After steps 9 and 12**: a short strengths/weaknesses review is added to `docs/STATUS.md`.

## 11. Risks, plan B and open questions
Biggest risk: low coverage of FINN postings outside FINN; second: the email format changes. Both are caught by the health check.

| Risk | Signal | Plan B |
|---|---|---|
| Low coverage (many postings only on FINN) | "manual" share above 50 % after 2 weeks | Ask FINN for written permission; otherwise search API with hard cap |
| FINN changes email format | Parse rate below 80 % | Parser fallback to LLM extraction of title/company from the email (few tokens) |
| NAV token rotates or feed changes | Circuit breaker trips | Private token from NAV; versioned client |
| Career page needs JavaScript or blocks | Empty text or 403 | Playwright; otherwise "manual" |
| robots.txt disallows | Guard refuses | Source dropped for that domain, no workaround |
| Mismatch (scores the wrong posting) | User votes down with `wrong_posting` | Higher threshold; LLM check of the match |
| Subscription limit hit | `claude -p` rejects the call | Stricter pre-filter; plan B: `ApiScorer` |
| Agents drift from the plan | Report without gate evidence | Reject the step; redo with `CLAUDE.md` as first context |

Open questions (settle in steps 0-1):
- [ ] Which fields does the FINN email actually contain? Needs one real example.
- [ ] Is the Mac on in the morning, or is running when it wakes good enough?
- [ ] Will FINN answer a permission request (only relevant if coverage is low)?
- [ ] What agreement with the user's labels is "good enough" in step 6?
