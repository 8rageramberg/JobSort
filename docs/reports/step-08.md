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
