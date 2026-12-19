## Step 7: FINN email | STATUS: PARTIAL

NOT DONE / FAILED (always first, "none" if empty):
- Gate pending 10 samples: the mailbox holds 2 FINN alerts (both "IT ALT FINAL", 100 % parsed). The 3 new searches ("Data AI", "Utvikling", "Drift Konsulent Sikkerhet") have not sent yet. Needed: 8 more real alerts (about 3 days of alerts), then run `uv run python scripts/finn_parse_all.py`; it exits 0 only at 10 alerts with 100 %.
- Gmail API (plan's primary method) not built; IMAP chosen by the user (ADR-0004).
- The digest warning for truncation is step 8; this step only records the data (`SourceBatch.search_reports`).

Gate: pending 10 samples. So far 2 of 2 alerts parse at 100 % (30/30 entries each), plus the scrubbed fixture 30/30; policy tests green; live login OK.
Done:
- Truncation detection: `SearchReport(search_name, listed, total)` with `truncated` (total > listed), one per alert in `SourceBatch.search_reports`. Live data shows it is real: alerts said N = 51 and 67 and listed 30. Tests: `test_truncation_detected_when_n_exceeds_listed` (fixture: 52 vs 30), `test_not_truncated_when_n_equals_listed`.
- Several searches: alerts from different searches are all read, tagged with `search_name`, and deduplicated by FINN ad id; on overlap the first search read wins the tag. Test: `test_several_searches_tagged_deduped_and_reported` (30 shared ids collapse, 1 new id kept, reports per search).
- `scripts/finn_parse_all.py`: read-only, parses every FINN alert in the mailbox (old "IT ALT FINAL" alerts included), saves nothing, prints sent date, search name, MIME part, parsed/listed, N and rate. Run today: 2 alerts, both text/plain, 100 %, both truncated (N 51 and 67); gate PENDING.
- MIME check: live alerts are multipart/alternative; the parser reads only text/plain, the same part the fixture was built from, and refuses anything else (`ParsedAlert.mime_part`, `test_html_is_never_the_parsed_part`, live script column "part"). No change to fixture or parser needed.
- `FinnEmailSource.all_alerts()` added; `SearchReport` added to schemas (regenerated).
Decisions: no new (IMAP: [ADR-0004](../adr/0004-finn-email-via-imap.md)).
Deviations from plan: IMAP instead of Gmail API (user's choice); report numbered 07 per PLAN.md.
Tests: green, 169 passed (5 new since the first step-7 commit). No existing test changed.
Limit usage: 0
Risks found: old "IT ALT FINAL" alerts at N = 51-67 lost 21-37 ads each (before the split); the three new searches must each stay under 30/day or the digest warning (step 8) will fire; overlapping searches keep only the first search's tag.
Next step needs: let the three new searches send alerts until the mailbox has 10, then run `scripts/finn_parse_all.py`. Step 8 only after the gate is met and you ask.
