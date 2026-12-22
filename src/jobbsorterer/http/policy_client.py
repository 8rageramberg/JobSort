"""PolicyHttpClient: the single way out to the network.

What: an HTTP GET client that enforces the data rules in code: denylist (*.finn.no),
robots.txt per domain, max 1 request per ``min_interval_s`` per domain, ETag cache
(max 30 days), and retries with exponential backoff on 429/5xx and transport errors.
Redirects are followed manually so every hop passes the same checks.
Why: CLAUDE.md data rules. No other module may import httpx/requests (policy test).
Errors: ``PolicyViolation`` if a rule forbids the request (never retried);
``OSError`` if the request fails after retries.
"""

import hashlib
import json
import socket
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from jobbsorterer.domain.interfaces import PolicyViolation
from jobbsorterer.domain.models import HttpResponse, is_finn_host

ROBOT_AGENT = "Jobbradar"
_ALLOW_ALL = ["User-agent: *", "Allow: /"]
_DISALLOW_ALL = ["User-agent: *", "Disallow: /"]
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
# Hosts that may receive POSTs. Writes are for our own notifications only, never for sources.
WRITE_ALLOWLIST = frozenset({"ntfy.sh"})


def build_user_agent(contact: str | None = None) -> str:
    """Build the User-Agent; ``contact`` is optional and comes from local config."""
    base = "Jobbradar/0.1 (personal non-commercial job search tool; respects robots.txt"
    return base + (f"; contact: {contact})" if contact else ")")


def can_connect(host: str, port: int, timeout_s: float = 5.0) -> None:
    """Open and close a TCP connection (no request is sent); raises ``OSError`` if it fails.

    Used to check the network is really up before the daily run. A DNS lookup alone is not
    enough: right after the Mac wakes, DNS answers from its cache while there is no route.
    """
    socket.create_connection((host, port), timeout=timeout_s).close()


class PolicyHttpClient:
    """HTTP GET with denylist, robots.txt, pacing, cache and retries."""

    def __init__(
        self,
        user_agent: str,
        *,
        cache_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        wall_clock: Callable[[], float] = time.time,
        min_interval_s: float = 3.0,
        max_retries: int = 3,
        backoff_s: float = 1.0,
        cache_ttl_days: int = 30,
        max_redirects: int = 5,
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            headers={"User-Agent": user_agent},
            follow_redirects=False,
            timeout=20.0,
        )
        self._cache_dir = cache_dir
        self._clock = clock
        self._sleep = sleep
        self._wall_clock = wall_clock
        self._min_interval_s = min_interval_s
        self._max_retries = max_retries
        self._backoff_s = backoff_s
        self._ttl_s = cache_ttl_days * 86400
        self._max_redirects = max_redirects
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser] = {}

    def close(self) -> None:
        """Release the underlying connection pool."""
        self._client.close()

    # -- public API ---------------------------------------------------------

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """Fetch ``url`` under all policies. See module docstring for errors.

        ``headers`` (e.g. Authorization) are sent only to ``url`` and never cached or logged.
        """
        cached = self._cache_read(url)
        headers = dict(headers or {})
        if cached and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        resp = self._fetch(url, headers, check_robots=True)
        if resp.status_code == 304 and cached:
            return HttpResponse(
                url=url,  # type: ignore[arg-type]
                status=200,
                body=cached["body"],
                from_cache=True,
            )
        if resp.status_code == 200:
            self._cache_write(url, resp)
        return HttpResponse(
            url=url,  # type: ignore[arg-type]
            status=resp.status_code,
            body=resp.text,
            etag=resp.headers.get("etag"),
        )

    def get_uncached(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """Like ``get`` but the response is never read from or written to the cache.

        For NAV ad details: the raw response also holds contact data, which must never be
        written to disk. Same denylist, robots.txt, pacing and retries.
        """
        resp = self._fetch(url, dict(headers or {}), check_robots=True)
        return HttpResponse(url=url, status=resp.status_code, body=resp.text)  # type: ignore[arg-type]

    def post(self, url: str, body: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        """POST ``body`` to an allowlisted host (``WRITE_ALLOWLIST``) over https.

        No cache, no robots.txt (a notification API, not a crawled source), same denylist and
        pacing. The URL can contain a secret topic, so no error message ever includes it.
        Raises ``PolicyViolation`` for other hosts, ``OSError`` on failure or HTTP >= 400.
        """
        scheme, host = self._check_url(url)
        if host not in WRITE_ALLOWLIST:
            raise PolicyViolation(f"POST to {host} is not allowed")
        if scheme != "https":
            raise PolicyViolation("POST requires https")
        resp = self._send_with_retries(url, host, dict(headers or {}), body=body)
        if resp.status_code >= 400:
            raise OSError(f"POST to {host} failed (HTTP {resp.status_code})")
        return HttpResponse(url=url, status=resp.status_code, body="")  # type: ignore[arg-type]

    # -- policy -------------------------------------------------------------

    @staticmethod
    def _check_url(url: str) -> tuple[str, str]:
        """Return (scheme, host) or raise PolicyViolation."""
        parts = urlparse(url)
        host = parts.hostname or ""
        if parts.scheme not in ("http", "https") or not host:
            raise PolicyViolation(f"only absolute http(s) URLs are allowed: {url!r}")
        if is_finn_host(host):
            raise PolicyViolation("requests to finn.no are never allowed")
        return parts.scheme, host

    def _robots_for(self, scheme: str, netloc: str) -> RobotFileParser:
        key = f"{scheme}://{netloc}"
        rp = self._robots.get(key)
        if rp is not None:
            return rp
        rp = RobotFileParser()
        try:
            resp = self._fetch(f"{key}/robots.txt", {}, check_robots=False)
        except (OSError, PolicyViolation):
            rp.parse(_DISALLOW_ALL)  # RFC 9309: unreachable robots.txt = disallow
        else:
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
            elif 400 <= resp.status_code < 500:
                rp.parse(_ALLOW_ALL)  # RFC 9309: robots.txt absent = allow
            else:
                rp.parse(_DISALLOW_ALL)
        rp.modified()
        self._robots[key] = rp
        return rp

    def _pace(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            wait = self._min_interval_s - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[host] = self._clock()

    # -- network ------------------------------------------------------------

    def _fetch(self, url: str, headers: dict[str, str], *, check_robots: bool) -> httpx.Response:
        for _ in range(self._max_redirects + 1):
            scheme, host = self._check_url(url)
            if check_robots:
                netloc = urlparse(url).netloc
                if not self._robots_for(scheme, netloc).can_fetch(ROBOT_AGENT, url):
                    raise PolicyViolation(f"robots.txt disallows {url}")
            resp = self._send_with_retries(url, host, headers)
            if resp.status_code in _REDIRECTS and "location" in resp.headers:
                url = urljoin(url, resp.headers["location"])
                continue
            return resp
        raise OSError(f"too many redirects for {url}")

    def _send_with_retries(
        self, url: str, host: str, headers: dict[str, str], body: str | None = None
    ) -> httpx.Response:
        error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            self._pace(host)
            try:
                if body is None:
                    resp = self._client.get(url, headers=headers)
                else:
                    resp = self._client.post(url, content=body.encode(), headers=headers)
            except httpx.TransportError as exc:
                error = exc
            else:
                if resp.status_code != 429 and resp.status_code < 500:
                    return resp
                error = OSError(f"HTTP {resp.status_code} from {host}")
            if attempt < self._max_retries:
                self._sleep(self._backoff_s * 2**attempt)
        # No exception chaining: the cause can carry request headers (Authorization).
        raise OSError(f"request to {host} failed after retries ({type(error).__name__})") from None

    # -- cache --------------------------------------------------------------

    def _cache_path(self, url: str) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    def _cache_read(self, url: str) -> dict[str, str] | None:
        path = self._cache_path(url)
        if path is None or not path.exists():
            return None
        entry: dict[str, str] = json.loads(path.read_text())
        if self._wall_clock() - float(entry["fetched_at"]) > self._ttl_s:
            path.unlink()  # expired: text is kept at most 30 days
            return None
        return entry

    def _cache_write(self, url: str, resp: httpx.Response) -> None:
        path = self._cache_path(url)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "etag": resp.headers.get("etag", ""),
            "body": resp.text,
            "fetched_at": str(self._wall_clock()),
        }
        path.write_text(json.dumps(entry))
