## Step 8: Daily run | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- Gate "3 successful days in a row" not met: the job has not run on a schedule yet. Needed: `make launchd-plist` and the printed install commands (run by you), then 3 days of successful runs.
- Live test push not sent: `JOBBSORTERER_NTFY_TOPIC` (and `JOBBSORTERER_DIGEST_TO`) are not in `.env` yet. Needed: run the one-liner in RUNBOOK, subscribe in the ntfy app, then `uv run python scripts/ntfy_test_push.py`.
- Step 7 gate is still pending (10 samples, Tuesday); this step builds on it.
- Not built: "last good digest" fallback marked stale (PLAN section 7), dead-letter retry counter, NAV health check (NAV is parked, ADR-0002). Postings that could not be scored (limit, login) are not saved, so the next run retries them within the 2-day lookback.

Gate: not met (3 successful days pending). Evidence so far: 212 tests green (see below); one dry run of the real pipeline against the real mailbox with a fake scorer and fake notifier (nothing sent, throwaway DB): 60 new, 41 kept, 19 dropped by the pre-filter, truncation warnings "30 of 51 listed" and "30 of 67 listed", no problems.
Done:
- `Notifier` interface; `DigestEmailPublisher` + `SmtpMailer` (own module, one allowed recipient `JOBBSORTERER_DIGEST_TO`, anything else refused); `NtfyNotifier` (topic from `.env`, never logged).
- `PolicyHttpClient.post()` with `WRITE_ALLOWLIST = {ntfy.sh}`, https only, no URL in errors.
- `DailyRun` (`pipeline.py`) and `python -m jobbsorterer.run` / `make run`: new postings, pre-filter, one scoring call, notify; scoring uses email metadata only and says so.
- Health alerts (push and email, also with 0 postings): IMAP login failed, alerts unreadable, no FINN alert since 03:00 Oslo time, `claude -p` not logged in (`ScoringAuthError`) or failing. Truncation (`⚠ Utvikling: 30 of 41 listed`) appears in the digest and the push.
- launchd template (07:30, runs on wake) and `make launchd-plist`, which writes the plist and prints the commands; it installs nothing.
Decisions: [ADR-0005](../adr/0005-notifications-ntfy-and-smtp.md).
Deviations from plan: `DigestEmailPublisher` implements the new `Notifier`, not the old `Publisher` protocol (kept for the iPhone gate); a zero-posting day with alerts present still sends a short push as a heartbeat; step 7 report numbering as in PLAN.md.
Tests: green, 212 passed (43 new: POST allowlist and no-leak, push and digest content, recipient refusal, pipeline health cases, policy tests incl. smtplib only in `smtp_mailer.py`, plist without `ANTHROPIC_API_KEY`). No existing test changed.
Limit usage: 0 `claude -p` calls (dry run used a fake scorer).
Risks found: the push shows job titles and companies on a public service protected only by the topic name; the app password can now also send mail from the job account; a limit-hit or login failure leaves postings unscored for up to 2 days of lookback; two alerts of the same search on one day each produce a warning line.
Next step needs: put `JOBBSORTERER_DIGEST_TO` and the ntfy topic in `.env` (one-liner in RUNBOOK), then ask me for the live test push; install the launchd job; step 7 gate on Tuesday.
