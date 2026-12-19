"""The daily run: FINN alerts -> new postings -> pre-filter -> one scoring call -> notify.

What: wires a ``Source``, the repository, a ``PreFilter``, a ``Scorer`` and Notifiers.
Why: one place decides what counts as a health problem and what the user is told.
Health problems (each sends an alert even with no postings): IMAP login failed or alert
unreadable, no FINN alert since 03:00 local time today, ``claude -p`` not logged in or failing.
Truncation (listed < N) and a hit subscription limit are warnings inside the report.
Until step 9 finds full texts, scoring sees only email metadata and the report says so.
Errors: ``run`` does not raise for expected failures; they become alerts and ``RunOutcome``.
"""

import logging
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
    ScoredPosting,
    ScoringItem,
    SourceBatch,
)
from jobbsorterer.sources.finn_email import FinnEmailError, FinnLoginError

log = logging.getLogger("jobbsorterer.pipeline")
OSLO = ZoneInfo("Europe/Oslo")
ALERTS_EXPECTED_AFTER = time(3, 0)  # FINN alerts arrive around 03:15-03:25 local time


class RunRepository(Protocol):
    """The repository methods the daily run uses."""

    def last_success_at(self) -> datetime | None: ...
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
    ) -> None:
        self._source = source
        self._repo = repo
        self._filter = prefilter
        self._scorer = scorer
        self._notifiers = notifiers
        self._now = now

    def run(self) -> RunOutcome:
        """Execute the run; expected failures become alerts, never exceptions."""
        out = RunOutcome()
        since = self._repo.last_success_at()  # before start_run: this run is not a success yet
        self._repo.start_run()
        batch = self._fetch(out)
        if batch is None:
            self._finish(out, "failed")
            return out
        today = self._now().astimezone(OSLO)
        if not self._alert_since_three(batch, today):
            out.problems.append("no FINN alerts today (none received since 03:00)")
        # Truncation only for alerts first processed in this run (not ones an earlier run saw).
        warnings = [
            w
            for r in batch.search_reports
            if (r.sent_at is None or since is None or r.sent_at > since) and (w := r.warning)
        ]
        fresh = [r for r in batch.new if r.source_id and not self._repo.has_seen(r, None)]
        out.n_new = len(fresh)
        kept, dropped = self._prefilter(fresh)
        items: list[ScoredPosting] = []
        unscored = False
        assessments: dict[str, Assessment] = {}
        if kept:
            try:
                result = self._scorer.score([self._item(r) for r in kept])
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
            items.append(ScoredPosting(ref=ref, assessment=assessment))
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
            alert = HealthAlert(problems=out.problems)
            self._deliver(out, lambda n: n.alert(alert))
        self._finish(out, "failed" if out.problems else "ok")
        return out

    # -- steps --------------------------------------------------------------

    def _fetch(self, out: RunOutcome) -> SourceBatch | None:
        try:
            return self._source.fetch_new()
        except FinnLoginError:
            out.problems.append("FINN mailbox: IMAP login failed (check the app password)")
        except FinnEmailError as exc:
            out.problems.append(f"FINN alerts unreadable, format may have changed: {exc}")
        except OSError as exc:
            out.problems.append(f"FINN mailbox unreachable ({type(exc).__name__})")
        alert = HealthAlert(problems=out.problems)
        self._deliver(out, lambda n: n.alert(alert))
        return None

    @staticmethod
    def _alert_since_three(batch: SourceBatch, today: datetime) -> bool:
        threshold = datetime.combine(today.date(), ALERTS_EXPECTED_AFTER, tzinfo=OSLO)
        return any(
            r.sent_at is not None and r.sent_at.astimezone(OSLO) >= threshold
            for r in batch.search_reports
        )

    def _prefilter(self, fresh: list[PostingRef]) -> tuple[list[PostingRef], list[PostingRef]]:
        kept: list[PostingRef] = []
        dropped: list[PostingRef] = []
        stub = CleanPosting(requirements="", language="no")  # email metadata only
        for ref in fresh:
            (kept if self._filter.decide(ref, stub).keep else dropped).append(ref)
        return kept, dropped

    @staticmethod
    def _item(ref: PostingRef) -> ScoringItem:
        return ScoringItem(
            id=ref.source_id or "",
            title=ref.title,
            company=ref.company,
            location=ref.location,
            requirements="",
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
