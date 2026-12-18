"""ClaudeCodeScorer: scores all of today's postings in ONE ``claude -p`` call.

What: renders postings as compact JSON, calls the runner, validates the reply against a
strict schema (ids must match exactly), retries once on invalid output, then enforces
the experience cap in Python.
Why: subscription-only, token-frugal scoring (PLAN.md section 8). The cap is applied in
code so it holds however the model behaves.
Errors: ``ScoringLimitError`` on subscription limit, ``ScoringError`` if the output is
still invalid after the retry. Posting text is never logged.
"""

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jobbsorterer.domain.interfaces import ScoringError
from jobbsorterer.domain.models import Assessment, LlmCall, ScoringItem, ScoringResult
from jobbsorterer.scoring.prompt import render_items
from jobbsorterer.scoring.runner import LlmRunner, RunnerResult

EXPERIENCE_CAP = 5
_CAP_NOTE = f" Capped at {EXPERIENCE_CAP}/10: the posting requires professional experience."
_REQUIRED_NOTE = " The posting requires professional experience."
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LlmScore(BaseModel):
    """One item of the model's reply (short keys, see ``prompts/score/``)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    score: int = Field(ge=1, le=10)
    cat: str = Field(min_length=1, max_length=40)
    match: str = Field(max_length=800)
    gaps: list[str] = Field(default_factory=list, max_length=3)
    sal: str | None = None
    senior_risk: bool = False
    exp: bool = False


def parse_reply(text: str, expected_ids: Sequence[str]) -> list[LlmScore]:
    """Validate the reply: a JSON list, one item per expected id, nothing more.

    Raises ``ValueError`` describing the first problem.
    """
    try:
        raw: Any = json.loads(_FENCE.sub("", text.strip()))
    except json.JSONDecodeError as exc:
        raise ValueError(f"reply is not JSON: {exc.msg}") from None
    if not isinstance(raw, list):
        raise ValueError("reply is not a JSON list")
    try:
        scores = [LlmScore.model_validate(item) for item in raw]
    except ValidationError as exc:
        raise ValueError(f"item failed validation: {exc.errors()[0]['loc']}") from None
    got = [s.id for s in scores]
    if sorted(got) != sorted(expected_ids):
        raise ValueError("reply ids do not match the postings sent")
    return scores


def apply_experience_cap(score: LlmScore) -> tuple[int, str]:
    """Return (score, match text); cap at 5/10 with the reason if experience is required."""
    if not score.exp:
        return score.score, score.match[:400]
    if score.score > EXPERIENCE_CAP:
        note, final = _CAP_NOTE, EXPERIENCE_CAP
    else:
        note, final = _REQUIRED_NOTE, score.score
    return final, score.match[: 400 - len(note)].rstrip() + note


class ClaudeCodeScorer:
    """``Scorer`` backed by ``claude -p`` on the user's subscription."""

    def __init__(
        self,
        runner: LlmRunner,
        system_prompt: str,
        prompt_version: str,
        *,
        max_postings: int = 100,
        max_chars: int = 60_000,
        max_chars_per_posting: int = 4_000,
        usage_sink: Callable[[LlmCall], None] | None = None,
    ) -> None:
        self._runner = runner
        self._system = system_prompt
        self._version = prompt_version
        self._max_postings = max_postings
        self._max_chars = max_chars
        self._max_per_posting = max_chars_per_posting
        self._sink = usage_sink or (lambda _call: None)

    def score(self, items: Sequence[ScoringItem]) -> ScoringResult:
        """Score as many items as the caps allow in one call; the rest are skipped."""
        batch, skipped = self._apply_limits(items)
        if not batch:
            return ScoringResult(skipped_ids=skipped)
        payload = render_items(batch)
        ids = [i.id for i in batch]
        calls = 0
        last_problem = ""
        for attempt in (1, 2):
            calls += 1
            result = self._runner.run(self._system, payload)  # may raise ScoringLimitError
            try:
                scores = parse_reply(result.text, ids)
            except ValueError as exc:
                last_problem = str(exc)
                self._log(result, attempt, len(batch), len(payload), ok=False, error=last_problem)
                continue
            self._log(result, attempt, len(batch), len(payload), ok=True)
            return ScoringResult(
                assessments=self._to_assessments(scores, batch, result.model),
                skipped_ids=skipped,
                calls=calls,
            )
        raise ScoringError(f"invalid scorer output after one retry: {last_problem}")

    def _apply_limits(self, items: Sequence[ScoringItem]) -> tuple[list[ScoringItem], list[str]]:
        batch: list[ScoringItem] = []
        skipped: list[str] = []
        total = 0
        for item in items:
            trimmed = item.model_copy(
                update={"requirements": item.requirements[: self._max_per_posting]}
            )
            size = len(trimmed.requirements) + len(trimmed.title) + len(trimmed.company)
            if len(batch) >= self._max_postings or total + size > self._max_chars:
                skipped.append(item.id)
                continue
            batch.append(trimmed)
            total += size
        return batch, skipped

    def _to_assessments(
        self, scores: Sequence[LlmScore], batch: Sequence[ScoringItem], model: str
    ) -> dict[str, Assessment]:
        by_id = {i.id: i for i in batch}
        out: dict[str, Assessment] = {}
        for s in scores:
            final, match = apply_experience_cap(s)
            out[s.id] = Assessment(
                score=final,
                category=s.cat,
                match=match,
                gaps=s.gaps,
                salary=s.sal,
                deadline=by_id[s.id].deadline,
                senior_risk=s.senior_risk,
                prompt_version=self._version,
                model=model,
            )
        return out

    def _log(
        self,
        r: RunnerResult,
        attempt: int,
        n: int,
        chars: int,
        *,
        ok: bool,
        error: str | None = None,
    ) -> None:
        self._sink(
            LlmCall(
                purpose="score",
                prompt_version=self._version,
                model=r.model,
                attempt=attempt,
                ok=ok,
                n_postings=n,
                n_chars=chars,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                cache_creation_tokens=r.cache_creation_tokens,
                cache_read_tokens=r.cache_read_tokens,
                duration_ms=r.duration_ms,
                cost_usd_list=r.cost_usd_list,
                error=error,
            )
        )
