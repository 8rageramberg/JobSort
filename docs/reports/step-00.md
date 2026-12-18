## Step 0: Setup | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- none

Gate: met. `make check` green locally (ruff, ruff format, mypy --strict, 4 pytest tests); CI run 50394029891 green on GitHub; `make doctor` printed `doctor: OK` (reply "OK" from `claude -p`).
Done:
- uv project, Python 3.12, src layout `src/jobbsorterer/`, dev deps ruff, mypy, pytest, pre-commit
- `scripts/check_env.py` (fails if ANTHROPIC_API_KEY is set) with 3 tests; smoke test
- Makefile: check, test, doctor; `scripts/doctor.py`
- `.gitignore` (incl. .env), `.env.example`, `.pre-commit-config.yaml`, GitHub Actions CI (no network, no LLM)
- docs: STATUS, RUNBOOK, CHANGELOG, reports/, ADR-0001; PLAN.md moved to docs/PLAN.md
- New repo in Desktop/JobSorter pushed to github.com/8rageramberg/JobSort
Decisions: no new (ADR-0001 records existing rules)
Deviations from plan: report committed after the CI run, as it needs the CI result. Installed uv and gh via Homebrew (approved). Pre-commit hooks are configured but not installed with `pre-commit install`.
Tests: green; 4 tests (check_env x3, smoke)
Limit usage: 1 claude -p call (make doctor)
Risks found: none
Next step needs: the user's go-ahead for step 1 (Domain)
