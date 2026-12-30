# Status

As of 2026-12-20.

## Open items
- Step 7 (FINN email): PARTIAL, waiting for 10 alerts in the mailbox. Close Tue 22 Dec by running `uv run python scripts/finn_parse_all.py`: gate is 10 alerts at 100 % parse rate; the script also reports the HTML title parse rate (job title found per ad), expect about 90-95 % (some ads carry only the company name in the email and fall back to the ad headline; the fixture has 28 of 30).
- Step 8 (Daily run): PARTIAL, waiting for 3 successful scheduled runs (20-22 Dec). Close Tue 22 Dec after checking the launchd logs (`launchctl print gui/$(id -u)/com.jobbsorterer.daily`, `data/logs/daily.out.log`) and confirming `data/logs/daily.err.log` contains no ntfy topic.
- Private NAV token: NAV has replied in the job inbox (the job-inbox watch found it as a reply to your mail). Open the link yourself once (passphrase in the mail), then put the token in `.env` as `JOBBSORTERER_NAV_TOKEN`. If the link has expired, send the new request (drafted 2026-12-30). Until then the public token is used.
- Step 9 (NAV source + FINN-to-NAV check): plan v2 approved, see `plans/step-09.md`. 9a done (`reports/step-09a.md`). 9b built (`reports/step-09b.md`): NAV feed + store + detail sync. Next for the user: let the one-off `make nav-sync` finish, then look at `make nav-categories` and approve the IT/data allow-list before the filter is switched on. 9c (matching, merged postings, scoring NAV-only ads) only after the 9b report is accepted.
- Keep this section updated until steps 7 and 8 are closed.

## Steps
- Steps 0-6 DONE, see `reports/`. Step 6: first eval 92 % within +-2 on 12 user labels; set still thin.
- Step 7 (FINN email, IMAP): PARTIAL, see `reports/step-07.md`.
- Step 8 (Daily run): PARTIAL, installed in launchd (at login and hourly 07:30-21:30, guarded: skips when already done today), see `reports/step-08.md`.
- Open questions: see `PLAN.md` section 11.
