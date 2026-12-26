# Changelog

## Unreleased
- Quiet days: no FINN alert today is no longer a failure. Before 12:00 the run waits silently (status `waiting`, next trigger checks again); after 12:00 one calm note and the day ends. A real alert only if no FINN alert arrived in the whole 2-day window. Tests `test_no_alert_since_three_sends_alert` and `test_alert_at_two_fifty_nine_does_not_count` rewritten for the new rule (they encoded the old one).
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
