"""NavDetailResolver: finds a FINN posting among NAV's ads and reads its text.

What: matches title + company against the local NAV index (``nav_ads``), then fetches that
one ad's detail from NAV and extracts the requirements text.
Data rules (ADR-0006, amends ADR-0002): the detail response also holds a contact list. It is
parsed in memory, only a whitelist of fields is read (title, description, deadline, link),
the contact list is never read, and the raw response is never cached or written to disk
(``get_uncached``). Inactive ads are treated as not found. The token is never logged.
Errors: ``OSError`` if NAV rejects the token or the request fails, ``PolicyViolation`` from the
guard.
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from jobbsorterer.domain.interfaces import UncachedHttpClient
from jobbsorterer.domain.models import (
    HttpResponse,
    PostingRef,
    ResolutionResult,
    ResolvedPosting,
    ResolvedText,
)
from jobbsorterer.resolve.extract import to_clean_posting
from jobbsorterer.resolve.matching import Candidate, decide
from jobbsorterer.sources.nav_feed import with_token_retry

BASE_URL = "https://pam-stilling-feed.nav.no"
DETAIL_PATH = "/api/v1/feedentry/"
AD_URL = "https://arbeidsplassen.nav.no/stillinger/stilling/"
NAME = "nav"


def nav_headers(token: str) -> Mapping[str, str]:
    """Request headers for NAV (the token is only ever sent to NAV)."""
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


@dataclass(frozen=True)
class NavAd:
    """The whitelisted fields of one NAV ad. Nothing else from the response is kept."""

    uuid: str
    html: str
    deadline: date | None
    link: str
    job_title: str | None = None
    employer: str | None = None
    municipals: tuple[str, ...] = ()
    occupations: tuple[str, ...] = ()
    application_url: str | None = None


def _date(value: object) -> date | None:
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def parse_nav_detail(body: str) -> NavAd | None:
    """Read the whitelisted fields from a detail response; None if the ad is not active.

    ``contactList`` and every other field are deliberately never read.
    Raises ``ValueError`` on malformed JSON.
    """
    data: Any = json.loads(body)
    if not isinstance(data, dict) or data.get("status") != "ACTIVE":
        return None
    ad = data.get("ad_content")
    if not isinstance(ad, dict) or not isinstance(ad.get("description"), str):
        return None
    uuid = str(data.get("uuid") or ad.get("uuid") or "")
    link = _str(ad.get("link")) or AD_URL + uuid
    locations = [w for w in ad.get("workLocations") or [] if isinstance(w, dict)]
    categories = [c for c in ad.get("occupationCategories") or [] if isinstance(c, dict)]
    employer = ad.get("employer")
    return NavAd(
        uuid=uuid,
        html=ad["description"],
        deadline=_date(ad.get("applicationDue")) or _date(ad.get("expires")),
        link=link,
        job_title=_str(ad.get("jobtitle")),
        employer=_str(employer.get("name")) if isinstance(employer, dict) else None,
        municipals=tuple(m for w in locations if (m := _str(w.get("municipal")))),
        occupations=tuple(
            " > ".join(x for x in (_str(c.get("level1")), _str(c.get("level2"))) if x)
            for c in categories
        ),
        application_url=_str(ad.get("applicationUrl")),
    )


class NavDetailResolver:
    """``TextResolver`` over the NAV index."""

    def __init__(
        self,
        ads: Callable[[], list[Candidate]],
        http: UncachedHttpClient,
        token: Callable[[], str],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        refresh_token: Callable[[], str] | None = None,
    ) -> None:
        self._refresh = refresh_token
        self._ads = ads
        self._http = http
        self._token = token
        self._now = now
        self._index: list[Candidate] | None = None

    name = NAME

    def resolve(self, ref: PostingRef) -> ResolutionResult:
        """Match against the index, then read the one matching ad."""
        if self._index is None:
            self._index = self._ads()
        decision = decide(ref.title, ref.company, ref.location, self._index, ref.headline)
        if decision.status != "found" or decision.candidate is None:
            return ResolutionResult(status=decision.status, confidence=decision.confidence)
        url = BASE_URL + DETAIL_PATH + decision.candidate.id

        def fetch(token: str) -> HttpResponse:
            return self._http.get_uncached(url, nav_headers(token))

        resp = with_token_retry(fetch, self._token, self._refresh)
        if resp.status in (401, 403):
            raise OSError(f"NAV rejected the token (HTTP {resp.status}); it may have rotated")
        if resp.status == 404:
            return ResolutionResult(status="none")  # ad gone since the index was filled
        if resp.status != 200:
            raise OSError(f"NAV detail answered HTTP {resp.status}")
        try:
            ad = parse_nav_detail(resp.body)
            if ad is None:
                return ResolutionResult(status="none")
            clean = to_clean_posting(ad.html, ad.deadline)
        except ValueError:
            return ResolutionResult(status="none")
        resolved = ResolvedPosting(
            ref=ref,
            text_url=ad.link,  # type: ignore[arg-type]
            resolver=NAME,
            match_confidence=decision.confidence,
            text_hash=hashlib.sha256(clean.requirements.encode()).hexdigest(),
        )
        return ResolutionResult(
            status="found",
            confidence=decision.confidence,
            text=ResolvedText(resolved=resolved, clean=clean),
        )
