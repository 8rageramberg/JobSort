# Jobbsorter: rules for agents

Daily job sorter: collects job postings from permitted sources, scores them against the user's profile with Claude, stores only derived data.
Plan and acceptance gates: `docs/PLAN.md`. Current state: `docs/STATUS.md`.

## Before you start
1. Read `docs/STATUS.md` and the relevant ADRs in `docs/adr/`.
2. Work only on the step you were given. Never start the next step unprompted.

## Data rules (absolute)
- Never send requests to `*.finn.no`. Never follow links from FINN alert emails. FINN is used only through the email alert.
- All network traffic goes through `PolicyHttpClient` (denylist, robots.txt, max 1 request / 3 s per domain, cache). No other module imports `httpx`/`requests`.
- robots.txt disallows = the source is dropped for that domain. No workarounds.
- NAV: remove inactive postings, never store contact information.
- Never store posting text from FINN. Text from NAV/employers: local cache, max 30 days.
- The gate/API exposes derived data only (assessment, metadata, link).
- Other mail in the job mailbox (ADR-0008): read-only, headers plus at most the first 300 characters, in memory only for the daily important-mail check. Never stored or logged: only a SHA-256 of the Message-ID. Subjects and senders go to the digest email only, never to ntfy.
- Personal data (the user's email address, name) never goes into the repo. Scrub fixtures before committing; a test fails if the address appears in tracked files.

## Code
- Python 3.12, `uv`, `ruff`, `mypy --strict`, `pytest`.
- New components implement an interface in `src/jobbsorterer/domain/` (`typing.Protocol`), or you add a new one with a docstring.
- Docstrings on all interfaces and public classes: what, why, which errors can occur.
- Pydantic models are the only data format. Model changed = update `schemas/` (`make schemas`).
- Secrets only in `.env` (never committed, listed in `.gitignore`; `.env.example` without values is committed). No tokens in logs.
- Code, comments, docs and commit messages in English.

## Subscription, not API (trap)
- Everything runs on the user's Claude subscription: building in Claude Code, and the daily scoring via `claude -p` on the user's Mac (launchd).
- `ClaudeCodeScorer` is the default: one `claude -p` call per day with all of today's postings as one JSON list, `--output-format json`, no tools. The response is validated against the schema in Python; invalid = one retry.
- `ApiScorer` is plan B and only used if the user asks. Its key is named `JOBBSORTERER_ANTHROPIC_KEY` and passed explicitly to the client.
- If `ANTHROPIC_API_KEY` is set, both Claude Code and `claude -p` bill the API instead of the subscription. Never set it: not in `.env`, `.zshrc`, `direnv` or the launchd plist. Never suggest it, not even as a shortcut.
- `scripts/check_env.py` runs first in `make check` and fails if `ANTHROPIC_API_KEY` is set.
- Limit guard: cap on postings and characters per daily call. If the subscription limit is hit, the digest is sent without scores and with a clear warning.

## Tests
- Run `make check` before reporting. Red = the step is not done.
- Never change or delete a test to make it pass. If a test is wrong: separate, justified change, mentioned in the report.
- No real network or LLM calls in `make test`. Use recordings in `tests/fixtures/` and a fake client.
- Real LLM calls only in `make eval`, run manually.

## Decisions
- Decisions that are expensive to change (source, storage, hosting, model, data rules) get an ADR: `docs/adr/NNNN-title.md` with context, decision, alternatives, consequences, status.

## Ask before you
- add dependencies, paid services or API keys
- change anything affecting data rules or cost
- are unsure whether something is within the rules above

## Tokens
- Be brief. Don't paste whole files; show a diff or file names.

## Report (end every step like this; also save to `docs/reports/step-NN.md`)
```
## Step N: <name> | STATUS: DONE | PARTIAL | FAILED

NOT DONE / FAILED (always first, "none" if empty):
- <what, why, what is needed>

Gate: <met / not met>, <evidence: test names, numbers, commands>
Done: <3-6 bullets>
Decisions: <decision + ADR link, or "no new">
Deviations from plan: <what and why, or "none">
Tests: <green/red, new coverage>
Limit usage: <claude -p calls made, or 0>
Risks found: <or "none">
Next step needs: <things the user must do>
```
If status is PARTIAL or FAILED: do not propose the next step, only what is needed to finish this one.
