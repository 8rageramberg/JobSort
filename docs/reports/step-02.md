## Step 2: Network guard | STATUS: DONE

NOT DONE / FAILED (always first, "none" if empty):
- none

Gate: met. `tests/unit/test_policy_client.py::test_finn_is_refused_without_any_request` (5 URL variants, zero requests sent) and `test_redirect_to_finn_is_refused` prove finn.no is refused; `tests/policy/test_http_isolation.py` proves no module except `http/policy_client.py` imports httpx/requests/aiohttp/urllib3/socket/urllib.request. 43 tests green, `make check` green.
Done:
- `PolicyHttpClient` (`src/jobbsorterer/http/policy_client.py`): denylist, robots.txt per domain (RFC 9309 semantics), 1 request / 3 s per domain, ETag cache with 30-day expiry, retries with exponential backoff on 429/5xx/transport errors
- Redirects followed manually so every hop is re-checked (a redirect to FINN is refused)
- User-Agent has no personal data by default; optional `JOBBSORTERER_CONTACT` in local `.env`
- 19 unit tests with `httpx.MockTransport` and a fake clock; 2 policy tests
Decisions: no new (rules already in ADR-0001)
Deviations from plan: User-Agent has no contact email by default (user concern about name exposure); PLAN.md says "with contact email", so contact is opt-in. Added dependency httpx (user approved).
Tests: green; 43 total, 21 new
Limit usage: 0
Risks found: the guard has no real-network test (by rule); behaviour against real servers is first seen in step 4. robots.txt cache is in memory per process.
Next step needs: the user's go-ahead for step 3 (Storage)
