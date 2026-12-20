# Runbook

## `make check` fails on check_env
`ANTHROPIC_API_KEY` is set. Unset it in the shell, `.zshrc`, `.env`, direnv and launchd. It makes Claude bill the API instead of the subscription.

## `make doctor` fails
- Reply is not `OK`: run `claude -p "Reply only: OK"` by hand and read the error.
- "Not logged in": run `claude` and log in with the subscription.
- Subscription limit hit: wait for reset.

## CI is red
Run `make check` locally; CI runs the same commands (ruff, mypy, pytest) with no network.

## NAV feed: "rejected the token (HTTP 401/403)"
The public experiment token rotated or was revoked. Re-run; the public token is fetched fresh each run. If it keeps failing, request a private token from NAV (see `docs/reports/step-04.md`) and set `JOBBSORTERER_NAV_TOKEN` in `.env`.

## Manual check of the real NAV feed
`uv run python scripts/nav_smoke.py` (one page, throwaway database, no `claude -p` calls).

## Scoring: "invalid scorer output after one retry"
The model's reply did not match the schema twice. Check `llm_calls` (ok = 0, error column), look at the prompt version, and run `make eval`. Never relax the schema to make it pass.

## Scoring: subscription limit reached
The digest goes out unscored with a warning; scoring runs the next day. Lower `JOBBSORTERER_MAX_POSTINGS_PER_CALL` / `JOBBSORTERER_MAX_CHARS_PER_CALL` if it happens often.

## Never use `claude --bare`
It ties authentication strictly to `ANTHROPIC_API_KEY` and would bill the API. A policy test guards this.

## Daily run (step 8)
- Manual run: `make run`. Scheduled: `make launchd-plist`, then run the printed commands (copy to `~/Library/LaunchAgents/`, `launchctl bootstrap ...`). Runs 07:30 local time, or on wake. Logs: `data/logs/`. Remove: `launchctl bootout gui/$(id -u)/com.jobbsorterer.daily`.
- Needs in `.env`: `JOBBSORTERER_USER_EMAIL`, `JOBBSORTERER_GMAIL_APP_PASSWORD`, and `JOBBSORTERER_DIGEST_TO` (email digest) and/or `JOBBSORTERER_NTFY_TOPIC` (push). Never `ANTHROPIC_API_KEY`.
- Create the topic without showing it: `printf '\nJOBBSORTERER_NTFY_TOPIC=jobb-%s\n' "$(openssl rand -hex 16)" >> .env`. Anyone who knows the topic can read your pushes; treat it like a password. Subscribe to it once in the ntfy app. One test push: `uv run python scripts/ntfy_test_push.py`.
- Push says "no FINN alerts today": no alert arrived since 03:00 Oslo time. Check the saved searches on FINN and `scripts/finn_live_check.py`.
- Push says "IMAP login failed": the app password was revoked or IMAP was turned off. Create a new app password and update `.env`.
- Push says "claude -p is not logged in": run `claude` in a terminal and `/login`.
- "⚠ Name: 30 of 41 listed": that FINN search matched more than the 30 ads an alert can list; narrow the saved search.

## NAV sync (step 9b)
- First fill or catch-up: `make nav-sync` (about 70-90 min, paced 1 request / 3 s; Ctrl-C is safe, run again to resume). The daily job skips NAV work while it runs (lock `data/nav_sync.lock`).
- Occupation categories with counts: `make nav-categories`. `occupation_allow` in `config/nav.yaml` stays empty (filter off) until approved.
- "rejected the token": with the public token it refreshes once by itself; with `JOBBSORTERER_NAV_TOKEN` set, check or replace the token.
