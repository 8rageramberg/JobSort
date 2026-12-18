# Runbook

## `make check` fails on check_env
`ANTHROPIC_API_KEY` is set. Unset it in the shell, `.zshrc`, `.env`, direnv and launchd. It makes Claude bill the API instead of the subscription.

## `make doctor` fails
- Reply is not `OK`: run `claude -p "Reply only: OK"` by hand and read the error.
- "Not logged in": run `claude` and log in with the subscription.
- Subscription limit hit: wait for reset.

## CI is red
Run `make check` locally; CI runs the same commands (ruff, mypy, pytest) with no network.
