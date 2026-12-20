import httpx
import pytest

from jobbsorterer.domain.interfaces import PolicyViolation
from jobbsorterer.http.policy_client import PolicyHttpClient

SECRET = "topic-SECRET-123"


def client(handler: httpx.MockTransport) -> PolicyHttpClient:
    return PolicyHttpClient("test", transport=handler, sleep=lambda _s: None, backoff_s=0)


def test_post_to_ntfy_works_without_robots_or_cache() -> None:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={})

    resp = client(httpx.MockTransport(handle)).post(
        f"https://ntfy.sh/{SECRET}", "hei æøå", {"Title": "t"}
    )
    assert resp.status == 200
    assert [r.url.path for r in seen] == [f"/{SECRET}"]  # no robots.txt request
    assert seen[0].content.decode() == "hei æøå"
    assert seen[0].headers["Title"] == "t"


@pytest.mark.parametrize(
    "url",
    ["https://example.com/x", "https://www.finn.no/1", "https://sub.ntfy.sh.evil.com/x"],
)
def test_post_refuses_hosts_outside_allowlist(url: str) -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        raise AssertionError("must not reach the network")

    with pytest.raises(PolicyViolation):
        client(httpx.MockTransport(handle)).post(url, "x")


def test_post_requires_https() -> None:
    with pytest.raises(PolicyViolation):
        client(httpx.MockTransport(lambda r: httpx.Response(200))).post("http://ntfy.sh/x", "x")


def test_post_errors_never_contain_the_url_or_topic() -> None:
    for status in (400, 500):
        c = client(httpx.MockTransport(lambda r, s=status: httpx.Response(s)))
        with pytest.raises(OSError) as e:
            c.post(f"https://ntfy.sh/{SECRET}", "x")
        assert SECRET not in str(e.value)
        assert e.value.__cause__ is None


def test_transport_failure_hides_topic() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {req.url}")

    with pytest.raises(OSError) as e:
        client(httpx.MockTransport(boom)).post(f"https://ntfy.sh/{SECRET}", "x")
    assert SECRET not in str(e.value)
    assert SECRET not in repr(e.value.__context__)


def test_request_urls_are_not_logged_so_the_topic_cannot_leak(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from jobbsorterer.logging_setup import configure_logging

    configure_logging("INFO")
    with caplog.at_level(logging.INFO):
        client(httpx.MockTransport(lambda r: httpx.Response(200))).post(
            f"https://ntfy.sh/{SECRET}", "x"
        )
    assert SECRET not in caplog.text


def test_user_agent_and_robots_name_is_jobbradar() -> None:
    from jobbsorterer.http.policy_client import ROBOT_AGENT, build_user_agent

    assert build_user_agent().startswith("Jobbradar/")
    assert ROBOT_AGENT == "Jobbradar"


def test_get_uncached_never_touches_the_cache_but_keeps_the_rules(tmp_path: object) -> None:
    from pathlib import Path

    cache = Path(str(tmp_path)) / "cache"
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="body", headers={"ETag": "abc"})

    c = PolicyHttpClient(
        "t", cache_dir=cache, transport=httpx.MockTransport(handle), sleep=lambda _s: None
    )
    assert c.get_uncached("https://example.com/ad/1", {"Authorization": "Bearer x"}).body == "body"
    c.get_uncached("https://example.com/ad/1")
    assert not cache.exists() or not list(cache.glob("*"))  # nothing written, ever
    assert all("if-none-match" not in r.headers for r in seen)
    with pytest.raises(PolicyViolation):
        c.get_uncached("https://www.finn.no/1")


def test_get_uncached_respects_robots_txt() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /ad/")
        raise AssertionError("must not fetch a disallowed path")

    c = PolicyHttpClient("t", transport=httpx.MockTransport(handle), sleep=lambda _s: None)
    with pytest.raises(PolicyViolation):
        c.get_uncached("https://example.com/ad/1")
