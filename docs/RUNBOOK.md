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
