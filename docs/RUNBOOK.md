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
