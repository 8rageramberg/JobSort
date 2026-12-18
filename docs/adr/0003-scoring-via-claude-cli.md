# ADR-0003: Scoring through `claude -p`, and how golden data is kept

Status: Accepted (2026-12-18)

## Context
Scoring must run on the user's Claude subscription (CLAUDE.md). Claude Code bills the API instead if `ANTHROPIC_API_KEY` is set, and its `--bare` flag ties authentication strictly to that key. The golden set (postings the user labels) is employer text, which may only be cached locally for 30 days.

## Decision
- One `claude -p --output-format json` call per run, all postings in one JSON list on stdin, no tools (`--tools ""`), no MCP servers, no slash commands, no session persistence, own minimal system prompt, run from an empty temp directory (no CLAUDE.md loaded).
- `--bare` is never used (policy test fails if it appears). The runner refuses to start if `ANTHROPIC_API_KEY` is set.
- Output is validated strictly (ids must match, ranges, no extra fields); one retry, then an error. The experience cap (5/10 when experience is required) is enforced in Python from the model's `exp` flag, not trusted to the prompt.
- Limit guard: caps on postings, total characters and characters per posting; the rest are returned as skipped. A subscription limit raises `ScoringLimitError` and the digest goes out unscored.
- Every call is logged (tokens, duration, model, attempt, ok) in the `llm_calls` table.
- Golden set: labels (no text) are committed in `tests/golden/labels.yaml`; posting texts live in git-ignored `data/golden/postings.yaml` and are refreshed within 30 days. The profile is git-ignored (`config/profile.md`), with a committed `config/profile.example.md`.

## Alternatives considered
- `ApiScorer` (Anthropic API): plan B, only if the user asks, with its own key name.
- Committing golden posting texts: rejected, breaks the 30-day rule.
- `--bare` for fewer tokens: rejected, it would bill the API.

## Consequences
- The model is whatever the CLI default is (observed: claude-haiku-5-5); it is logged per call. Pin it with `--model` if the eval shows it matters.
- Eval results are reproducible only while the texts are kept locally; metrics are committed, texts are not.
