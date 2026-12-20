# ADR-0002: NAV source parked, kept ready

Status: Superseded by ADR-0007 (was Accepted 2026-12-18)

## Context
Step 4 delivered `NavFeedSource` and it works against the real feed with NAV's public experiment token. Daily automated use calls for a private token from NAV (email with the user's contact details and consent to their terms). The user does not want to do that now.

## Decision
- NAV is not part of the daily run for now. `NavFeedSource` stays in the repo, tested and unchanged, behind the `Source` interface, and is not wired into any pipeline.
- Nothing is deleted: `scripts/nav_smoke.py`, fixtures, migration 2 (`source_id`, `cursors`) and `remove_inactive` stay.
- Re-enabling later = request a private token, set `JOBBSORTERER_NAV_TOKEN` in `.env`, register `NavFeedSource` in the orchestrator. No other change needed.
- The public experiment token is not to be used for scheduled daily runs.

## Alternatives considered
- Run daily on the public token: rejected, documented as experimental and revocable.
- Delete the code: rejected, the door should stay open at no cost.

## Consequences
- Until step 7 (FINN email) there is no live source; steps 5 and 6 work on recorded fixtures.
- Without NAV, coverage depends on FINN email alerts plus resolvers (PLAN.md step 9), where NAV was resolver 1. `NavMatchResolver` is parked with it.
- Data rules are unchanged; NAV terms (remove inactive ads at once) apply again on re-enable.
