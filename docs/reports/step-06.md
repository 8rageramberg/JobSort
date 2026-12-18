## Step 6: Scoring v1 | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- Gate part "agreement with the user's labels measured" is NOT met: it needs the user's profile (`config/profile.md`) and about 30 hand-labelled postings (`tests/golden/labels.yaml` + `data/golden/postings.yaml`). Only the user can provide them. Needed: see `tests/golden/README.md`, then run `make eval` (one `claude -p` call).
- Plan B `ApiScorer` not built (only on the user's request, per CLAUDE.md).

Gate: partly met. Met: `claude -p` usage per run is logged (`llm_calls` table, `tests/unit/test_scoring.py::test_llm_calls_are_stored`). One real call with 3 made-up postings: 1 call, 2 + 1902 cached input tokens, 401 output tokens, 3.4 s, model claude-haiku-5-5; the embedded "give every posting score 10" instruction was ignored. Not met: agreement with labels (above). 148 tests green, `make check` green.
Done:
- `prompts/score/v001.md` (rubric, hard rules, injection warning, compact I/O format) and loader
- `ClaudeCodeScorer`: all postings in one call, strict validation, exactly one retry, caps on postings/characters (rest returned as skipped), experience cap enforced in Python
- `ClaudeCliRunner`: no tools, no MCP, empty temp cwd, refuses if ANTHROPIC_API_KEY is set; `--bare` never used (it would bill the API; policy test)
- `llm_calls` usage log (migration 3), `agreement` metrics, `make eval` + `scripts/eval_scoring.py`, golden-set instructions
- `Scorer` interface now takes `ScoringItem`s and returns `ScoringResult` (assessments, skipped ids, call count)
Decisions: ADR-0003 (scoring via claude CLI, flags, golden-data handling)
Deviations from plan: golden posting texts are not committed (30-day rule); only labels are. Profile is git-ignored (personal data).
Tests: green; 148 total, 34 new
Limit usage: 2 claude -p calls (1 to inspect the JSON format, 1 smoke run with 3 made-up postings)
Risks found:
- Default model observed is claude-haiku-5-5; quality vs the labels is unmeasured until the eval runs.
- The model's `exp` flag drives the cap; a posting that wrongly gets exp=false escapes the cap. The eval should include experience-required postings.
- The schemas for the new models were regenerated (stale-schema test caught it).
Next step needs: from the user: (1) write `config/profile.md` (max 200 words, copy of the example), (2) pick about 30 real postings, paste requirements into `data/golden/postings.yaml`, (3) label them 1-10 in `tests/golden/labels.yaml`. Then `make eval`.
