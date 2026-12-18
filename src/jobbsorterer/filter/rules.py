"""RuleFilter: table of hard rules from ``config/filters.yaml``.

What: decides keep/drop per posting and says which rule decided and why.
Why: every posting dropped here is a posting the LLM never sees (token economy).
Errors: ``ValueError`` if the config file is missing or invalid (fail early, never
silently filter with default rules).
"""

import re
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jobbsorterer.domain.models import CleanPosting, FilterDecision, PostingRef

_NUMBER_WORDS = {
    "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "sju": 7, "åtte": 8, "ni": 9, "ti": 10,
    "one": 1, "two": 2, "en": 1, "ett": 1, "to": 2,
}  # fmt: skip
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_YEARS = re.compile(
    _NUM + r"\s*(?:\+|[-–]\s*\d{1,2}|(?:to|til)\s+\d{1,2})?\s*(?:years?|yrs?|år|års)\b",
    re.IGNORECASE,
)
_EXPERIENCE = re.compile(r"\b(experience|erfaring|praksis)\b", re.IGNORECASE)
_SENTENCES = re.compile(r"[.;!?\n•·]+|\s[-–]\s")


class FilterConfig(BaseModel):
    """Validated contents of ``config/filters.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seniority_title_words: list[str]
    override_words: list[str]
    drop_min_years: int = Field(ge=1)
    preferred_cues: list[str]
    degree_alternative_cues: list[str]
    allowed_locations: list[str]
    remote_words: list[str]
    exclude_companies: list[str] = Field(default_factory=list)
    drop_past_deadline: bool = True


def load_filter_config(path: Path) -> FilterConfig:
    """Load and validate the YAML rules; raises ``ValueError`` if unusable."""
    try:
        return FilterConfig.model_validate(yaml.safe_load(path.read_text()))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"invalid filter config {path}: {exc}") from exc


def _words(words: list[str]) -> re.Pattern[str] | None:
    """Whole-word, case-insensitive alternation of ``words`` (None if empty)."""
    if not words:
        return None
    alt = "|".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w)(?:{alt})(?!\w)", re.IGNORECASE)


def _number(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token.lower()]


class RuleFilter:
    """``PreFilter`` implementation driven by ``FilterConfig``."""

    def __init__(self, config: FilterConfig, today: date) -> None:
        self._cfg = config
        self._today = today
        self._seniority = _words(config.seniority_title_words)
        self._override = _words(config.override_words)
        self._locations = _words(config.allowed_locations)
        self._remote = _words(config.remote_words)
        self._companies = _words(config.exclude_companies)
        self._preferred = _words(config.preferred_cues)
        self._degree_alt = _words(config.degree_alternative_cues)

    def decide(self, ref: PostingRef, posting: CleanPosting) -> FilterDecision:
        """Return keep/drop with the deciding rule and a reason."""
        cfg = self._cfg
        if cfg.drop_past_deadline and posting.deadline and posting.deadline < self._today:
            return _drop("deadline_passed", f"deadline {posting.deadline} is before {self._today}")
        if self._companies and (m := self._companies.search(ref.company)):
            return _drop("company_excluded", f"company matches {m.group(0)!r}")
        if not self._location_ok(ref.location):
            return _drop("location", f"{ref.location!r} is outside the Oslo area")

        text = f"{ref.title}\n{posting.requirements}\n{posting.about}"
        senior = self._seniority.search(ref.title) if self._seniority else None
        years = self._required_years(posting.requirements)
        too_many_years = years is not None and years >= cfg.drop_min_years
        override = self._override.search(text) if self._override else None

        if (senior or too_many_years) and override:
            return FilterDecision(
                keep=True,
                rule="override",
                reason=f"kept: {override.group(0)!r} overrides "
                + ("senior title" if senior else f"{years} years requirement"),
            )
        if senior:
            return _drop("seniority_title", f"title contains {senior.group(0)!r}")
        if too_many_years:
            return _drop("years_experience", f"requires {years}+ years of experience")
        return FilterDecision(keep=True, rule="pass", reason="no rule matched")

    def _location_ok(self, location: str | None) -> bool:
        if not location or not self._locations:
            return True  # unknown location: let the scorer and commute step decide
        if self._remote and self._remote.search(location):
            return True
        return self._locations.search(location) is not None

    def _required_years(self, requirements: str) -> int | None:
        """Highest lower-bound years of experience in a hard-requirement sentence."""
        found: list[int] = []
        for sentence in _SENTENCES.split(requirements):
            if not _EXPERIENCE.search(sentence):
                continue
            if self._preferred and self._preferred.search(sentence):
                continue
            has_or = re.search(r"\b(or|eller)\b", sentence, re.IGNORECASE)
            if has_or and self._degree_alt and self._degree_alt.search(sentence):
                continue
            found += [_number(m.group(1)) for m in _YEARS.finditer(sentence)]
        return max(found) if found else None


def _drop(rule: str, reason: str) -> FilterDecision:
    return FilterDecision(keep=False, rule=rule, reason=reason)
