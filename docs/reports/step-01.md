## Step 1: Domain | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- none

Gate: met. JSON Schema exported to `schemas/` (6 files, `make schemas`); `tests/policy/test_schemas_current.py` fails if stale; 22 tests green incl. `tests/unit/test_models.py` (13 validation tests); `make check` green.
Done:
- Pydantic models in `src/jobbsorterer/domain/models.py` (PostingRef, ResolvedPosting, CleanPosting, Assessment, Commute, Feedback + HttpResponse, FilterDecision); FINN text_url rejected
- 10 `Protocol` interfaces with docstrings in `domain/interfaces.py`
- Typed settings from `.env` (`config.py`), `ANTHROPIC_API_KEY` deliberately not a setting
- Structured JSON logging with secret redaction (`logging_setup.py`)
- `make schemas`; policy test that the user's email is absent from tracked files (address read from untracked `.env`)
Decisions: no new
Deviations from plan: none. Added dependencies pydantic, pydantic-settings, structlog (user approved).
Tests: green; 22 total, 18 new
Limit usage: 0
Risks found: personal-data test skips in CI (address only in local .env); it protects local commits only
Next step needs: the user's go-ahead for step 2 (Network guard)
