from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from jobbsorterer.domain.interfaces import PolicyViolation
from jobbsorterer.http.policy_client import PolicyHttpClient, build_user_agent

Handler = Callable[[httpx.Request], httpx.Response]


class Fake:
    """Fake clock: sleeping advances time."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s


def make(
    handler: Handler, fake: Fake | None = None, **kw: object
) -> tuple[PolicyHttpClient, list[str], Fake]:
    fake = fake or Fake()
    seen: list[str] = []

    def wrapped(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return handler(req)

    client = PolicyHttpClient(
        "test-agent",
        transport=httpx.MockTransport(wrapped),
        clock=fake.clock,
        sleep=fake.sleep,
        wall_clock=fake.clock,
        **kw,  # type: ignore[arg-type]
    )
    return client, seen, fake


def ok(req: httpx.Request) -> httpx.Response:
    if req.url.path == "/robots.txt":
        return httpx.Response(404)
    return httpx.Response(200, text="hello")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.finn.no/job/1",
        "https://finn.no/job/1",
        "https://a.b.FINN.NO/x",
        "https://finn.no./x",
        "http://user@finn.no/x",
    ],
)
def test_finn_is_refused_without_any_request(url: str) -> None:
    client, seen, _ = make(ok)
    with pytest.raises(PolicyViolation):
        client.get(url)
    assert seen == []


def test_redirect_to_finn_is_refused() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "https://www.finn.no/job/1"})

    client, seen, _ = make(handler)
    with pytest.raises(PolicyViolation):
        client.get("https://example.com/a")
    assert not any("finn.no" in s for s in seen)


def test_non_http_scheme_refused() -> None:
    client, _, _ = make(ok)
    with pytest.raises(PolicyViolation):
        client.get("file:///etc/passwd")


def test_robots_disallow_refuses_and_fetches_nothing_else() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="User-agent: *\nDisallow: /private")

    client, seen, _ = make(handler)
    with pytest.raises(PolicyViolation):
        client.get("https://example.com/private/job")
    assert seen == ["https://example.com/robots.txt"]


def test_robots_allow_path_is_fetched() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, text="ok")

    client, _, _ = make(handler)
    assert client.get("https://example.com/jobs/1").body == "ok"


def test_robots_server_error_means_disallow() -> None:
    client, _, _ = make(lambda r: httpx.Response(500), max_retries=0)
    with pytest.raises(PolicyViolation):
        client.get("https://example.com/a")


def test_robots_fetched_once_per_domain() -> None:
    client, seen, _ = make(ok)
    client.get("https://example.com/a")
    client.get("https://example.com/b")
    assert seen.count("https://example.com/robots.txt") == 1


def test_pacing_waits_3s_per_domain() -> None:
    client, _, fake = make(ok)
    client.get("https://example.com/a")
    client.get("https://example.com/b")
    assert sum(fake.sleeps) >= 3.0 * 2  # robots, a, b = 3 requests -> 2 gaps


def test_pacing_is_per_domain() -> None:
    client, _, fake = make(ok)
    client.get("https://one.example/a")
    client.get("https://two.example/a")
    # each domain: robots + page = one 3 s gap each, no cross-domain waiting
    assert sum(fake.sleeps) == pytest.approx(6.0)


def test_retries_with_backoff_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, text="done")

    client, _, fake = make(handler)
    assert client.get("https://example.com/a").body == "done"
    assert 1.0 in fake.sleeps and 2.0 in fake.sleeps  # exponential backoff


def test_gives_up_after_retries() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(429)

    client, _, _ = make(handler, max_retries=2)
    with pytest.raises(OSError):
        client.get("https://example.com/a")


def test_transport_error_is_oserror() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ConnectError("boom")

    client, _, _ = make(handler, max_retries=1)
    with pytest.raises(OSError):
        client.get("https://example.com/a")


def test_etag_cache_returns_cached_on_304(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text="body", headers={"etag": '"v1"'})

    client, _, _ = make(handler, cache_dir=tmp_path)
    first = client.get("https://example.com/a")
    second = client.get("https://example.com/a")
    assert not first.from_cache
    assert second.from_cache and second.body == "body"


def test_cache_expires_after_30_days(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="body", headers={"etag": '"v1"'})

    client, _, fake = make(handler, cache_dir=tmp_path)
    client.get("https://example.com/a")
    assert list(tmp_path.glob("*.json"))
    fake.now += 31 * 86400
    client.get("https://example.com/a")  # expired entry deleted, then rewritten fresh
    entry = next(tmp_path.glob("*.json")).read_text()
    assert str(fake.now) in entry


def test_user_agent_has_no_contact_by_default() -> None:
    assert "@" not in build_user_agent()
    assert "me@x.no" in build_user_agent("me@x.no")


def test_authorization_header_is_sent_but_never_leaks_in_errors() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        assert req.headers["authorization"] == "Bearer SECRET-TOKEN"
        raise httpx.ConnectError(f"boom {req.headers['authorization']}")

    client, _, _ = make(handler, max_retries=0)
    with pytest.raises(OSError) as info:
        client.get("https://example.com/a", {"Authorization": "Bearer SECRET-TOKEN"})
    assert "SECRET-TOKEN" not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__
