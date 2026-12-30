# Changelog

## Unreleased
- Job-inbox watch (ADR-0008): the daily push/digest says when other mail in the job inbox is worth reading (replies to mail you sent, listed senders, subject words, then one small Claude check). Only a hash of each Message-ID is stored.
- `scripts/rescore_dropped.py`: one-off re-check of postings the old location filter dropped (2026-12-30: 72 checked, 33 scored, digest email only).
- Location filter: FINN gives place names (Fornebu, Lysaker, Sandvika, Kjeller, Drøbak ...), not municipalities; about 40 Oslo/Akershus ads had been dropped as "outside the area". Place names of all Akershus municipalities added.
- One notification a day at most. No new jobs (quiet day or only already-seen ads): no notification, day done. Network/laptop problems and crashes: retried silently by the next hourly trigger, told from the last trigger (21:00) on. Problems that do not pass (IMAP login, FINN format, Claude logged out, no FINN alert for 2 days) are told at once; problems ride in the daily push/digest instead of a separate alert. No runs from 22:00 (laptop opened at night). Tests for the old rules (immediate alerts, 0-new heartbeat, 03:00 alert check, noon quiet note) rewritten or removed; the 03:00 check itself is gone.
- Daily run waits for a stable connection (TCP to Gmail, Claude, ntfy, twice in a row) and retries scoring after a pause.
- Step 9b: NAV source and store: ETag/304 feed, coarse Oslo + Akershus filter before details, resumable detail sync (budget, breaker, lock), categories script, token refresh (public) / none (private), migration 5, filters widened to Oslo + Akershus; ADR-0007.
- Step 9a: NAV resolver (index, detail fetch without caching, whitelist parsing), extractor, text cache, resolver chain, resolutions table, "title only" markers; ADR-0006; `rapidfuzz` added.
- Step 9 plan written (`docs/plans/step-09.md`), awaiting approval. STATUS has an Open items section; `make doctor` prints it first; `finn_parse_all.py` reports the HTML title parse rate.
- Step 8 addendum: Jobbradar push (JSON, buttons, priorities) and sectioned digest; job title parsed from the FINN email HTML (`headline` kept); dedupe also by source id; truncation warnings only for new alerts; rename of user-facing names.
- Step 8 partial: Notifier (ntfy push + SMTP digest), PolicyHttpClient.post with ntfy.sh allowlist, DailyRun with health alerts, launchd template. ADR-0005.
- Step 7 partial: FinnEmailSource (read-only IMAP), parser, truncation detection per search, multi-search dedupe, gate script `finn_parse_all.py`; gate pending 10 alerts. ADR-0004.
- Step 6 done: first eval on 13 postings (prompt v001): 92 % within +-2, top-5 overlap 5/5 on user labels.
- Golden set spec adopted: eval slices, +-2 and top-5 metrics, 30-day text guard, optional role description (ab), promotion plan for step 10.
- Step 6 (partial): prompt v001, ClaudeCodeScorer, runner, experience cap, llm_calls log, eval harness, ADR-0003.
- Step 5: RuleFilter, config/filters.yaml, filter report, 41 edge cases; experience cap rule noted for step 6.
- PLAN.md: steps 7 and 8 swapped (7 FINN email, 8 Daily run) because NAV is parked.
- ADR-0002: NAV source parked, kept ready (no code change).
- Step 4: NavFeedSource (token, cursor, pagination, inactive removal), migration 2, smoke script.
- Step 3: SqliteRepository, versioned migrations, run log.
- Step 2: PolicyHttpClient (denylist, robots.txt, pacing, cache, retries) and http isolation policy test.
- Step 1: domain models, Protocol interfaces, settings, logging, exported JSON Schema, policy tests.
- Step 0: uv project, ruff, mypy --strict, pytest, pre-commit, Makefile, check_env, doctor, CI, docs, ADR-0001.
