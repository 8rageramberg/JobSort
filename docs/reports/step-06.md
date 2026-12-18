## Step 6: Scoring v1 | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- Plan B `ApiScorer` not built (only on the user's request, per CLAUDE.md).
- The `status=confirmed` slice is empty (0 of 13 postings marked confirmed), and one label (`emp-aimz-agent`) is still `by: suggested`. The set is 13 postings (target 30) with few borderline cases, so the numbers below are a first reading, not a verdict.

Gate: met. Agreement with the user's own labels measured with `make eval` (docs/reports/eval-v001.md): label by=user slice, n=12: within +-2 of label 92 % (target 80 %), top-5 overlap 5/5 (target 3), mean abs error 0.83; all 13: 92 %, 4/5; full-text only (n=6): 83 %, 5/5. `claude -p` usage logged in `llm_calls`: 1 call, 13 postings, 6568 chars, 4950 cached input tokens, 1858 output tokens, 12.2 s, model claude-haiku-5-5. 155 tests green, `make check` green.
Done:
- `prompts/score/v001.md` (rubric, hard rules, injection warning, compact I/O format) and loader
- `ClaudeCodeScorer`: all postings in one call, strict validation, exactly one retry, caps on postings/characters (rest returned as skipped), experience cap enforced in Python
- `ClaudeCliRunner`: no tools, no MCP, empty temp cwd, refuses if ANTHROPIC_API_KEY is set; `--bare` never used (it would bill the API; policy test)
- `llm_calls` usage log (migration 3), `agreement` metrics, `make eval` + `scripts/eval_scoring.py`, golden-set instructions
- `Scorer` interface now takes `ScoringItem`s and returns `ScoringResult` (assessments, skipped ids, call count)
Decisions: ADR-0003 (scoring via claude CLI, flags, golden-data handling)
Deviations from plan: golden posting texts are not committed (30-day rule); only labels are. Profile is git-ignored (personal data).
Tests: green; 155 total, 41 new
Limit usage: 3 claude -p calls (1 JSON format probe, 1 smoke run with 3 made-up postings, 1 eval on 13 postings)
Risks found:
- Default model observed is claude-haiku-5-5; quality vs the labels is unmeasured until the eval runs.
- The model's `exp` flag drives the cap; a posting that wrongly gets exp=false escapes the cap. The eval should include experience-required postings.
- The schemas for the new models were regenerated (stale-schema test caught it).
Update after the golden-set files appeared (another session created `data/golden/*` and the spec in `tests/golden/README.md`): eval now reads the new formats (labels as a mapping with `by`/`tags`/`note`, postings with `text_quality`/`status`/`about`), falls back to `data/golden/labels.yaml`, reports slices (all, full text, confirmed, by=user) with within +-2, top-5 overlap and the 5 largest disagreements, refuses posting files older than 30 days, and has `--dry-run` (validated: 13 postings, no errors). The scorer can now send the role description as `ab` (first 600 chars); the tokens-vs-quality trade-off is to be measured. `language: no` in YAML parses as boolean false, so the loader ignores that field and the README says to quote it. Metrics added (within_2, top-5 overlap) extend `agreement`; no test was changed.\nRisk added: the 13 postings were fetched outside `PolicyHttpClient`; their robots.txt compliance is unverified. Text must be deleted after 2027-01-17 (30 days from 2026-12-18).\nFindings from the eval: the model is conservative on graduate programmes (labels 9, model 6 and 7: it penalised broad consulting tracks and thin production experience), and slightly generous on one strong agent role (8 vs 9). Every disagreement is within 3 points. The two "requires professional experience" notes on score-2 postings come from the experience cap note (not binding below 5).
Next step needs: from the user: mark `emp-aimz-agent` as `by: user`, move `data/golden/labels.yaml` to `tests/golden/labels.yaml` to commit the labels, and keep adding postings (and `status: confirmed` once read in full) towards 30, 10 borderline. Delete `data/golden/postings.yaml` after 2027-01-17.
