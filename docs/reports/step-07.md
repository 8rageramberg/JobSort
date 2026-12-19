## Step 7: FINN email | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- Gmail API (the plan's primary method) not built; IMAP chosen by the user (plan B), see ADR-0004.
- Only one real alert as a fixture (plan: 10 of 10 samples). Gate here: the one alert, 30 of 30 entries.

Gate: met. `tests/unit/test_finn_email.py::test_fixture_parses_100_percent` (30 of 30 entries, search name and hit count read); policy tests green; live login OK (`scripts/finn_live_check.py`: 2 FINN alerts today).
Done:
- `FinnEmailSource` + `parse_alert` (`sources/finn_email.py`): read-only IMAP, `BODY.PEEK`, sender filter, dedupe by FINN ad id, parse-rate guard.
- `PostingRef.search_name` added (schemas regenerated).
- Fixture `tests/fixtures/finn_email/alert_it_alt.eml`: scrubbed (address, tracking params, alert/search ids, unsubscribe links, HTML part). The raw copy fetched via `scripts/fetch_finn_sample.py` was deleted.
- Policy tests: no IMAP write calls, readonly + PEEK, no HTTP client in the module.
- Settings: `gmail_app_password` (secret); `.env.example` updated.
Decisions: IMAP with app password, [ADR-0004](../adr/0004-finn-email-via-imap.md).
Deviations from plan: IMAP instead of Gmail API (user's choice); report is step-07, not step-08, per PLAN.md numbering; the credential variable is `JOBBSORTERER_GMAIL_APP_PASSWORD` and the login is `JOBBSORTERER_USER_EMAIL`, as already in `.env`.
Tests: green, 164 passed (9 new). No test changed.
Limit usage: 0
Risks found: the alert email lists 30 of 52 hits, so the other hits are never seen through email alone; an app password has full mailbox access (ADR-0004); `SINCE` is date-granular, so alerts near midnight may be re-read (the pipeline dedupes).
Next step needs: step 8 (Daily run) only when you ask.
