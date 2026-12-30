"""Pydantic models: the only data format in Jobbradar.

Why: one schema serves validation, storage, LLM output and the iPhone API.
Errors: ``pydantic.ValidationError`` on any invalid input.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

FINN_DOMAIN = "finn.no"


def is_finn_host(host: str | None) -> bool:
    """Return True if ``host`` is finn.no or any subdomain of it."""
    if not host:
        return False
    host = host.lower().rstrip(".")
    return host == FINN_DOMAIN or host.endswith("." + FINN_DOMAIN)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PostingRef(_Model):
    """A reference to a posting from an email alert or the NAV feed.

    ``finn_url`` is shown to the user and never fetched.
    """

    source: Literal["nav", "finn_email"]
    title: str = Field(min_length=1)  # the job title; falls back to the headline if unknown
    headline: str | None = None  # the advertiser's ad headline (FINN email), for reference
    company: str = Field(min_length=1)
    location: str | None = None
    seen_at: datetime
    finn_url: HttpUrl | None = None
    source_id: str | None = None  # id in the source system, used to remove inactive ads
    search_name: str | None = None  # name of the saved search that produced it (FINN email)

    @field_validator("finn_url")
    @classmethod
    def _finn_url_must_be_finn(cls, v: HttpUrl | None) -> HttpUrl | None:
        if v is not None and not is_finn_host(v.host):
            raise ValueError("finn_url must point to finn.no")
        return v


class ResolvedPosting(_Model):
    """A posting whose full text location was found. ``text_url`` is never FINN."""

    ref: PostingRef
    text_url: HttpUrl
    resolver: str = Field(min_length=1)
    match_confidence: float = Field(ge=0.0, le=1.0)
    text_hash: str = Field(min_length=1)

    @field_validator("text_url")
    @classmethod
    def _text_url_not_finn(cls, v: HttpUrl) -> HttpUrl:
        if is_finn_host(urlparse(str(v)).hostname):
            raise ValueError("text_url must never be a FINN address")
        return v


class CleanPosting(_Model):
    """What the LLM sees: the requirements section and a short description."""

    requirements: str
    about: str = ""
    deadline: date | None = None
    salary_text: str | None = None
    language: str = Field(min_length=2, max_length=8)


class Assessment(_Model):
    """LLM output for one posting, validated against this schema."""

    score: int = Field(ge=1, le=10)
    category: str = Field(min_length=1)
    match: str = Field(max_length=400)
    gaps: list[str] = Field(default_factory=list, max_length=3)
    salary: str | None = None
    deadline: date | None = None
    senior_risk: bool = False
    prompt_version: str = Field(min_length=1)
    model: str = Field(min_length=1)


class Commute(_Model):
    """Travel time in minutes from home and from the planned home (Oslo)."""

    from_home_min: int = Field(ge=0)
    from_oslo_min: int = Field(ge=0)


class FeedbackTag(StrEnum):
    """Allowed feedback tags."""

    TOO_SENIOR = "too_senior"
    WRONG_LOCATION = "wrong_location"
    BORING_DOMAIN = "boring_domain"
    EXCITING = "exciting"
    SALARY_OK = "salary_ok"
    WRONG_POSTING = "wrong_posting"


class Feedback(_Model):
    """A thumbs up (+1) or down (-1) from the digest or the iPhone."""

    posting_id: str = Field(min_length=1)
    vote: Literal[1, -1]
    tags: list[FeedbackTag] = Field(default_factory=list)
    note: str | None = None


class SearchReport(_Model):
    """How many ads one alert listed versus how many the source says matched.

    FINN lists at most 30 ads per alert; ``total > listed`` means ads were lost.
    """

    search_name: str | None
    listed: int = Field(ge=0)
    total: int | None = Field(default=None, ge=0)
    sent_at: datetime | None = None  # when the alert was sent (timezone-aware)

    @property
    def truncated(self) -> bool:
        """True when the alert says more ads matched than it listed."""
        return self.total is not None and self.total > self.listed

    @property
    def warning(self) -> str | None:
        """Digest/push warning text, e.g. ``⚠ Utvikling: 30 of 41 listed``; None if complete."""
        if not self.truncated:
            return None
        return f"⚠ {self.search_name or 'unknown search'}: {self.listed} of {self.total} listed"


class SourceBatch(_Model):
    """What a ``Source`` delivers: active postings and ids that must be removed."""

    new: list[PostingRef] = Field(default_factory=list)
    inactive_ids: list[str] = Field(default_factory=list)
    search_reports: list[SearchReport] = Field(default_factory=list)


class ScoredPosting(_Model):
    """A new posting with its assessment (None if it could not be scored today)."""

    ref: PostingRef
    assessment: Assessment | None = None
    text_found: bool = False  # True if the score is based on the full ad, not only the title
    ad_url: str | None = None  # where the full ad was found (never finn.no); shown as a link


class MailNote(_Model):
    """A mail in the job inbox worth reading: who, what, why. Never any of its text (ADR-0008)."""

    key: str = Field(min_length=1)  # SHA-256 of the Message-ID
    sender: str
    subject: str
    why: str


class MailFindings(_Model):
    """Result of one inbox check: what to tell, and which mails were looked at."""

    notes: list[MailNote] = Field(default_factory=list)
    checked: list[str] = Field(default_factory=list)  # keys to mark as seen after delivery
    warning: str | None = None  # e.g. the Claude check failed; rule hits are still in notes


class DailyReport(_Model):
    """Everything a notifier may show for one daily run: derived data only, no posting text."""

    run_date: date
    items: list[ScoredPosting] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)  # truncation, limit; shown in push + digest
    problems: list[str] = Field(default_factory=list)  # health problems; shown in the digest
    n_dropped: int = 0  # new postings removed by the pre-filter
    unscored: bool = False  # True when scoring failed or hit the limit
    mail: list[MailNote] = Field(default_factory=list)  # job-inbox mail worth reading


class HealthAlert(_Model):
    """Something is broken; sent even when there are no postings."""

    problems: list[str] = Field(min_length=1)


class ScoringItem(_Model):
    """One posting as the scorer sees it: metadata plus the requirements text."""

    id: str = Field(min_length=1)
    title: str
    company: str
    location: str | None = None
    requirements: str
    about: str = ""  # short role description, optional (sent as `ab` when present)
    deadline: date | None = None


class ScoringResult(_Model):
    """Outcome of one scoring run: assessments, ids left unscored by the limit guard."""

    assessments: dict[str, Assessment] = Field(default_factory=dict)
    skipped_ids: list[str] = Field(default_factory=list)
    calls: int = 0


class LlmCall(_Model):
    """Usage record of one ``claude -p`` call (logged per run)."""

    purpose: str
    prompt_version: str
    model: str
    attempt: int
    ok: bool
    n_postings: int
    n_chars: int
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    duration_ms: int = 0
    cost_usd_list: float = 0.0
    error: str | None = None


class HttpResponse(_Model):
    """Minimal response returned by ``HttpClient``."""

    url: HttpUrl
    status: int
    body: str
    from_cache: bool = False
    etag: str | None = None  # the response's ETag header, if any (NAV feed change detection)


class ResolvedText(_Model):
    """A found ad: where it is, how sure we are, and the cleaned text for scoring.

    The text stays on this machine (local cache, max 30 days); only derived data leaves it.
    """

    resolved: ResolvedPosting
    clean: CleanPosting


class ResolutionResult(_Model):
    """Outcome of one resolver for one posting."""

    status: Literal["found", "ambiguous", "none"]
    text: ResolvedText | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class FilterDecision(_Model):
    """Pre-filter verdict; ``reason`` explains drops in the report."""

    keep: bool
    rule: str
    reason: str


PostingId = Annotated[str, Field(min_length=1)]

ALL_MODELS: tuple[type[BaseModel], ...] = (
    PostingRef,
    MailNote,
    MailFindings,
    ResolvedPosting,
    CleanPosting,
    Assessment,
    Commute,
    Feedback,
    ResolutionResult,
    ResolvedText,
    SearchReport,
    SourceBatch,
    ScoredPosting,
    DailyReport,
    HealthAlert,
    ScoringItem,
    ScoringResult,
)
