"""The daily run: FINN alerts -> new postings -> pre-filter -> one scoring call -> notify.

What: wires a ``Source``, the repository, a ``PreFilter``, a ``Scorer`` and Notifiers.
Why: one place decides what counts as a health problem and what the user is told.
Health problems (each sends an alert even with no postings): IMAP login failed or alert
unreadable, no FINN alert since 03:00 local time today, ``claude -p`` not logged in or failing.
Truncation (listed < N) and a hit subscription limit are warnings inside the report.
Until step 9 finds full texts, scoring sees only email metadata and the report says so.
Errors: ``run`` does not raise for expected failures; they become alerts and ``RunOutcome``.
"""

import contextlib
import logging
import time as time_module
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

from jobbsorterer.domain.interfaces import (
    Notifier,
    PolicyViolation,
    PreFilter,
    Scorer,
    ScoringAuthError,
    ScoringError,
    ScoringLimitError,
    Source,
)
from jobbsorterer.domain.models import (
    Assessment,
    CleanPosting,
    DailyReport,
    HealthAlert,
    PostingRef,
    ResolvedText,
    ScoredPosting,
    ScoringItem,
    ScoringResult,
    SourceBatch,
)
from jobbsorterer.sources.finn_email import (
    FinnConnectionError,
    FinnEmailError,
    FinnLoginError,
)

log = logging.getLogger("jobbsorterer.pipeline")
OSLO = ZoneInfo("Europe/Oslo")
QUIET_DAY_AFTER = time(12, 0)  # no alert by noon: call it a quiet day, say so once
ALERTS_EXPECTED_AFTER = time(3, 0)  # FINN alerts arrive around 03:15-03:25 local time
EARLIEST_RUN = time(4, 0)  # a run before this would only find yesterday's alerts
FETCH_ATTEMPTS = 3
FETCH_RETRY_WAIT_S = 30.0
SCORE_ATTEMPTS = 3
SCORE_RETRY_WAIT_S = 90.0  # the wifi is often not usable for a minute after the laptop wakes


def skip_reason(now: datetime, last_success: datetime | None) -> str | None:
    """Why a scheduled trigger should do nothing, or None if the run should go ahead.

    The job is triggered hourly (and at login) so it runs soon after the Mac wakes; this guard
    makes the extra triggers harmless: too early for the day's alerts, or already done today.
    """
    local = now.astimezone(OSLO)
    if local.time() < EARLIEST_RUN:
        return "too early: the day's FINN alerts arrive around 03:15-03:25"
    day_start = datetime.combine(local.date(), EARLIEST_RUN, tzinfo=OSLO)
    if last_success is not None and last_success.astimezone(OSLO) >= day_start:
        return "already ran successfully today"
    return None


class Resolving(Protocol):
    """What the daily run needs from the resolver chain (``resolve.chain.ResolverChain``)."""

    def prepare(self) -> list[str]: ...
    def resolve(self, ref: PostingRef) -> ResolvedText | None: ...


class RunRepository(Protocol):
    """The repository methods the daily run uses."""

    def last_success_at(self) -> datetime | None: ...
    def failed_with_error_since(self, error: str, since: datetime) -> bool: ...
    def start_run(self) -> str: ...
    def finish_run(self, status: str, error: str | None = None) -> None: ...
    def has_seen(self, ref: PostingRef, deadline: date | None) -> bool: ...
    def save(
        self, ref: PostingRef, deadline: date | None, assessment: Assessment | None
    ) -> None: ...


@dataclass
class RunOutcome:
    """What happened, for the exit code and the report."""

    status: str = "ok"
    n_new: int = 0
    n_scored: int = 0
    problems: list[str] = field(default_factory=list)
    delivery_failures: int = 0
    delivered: int = 0


class DailyRun:
    """One daily run. Construct with fakes in tests."""

    def __init__(
        self,
        source: Source,
        repo: RunRepository,
        prefilter: PreFilter,
        scorer: Scorer,
        notifiers: Sequence[Notifier],
        now: Callable[[], datetime] = lambda: datetime.now(OSLO),
        sleep: Callable[[float], None] = time_module.sleep,
        retry_wait_s: float = FETCH_RETRY_WAIT_S,
        resolver: Resolving | None = None,
    ) -> None:
        self._resolver = resolver
        self._source = source
        self._repo = repo
        self._filter = prefilter
        self._scorer = scorer
        self._notifiers = notifiers
        self._now = now
        self._sleep = sleep
        self._retry_wait = retry_wait_s

    def _score_with_retries(self, items: Sequence[ScoringItem]) -> ScoringResult:
        """Score; on a plain scoring failure (flaky network after wake) wait and try again.

        Auth and limit errors are not retried: waiting does not fix them.
        """
        for attempt in range(SCORE_ATTEMPTS):
            try:
                return self._scorer.score(items)
            except (ScoringAuthError, ScoringLimitError):
                raise
            except ScoringError as exc:
                if attempt == SCORE_ATTEMPTS - 1:
                    raise
                log.warning("scoring attempt %d failed: %s", attempt + 1, exc)
                self._sleep(SCORE_RETRY_WAIT_S)
        raise AssertionError("unreachable")

    def run(self) -> RunOutcome:
        """Execute the run; failures become alerts, never a silent crash."""
        out = RunOutcome()
        try:
            return self._run(out)
        except Exception as exc:  # last resort: tell the user instead of dying with a traceback
            log.error("daily run crashed: %s", type(exc).__name__)
            out.problems.append(f"the daily run crashed ({type(exc).__name__}); see data/logs")
            out.status = "failed"
            alert = HealthAlert(problems=list(out.problems))
            self._send_alert(out, alert)
            with contextlib.suppress(Exception):
                self._repo.finish_run("failed", "; ".join(out.problems))
            return out

    def _run(self, out: RunOutcome) -> RunOutcome:
        since = self._repo.last_success_at()  # before start_run: this run is not a success yet
        self._repo.start_run()
        batch = self._fetch(out)
        if batch is None:
            self._finish(out, "failed")
            return out
        today = self._now().astimezone(OSLO)
        alert_today = self._alert_since_three(batch, today)
        if not batch.search_reports:  # nothing in the whole lookback window: likely broken
            out.problems.append(
                "no FINN alerts for 2 days: check that the FINN searches and email alerts "
                "still exist (normal only on quiet holidays)"
            )
        # Truncation only for alerts first processed in this run (not ones an earlier run saw).
        warnings = [
            w
            for r in batch.search_reports
            if (r.sent_at is None or since is None or r.sent_at > since) and (w := r.warning)
        ]
        fresh = [r for r in batch.new if r.source_id and not self._repo.has_seen(r, None)]
        out.n_new = len(fresh)
        if batch.search_reports and not alert_today and not fresh:
            # FINN sends an alert only when something new matches: a quiet day, not a fault.
            if today.time() < QUIET_DAY_AFTER:
                self._finish(out, "waiting")  # not a success: the next trigger checks again
                return out
            warnings.append(
                "No FINN alert today: FINN only emails when a search has new ads "
                "(quiet day). Nothing to score."
            )
        texts: dict[str, ResolvedText] = {}
        if self._resolver is not None and fresh:
            warnings += self._resolver.prepare()
            for ref in fresh:
                if found := self._resolver.resolve(ref):
                    texts[ref.source_id or ""] = found
        kept, dropped = self._prefilter(fresh, texts)
        items: list[ScoredPosting] = []
        unscored = False
        assessments: dict[str, Assessment] = {}
        if kept:
            try:
                result = self._score_with_retries(
                    [self._item(r, texts.get(r.source_id or "")) for r in kept]
                )
                assessments = result.assessments
                if result.skipped_ids:
                    warnings.append(
                        f"⚠ {len(result.skipped_ids)} postings not scored (size cap); "
                        "they stay unscored and are not retried"
                    )
            except ScoringLimitError:
                unscored = True
                warnings.append("⚠ Claude subscription limit reached; scoring skipped today")
            except ScoringAuthError as exc:
                unscored = True
                out.problems.append(str(exc))
            except ScoringError as exc:
                unscored = True
                out.problems.append(f"scoring failed: {exc}")
        for ref in kept:
            assessment = assessments.get(ref.source_id or "")
            text = texts.get(ref.source_id or "")
            items.append(
                ScoredPosting(
                    ref=ref,
                    assessment=assessment,
                    text_found=text is not None,
                    ad_url=str(text.resolved.text_url) if text else None,
                )
            )
            if assessment is not None or not unscored:
                self._repo.save(ref, None, assessment)
        for ref in dropped:
            self._repo.save(ref, None, None)  # remembered, so it is not looked at again
        out.n_scored = sum(1 for i in items if i.assessment is not None)
        report = DailyReport(
            run_date=today.date(),
            items=items,
            warnings=warnings,
            problems=list(out.problems),
            n_dropped=len(dropped),
            unscored=unscored,
        )
        if batch.search_reports:  # no heartbeat when nothing arrived at all
            self._deliver(out, lambda n: n.notify(report))
        if out.problems:
            self._send_alert(out, HealthAlert(problems=out.problems))
        self._finish(out, "failed" if out.problems else "ok")
        return out

    # -- steps --------------------------------------------------------------

    def _fetch(self, out: RunOutcome) -> SourceBatch | None:
        problem: str | None = None
        for attempt in range(1, FETCH_ATTEMPTS + 1):
            try:
                return self._source.fetch_new()
            except FinnConnectionError:
                problem = "FINN mailbox unreachable: the connection dropped (network?)"
                if attempt < FETCH_ATTEMPTS:
                    self._sleep(self._retry_wait)  # e.g. Wi-Fi not up yet right after wake
                    continue
            except FinnLoginError:
                problem = "FINN mailbox: IMAP login failed (check the app password)"
            except FinnEmailError as exc:
                problem = f"FINN alerts unreadable, format may have changed: {exc}"
            except OSError as exc:
                problem = f"FINN mailbox unreachable ({type(exc).__name__})"
            break
        if problem:
            out.problems.append(problem)
        self._send_alert(out, HealthAlert(problems=out.problems))
        return None

    def _send_alert(self, out: RunOutcome, alert: HealthAlert) -> None:
        """Alert, but not again for the same problem if an earlier run today already did."""
        day_start = datetime.combine(self._now().astimezone(OSLO).date(), EARLIEST_RUN, tzinfo=OSLO)
        if self._repo.failed_with_error_since("; ".join(alert.problems), day_start):
            log.info("alert suppressed: same problem already reported today")
            return
        self._deliver(out, lambda n: n.alert(alert))

    @staticmethod
    def _alert_since_three(batch: SourceBatch, today: datetime) -> bool:
        threshold = datetime.combine(today.date(), ALERTS_EXPECTED_AFTER, tzinfo=OSLO)
        return any(
            r.sent_at is not None and r.sent_at.astimezone(OSLO) >= threshold
            for r in batch.search_reports
        )

    def _prefilter(
        self, fresh: list[PostingRef], texts: dict[str, ResolvedText]
    ) -> tuple[list[PostingRef], list[PostingRef]]:
        kept: list[PostingRef] = []
        dropped: list[PostingRef] = []
        stub = CleanPosting(requirements="", language="no")  # email metadata only
        for ref in fresh:
            found = texts.get(ref.source_id or "")
            clean = found.clean if found else stub
            (kept if self._filter.decide(ref, clean).keep else dropped).append(ref)
        return kept, dropped

    @staticmethod
    def _item(ref: PostingRef, found: ResolvedText | None) -> ScoringItem:
        clean = found.clean if found else None
        return ScoringItem(
            id=ref.source_id or "",
            title=ref.title,
            company=ref.company,
            location=ref.location,
            requirements=clean.requirements if clean else "",
            about=clean.about if clean else "",
            deadline=clean.deadline if clean else None,
        )

    def _deliver(self, out: RunOutcome, send: Callable[[Notifier], None]) -> None:
        for notifier in self._notifiers:
            try:
                send(notifier)
                out.delivered += 1
            except (OSError, PolicyViolation) as exc:
                out.delivery_failures += 1
                # Class name only: messages from some libraries can contain URLs or secrets.
                log.warning(
                    "delivery failed: %s via %s", type(exc).__name__, type(notifier).__name__
                )

    def _finish(self, out: RunOutcome, status: str) -> None:
        out.status = status
        self._repo.finish_run(status, "; ".join(out.problems) or None)
