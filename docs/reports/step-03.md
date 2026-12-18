## Step 3: Storage | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- none

Gate: met. `tests/unit/test_storage.py::test_two_consecutive_runs_produce_no_duplicates`: two runs over the same 3 postings (separate connections to the same file) leave 3 rows; run log shows run 1 = 3 new / 0 skipped, run 2 = 0 new / 3 skipped. 52 tests green, `make check` green.
Done:
- `SqliteRepository` (`src/jobbsorterer/storage/sqlite_repository.py`) implementing `Repository`, idempotent on the posting hash (normalised title, company, deadline)
- Versioned migrations via `PRAGMA user_version`, transactional, refuses a database newer than the code
- Run log (`runs` table: start, finish, status, new/skipped counts, error)
- Only derived data stored; test asserts no text/body/requirements columns
- `data/` added to `.gitignore`
Decisions: no new
Deviations from plan: none. No new dependencies (stdlib sqlite3).
Tests: green; 52 total, 9 new
Limit usage: 0
Risks found: none. (Follow-up fix: `Repository.save`/`has_seen` now take the posting and deadline and compute the hash internally, so callers cannot hash inconsistently; `has_seen` lets the pipeline skip stored postings before scoring. Tests: 54 total.)
Next step needs: the user's go-ahead for step 4 (NAV source). It needs a NAV token or the public feed details; the user should say which they have.
