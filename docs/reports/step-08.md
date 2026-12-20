## Step 8: Daily run | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- Gate "3 successful days in a row" not met: the job is installed and ran once by hand (kickstart); the 07:30 schedule has not run yet. Needed: 3 days of successful scheduled runs (check `data/logs/` and the `runs` table).
- Step 7 gate still pending (10 samples, Tuesday); this step builds on it.
- Not built: "last good digest" fallback marked stale (PLAN section 7), dead-letter retry counter, NAV health check (NAV parked, ADR-0002).

Gate: not met (3 successful days pending). Live evidence 2026-12-19: test push arrived on the phone; launchd job installed (`launchctl print`: state not running, runs 1, last exit code 0); kickstarted run log: `run ok: 60 new, 41 scored, 0 problems, 2 delivered, 0 delivery failures` (digest email + push). DB: run status ok, 1 `claude -p` call for 41 postings (25 s, 4148 output tokens), 2 scored 7+ (max 8). Earlier evidence: 212 tests green (see below); one dry run of the real pipeline against the real mailbox with a fake scorer and fake notifier (nothing sent, throwaway DB): 60 new, 41 kept, 19 dropped by the pre-filter, truncation warnings "30 of 51 listed" and "30 of 67 listed", no problems.
Done:
- `Notifier` interface; `DigestEmailPublisher` + `SmtpMailer` (own module, one allowed recipient `JOBBSORTERER_DIGEST_TO`, anything else refused); `NtfyNotifier` (topic from `.env`, never logged).
- `PolicyHttpClient.post()` with `WRITE_ALLOWLIST = {ntfy.sh}`, https only, no URL in errors.
- `DailyRun` (`pipeline.py`) and `python -m jobbsorterer.run` / `make run`: new postings, pre-filter, one scoring call, notify; scoring uses email metadata only and says so.
- Health alerts (push and email, also with 0 postings): IMAP login failed, alerts unreadable, no FINN alert since 03:00 Oslo time, `claude -p` not logged in (`ScoringAuthError`) or failing. Truncation (`⚠ Utvikling: 30 of 41 listed`) appears in the digest and the push.
- launchd template (07:30, runs on wake) and `make launchd-plist`, which writes the plist and prints the commands; it installs nothing.
Decisions: [ADR-0005](../adr/0005-notifications-ntfy-and-smtp.md).
Deviations from plan: `DigestEmailPublisher` implements the new `Notifier`, not the old `Publisher` protocol (kept for the iPhone gate); a zero-posting day with alerts present still sends a short push as a heartbeat; step 7 report numbering as in PLAN.md.
Tests: green, 214 passed (45 new: POST allowlist and no-leak, push and digest content, recipient refusal, pipeline health cases, policy tests incl. smtplib only in `smtp_mailer.py`, plist without `ANTHROPIC_API_KEY`). No existing test changed.
Limit usage: 1 `claude -p` call (the kickstarted run; 41 postings).
Risks found: FOUND AND FIXED: the first live run logged the full POST URL, including the ntfy topic, to `data/logs/daily.err.log` (httpx logs request URLs at INFO). Fix: httpx/httpcore loggers set to WARNING in `configure_logging`, regression test added, the log file emptied (it was local and gitignored; the topic was never committed). Not re-verified in a scheduled run yet; check the next log for the topic. Also: the push shows job titles and companies on a public service protected only by the topic name; the app password can now also send mail from the job account; a limit-hit or login failure leaves postings unscored for up to 2 days of lookback; two alerts of the same search on one day each produce a warning line.
Test push title is now neutral ("Jobbsorterer test"); "problem" is only used for real health alerts.
Next step needs: nothing for the install (done). Watch the next 3 mornings; put `JOBBSORTERER_DIGEST_TO` and the ntfy topic in `.env` (one-liner in RUNBOOK), then ask me for the live test push; install the launchd job; step 7 gate on Tuesday.


## Step 8 addendum: push and digest format (2026-12-19) | STATUS: DONE (format); step 8 gate still pending

NOT DONE / FAILED:
- Not renamed to "Jobbradar": the Python package `jobbsorterer`, the `JOBBSORTERER_*` env prefix, the launchd label `com.jobbsorterer.daily`, the repo name, CLAUDE.md and older docs/reports. Renaming them touches imports, `.env`, the installed job and your own CLAUDE.md; say so if you want it.
- No live push sent (as asked). Samples below use made-up postings.

Gate: n/a (format change). Evidence: `make check` green, 236 tests (22 new or rewritten for these formats); samples rendered by the real code below.
Done:
- Push (ntfy): JSON publish to the server root, so the topic is in the body and not in a URL; title "Jobbradar · N strong matches" (singular for 1), "Jobbradar · no strong matches today" at low priority for N = 0, high priority if any score >= 9; per item `score  title · company · location` plus a why-line (first sentence, max 8 words); footer "X scored · Y filtered · digest in mail" (the "digest in mail" part only if `JOBBSORTERER_DIGEST_TO` is set); up to 3 "Open <company>" view buttons instead of raw links. Health alerts keep "Jobbradar problem"; the test push is "Jobbradar test".
- Digest: warnings (health problems and truncation) on top only if any; sections Strong (7+) and Maybe (5-6) with score, job title, company, location, deadline if known, two sentences of match text, gaps and link; then one line for the rest; metadata-only note at the bottom. Subject "Jobbradar <date>: N strong matches".
- Job title vs headline: the FINN alert's HTML part has `<h3>headline</h3><p>Company, Job title</p><p>Location</p>`; the text part only has the headline. `PostingRef` now has `title` (job title, falls back to the headline) and `headline`; the parser reads the HTML for titles and the text part for everything else. New scrubbed fixture `tests/fixtures/finn_email/alert_it_alt_final_html.eml` (a real alert, 30 of 30 entries, 28 with a different job title); the raw copy was deleted. Side effect, an improvement: the pre-filter and the scorer now see the job title, so e.g. "Senior Data Platform Engineer" (hidden behind the headline "Data beveger Oslo") is now dropped by the seniority rule (test added).
- Truncation warnings only for alerts first processed in this run: alerts sent before the previous successful run are skipped (`SqliteRepository.last_success_at`).
- Renamed to "Jobbradar": push and digest titles, email sender display name ("Jobbradar <job account>"), User-Agent and robots.txt agent name, README, package docstrings.
Decisions: no new ADR.
Deviations from plan: none beyond the rename scope above.
Tests: green, 236 passed. Existing tests I had to change, all my own from this step and justified by the requested format: the push and digest assertions in `tests/unit/test_notify.py` (old push was plain text with the topic in the URL; now JSON with the topic in the body) and the `FakeRepo` in `tests/unit/test_pipeline.py` (the repository interface gained `last_success_at`). No other test changed. `make schemas` was run for the new `headline` and `problems` fields.
Limit usage: 0
Risks found: `has_seen` now also matches on (source, source_id). Without this, today's 41 stored postings (saved under the old headline titles) would have been scored and pushed again tomorrow, because the dedupe hash includes the title. Postings stored earlier keep their headline as title in the database. The installed launchd job needs no reinstall; it runs the repo code.

### Sample push (made-up postings)
```
title: Jobbradar · 3 strong matches | priority: 3
8  Research Engineer, AI · DNV · Oslo
   LLM eval in research team, open to grads
8  AI Engineer · DNB · Oslo
   GenAI and agents work, but asks for relevant…
7  Data Engineer · Posten Bring AS · Oslo
   Good data platform fit for a graduate profile
⚠ Utvikling: 30 of 41 listed
7 scored · 19 filtered · digest in mail
buttons: ['Open DNV', 'Open DNB', 'Open Posten Bring AS']
```
### Sample digest, text part (made-up postings)
```
=== DIGESTSubject: Jobbradar 2026-12-21: 3 strong matches

Jobbradar 2026-12-21: 3 strong matches

⚠ Utvikling: 30 of 41 listed

STRONG (7+) (3)

8  Research Engineer, AI
   DNV · Oslo · deadline 2027-01-15
   LLM eval in research team, open to grads. Strong overlap with your thesis work.
   Gaps: Production ML
   https://www.finn.no/483000001

8  AI Engineer
   DNB · Oslo
   GenAI and agents work, but asks for relevant experience. Capped at 5/10 would apply if required.
   Gaps: 2+ years experience
   https://www.finn.no/483000002

7  Data Engineer
   Posten Bring AS · Oslo
   Good data platform fit for a graduate profile. Mostly Azure.
   https://www.finn.no/483000003

MAYBE (5-6) (2)

6  Systemutvikler
   Kongsberg Digital · Oslo
   Solid developer role, domain less relevant. Some overlap in Python.
   Gaps: Embedded
   https://www.finn.no/483000004

5  Utvikler
   Acme AS · Oslo
   Generic development role. Little AI content.
   https://www.finn.no/483000005

2 more scored below 5 · 19 filtered

Scores are based on email metadata only (job title, company, location) until the full posting text is available (step 9).
```
### Sample push with no strong matches
```
title: Jobbradar · no strong matches today | priority: 2
2 scored · 19 filtered · digest in mail
```

## Step 8 addendum 2: first scheduled run failed; fixes (2026-12-20)
- What failed: the 07:30 job fired late (the Mac was in a short wake), connected to Gmail, and the connection dropped mid-fetch (`imaplib.IMAP4.abort: socket error: EOF`). My code only handled login errors, so the job crashed with a traceback: no alert, no digest, the run stayed "running", exit code 1.
- Fixes: dropped or unreachable connections are `FinnConnectionError` and are retried 3 times, 30 s apart; any unexpected crash now becomes a health alert and a failed run; a run left "running" is marked "crashed" by the next run; the same problem is alerted at most once a day.
- Schedule: the job now triggers at login and hourly 07:30-21:30; a slot missed during sleep runs once on wake. `skip_reason` makes extra triggers harmless (before 04:00 Oslo, or already succeeded today). `make run` uses `--force`.
- Tests: 246 green (10 new: connection errors, retries, crash alert, alert dedupe, skip guard, hourly plist). Existing tests unchanged apart from my own `FakeRepo`/`FakeSource` helpers in `test_pipeline.py`.
