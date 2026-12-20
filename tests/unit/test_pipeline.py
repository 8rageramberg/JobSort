from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import pytest

from jobbsorterer.domain.interfaces import (
    ScoringAuthError,
    ScoringError,
    ScoringLimitError,
)
from jobbsorterer.domain.models import (
    Assessment,
    CleanPosting,
    DailyReport,
    FilterDecision,
    HealthAlert,
    PostingRef,
    ScoringItem,
    ScoringResult,
    SearchReport,
    SourceBatch,
)
from jobbsorterer.pipeline import OSLO, DailyRun, skip_reason
from jobbsorterer.sources.finn_email import FinnConnectionError, FinnEmailError, FinnLoginError

NOW = datetime(2026, 12, 19, 7, 30, tzinfo=OSLO)
ALERT_AT = datetime(2026, 12, 19, 3, 17, tzinfo=OSLO)


def ref(n: int, title: str = "Data Engineer") -> PostingRef:
    return PostingRef(
        source="finn_email", title=f"{title} {n}", company=f"Firma {n}", location="Oslo",
        seen_at=NOW, finn_url=f"https://www.finn.no/{n}",  # type: ignore[arg-type]
        source_id=str(n),
    )  # fmt: skip


def batch(refs: list[PostingRef], reports: list[SearchReport] | None = None) -> SourceBatch:
    default = [
        SearchReport(search_name="Data AI", listed=len(refs), total=len(refs), sent_at=ALERT_AT)
    ]
    return SourceBatch(new=refs, search_reports=default if reports is None else reports)


class FakeSource:
    """Returns/raises each result in turn; the last one repeats."""

    def __init__(self, result: SourceBatch | Exception | list[SourceBatch | Exception]) -> None:
        self.results = result if isinstance(result, list) else [result]
        self.calls = 0

    def fetch_new(self) -> SourceBatch:
        item = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return item


class FakeRepo:
    def __init__(self, seen: set[str] | None = None) -> None:
        self.seen = seen or set()
        self.last_ok: datetime | None = None
        self.failed_errors: set[str] = set()
        self.fetch_calls = 0
        self.saved: dict[str, Assessment | None] = {}
        self.status: str | None = None

    def last_success_at(self) -> datetime | None:
        return self.last_ok

    def failed_with_error_since(self, error: str, since: datetime) -> bool:
        return error in self.failed_errors

    def start_run(self) -> str:
        return "r"

    def finish_run(self, status: str, error: str | None = None) -> None:
        self.status = status

    def has_seen(self, ref: PostingRef, deadline: date | None) -> bool:
        return ref.title in self.seen

    def save(self, ref: PostingRef, deadline: date | None, assessment: Assessment | None) -> None:
        self.saved[ref.source_id or ""] = assessment


class FakeFilter:
    def decide(self, ref: PostingRef, posting: CleanPosting) -> FilterDecision:
        drop = "Senior" in ref.title
        return FilterDecision(keep=not drop, rule="x", reason="r")


class FakeScorer:
    def __init__(self, error: Exception | None = None, value: int = 8, skip: int = 0) -> None:
        self.error, self.value, self.skip, self.calls = error, value, skip, 0

    def score(self, items: Sequence[ScoringItem]) -> ScoringResult:
        self.calls += 1
        if self.error:
            raise self.error
        done = items[: len(items) - self.skip]
        a = {
            i.id: Assessment(
                score=self.value, category="c", match="m", prompt_version="v001", model="m"
            )
            for i in done
        }
        return ScoringResult(assessments=a, skipped_ids=[i.id for i in items[len(done) :]], calls=1)


class FakeNotifier:
    def __init__(self, fail: bool = False) -> None:
        self.reports: list[DailyReport] = []
        self.alerts: list[HealthAlert] = []
        self.fail = fail

    def notify(self, report: DailyReport) -> None:
        if self.fail:
            raise OSError("down")
        self.reports.append(report)

    def alert(self, alert: HealthAlert) -> None:
        if self.fail:
            raise OSError("down")
        self.alerts.append(alert)


def run(
    source: SourceBatch | Exception | list[SourceBatch | Exception],
    scorer: FakeScorer | None = None,
    repo: FakeRepo | None = None,
    notifiers: list[FakeNotifier] | None = None,
    now: datetime = NOW,
) -> tuple[FakeNotifier, FakeRepo, FakeScorer]:
    notifiers = notifiers or [FakeNotifier()]
    repo = repo or FakeRepo()
    scorer = scorer or FakeScorer()
    src = FakeSource(source)
    DailyRun(src, repo, FakeFilter(), scorer, notifiers, lambda: now, sleep=lambda _s: None).run()
    repo.fetch_calls = src.calls
    return notifiers[0], repo, scorer


def test_happy_path_scores_saves_and_notifies() -> None:
    n, repo, scorer = run(batch([ref(1), ref(2)]))
    assert scorer.calls == 1
    assert len(n.reports) == 1 and not n.alerts
    assert [i.assessment.score for i in n.reports[0].items if i.assessment] == [8, 8]
    assert set(repo.saved) == {"1", "2"}
    assert repo.status == "ok"


def test_seen_postings_are_not_scored_again() -> None:
    n, repo, scorer = run(batch([ref(1), ref(2)]), repo=FakeRepo(seen={"Data Engineer 1"}))
    assert [i.ref.source_id for i in n.reports[0].items] == ["2"]


def test_prefilter_drops_are_saved_but_not_scored() -> None:
    n, repo, scorer = run(batch([ref(1, "Senior Dev"), ref(2)]))
    assert [i.ref.source_id for i in n.reports[0].items] == ["2"]
    assert n.reports[0].n_dropped == 1
    assert repo.saved["1"] is None  # remembered so it is not seen again


def test_truncation_warning_in_report() -> None:
    reports = [SearchReport(search_name="Utvikling", listed=30, total=41, sent_at=ALERT_AT)]
    n, _, _ = run(batch([ref(1)], reports))
    assert "⚠ Utvikling: 30 of 41 listed" in n.reports[0].warnings
    assert not n.alerts  # a warning, not a health failure


def test_no_alert_since_three_sends_alert() -> None:
    old = [SearchReport(search_name="X", listed=1, total=1, sent_at=ALERT_AT - timedelta(days=1))]
    n, _, _ = run(batch([ref(1)], old))
    assert "no FINN alerts today" in n.alerts[0].problems[0]


def test_alert_at_two_fifty_nine_does_not_count() -> None:
    early = [SearchReport(search_name="X", listed=1, total=1,
                          sent_at=datetime(2026, 12, 19, 2, 59, tzinfo=OSLO))]  # fmt: skip
    n, _, _ = run(batch([], early))
    assert n.alerts


def test_alert_time_is_compared_in_oslo_time() -> None:
    utc = datetime(2026, 12, 19, 2, 17, tzinfo=UTC)  # 03:17 in Oslo (winter)
    n, _, _ = run(batch([ref(1)], [SearchReport(search_name="X", listed=1, total=1, sent_at=utc)]))
    assert not n.alerts


def test_zero_alerts_sends_alert_and_no_heartbeat() -> None:
    n, _, scorer = run(batch([], []))
    assert n.alerts and not n.reports and scorer.calls == 0


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (FinnLoginError("x"), "IMAP login failed"),
        (FinnEmailError("parse rate"), "unreadable"),
        (OSError("net"), "unreachable"),
    ],
)
def test_fetch_failures_send_alert_without_postings(error: Exception, text: str) -> None:
    n, repo, scorer = run(error)
    assert text in n.alerts[0].problems[0]
    assert not n.reports and scorer.calls == 0
    assert repo.status == "failed"


def test_claude_not_logged_in_sends_alert_and_unscored_report() -> None:
    n, repo, _ = run(batch([ref(1)]), FakeScorer(error=ScoringAuthError("not logged in")))
    assert "not logged in" in n.alerts[0].problems[0]
    assert n.reports[0].unscored
    assert repo.saved == {}  # nothing saved, so a later run can still score it


def test_other_scoring_error_sends_alert() -> None:
    n, _, _ = run(batch([ref(1)]), FakeScorer(error=ScoringError("bad json")))
    assert "scoring failed" in n.alerts[0].problems[0]


def test_limit_hit_is_a_warning_not_an_alert() -> None:
    n, _, _ = run(batch([ref(1)]), FakeScorer(error=ScoringLimitError("limit")))
    assert n.reports[0].unscored
    assert any("limit" in w for w in n.reports[0].warnings)
    assert not n.alerts


def test_size_cap_skips_are_reported() -> None:
    n, _, _ = run(batch([ref(1), ref(2), ref(3)]), FakeScorer(skip=1))
    assert any("not scored" in w for w in n.reports[0].warnings)


def test_one_failing_notifier_does_not_stop_the_other() -> None:
    bad, good = FakeNotifier(fail=True), FakeNotifier()
    run(batch([ref(1)]), notifiers=[bad, good])
    assert len(good.reports) == 1


def test_no_postings_but_alert_arrived_sends_zero_heartbeat() -> None:
    n, _, scorer = run(batch([]))
    assert scorer.calls == 0
    assert n.reports[0].items == []


def test_truncation_warnings_only_for_alerts_processed_in_this_run() -> None:
    old = SearchReport(search_name="Old", listed=30, total=45, sent_at=ALERT_AT - timedelta(days=1))
    new = SearchReport(search_name="New", listed=30, total=41, sent_at=ALERT_AT)
    repo = FakeRepo()
    repo.last_ok = ALERT_AT - timedelta(hours=20)  # yesterday's run already saw "Old"
    n, _, _ = run(batch([ref(1)], [old, new]), repo=repo)
    assert n.reports[0].warnings == ["⚠ New: 30 of 41 listed"]


def test_all_truncation_warnings_shown_on_the_first_run() -> None:
    old = SearchReport(search_name="Old", listed=30, total=45, sent_at=ALERT_AT - timedelta(days=1))
    new = SearchReport(search_name="New", listed=30, total=41, sent_at=ALERT_AT)
    n, _, _ = run(batch([ref(1)], [old, new]))  # no earlier successful run
    assert len(n.reports[0].warnings) == 2


def test_health_problems_are_in_the_report_too() -> None:
    n, _, _ = run(batch([ref(1)]), FakeScorer(error=ScoringAuthError("not logged in")))
    assert any("not logged in" in p for p in n.reports[0].problems)


def test_connection_drop_is_retried_and_then_succeeds() -> None:
    n, repo, _ = run([FinnConnectionError("x"), FinnConnectionError("x"), batch([ref(1)])])
    assert repo.fetch_calls == 3
    assert len(n.reports) == 1 and not n.alerts


def test_connection_drop_after_all_retries_alerts_once() -> None:
    n, repo, _ = run(FinnConnectionError("x"))
    assert repo.fetch_calls == 3
    assert "connection dropped" in n.alerts[0].problems[0]
    assert repo.status == "failed"


def test_login_failure_is_not_retried() -> None:
    _, repo, _ = run(FinnLoginError("x"))
    assert repo.fetch_calls == 1


def test_same_problem_is_not_alerted_twice_in_a_day() -> None:
    repo = FakeRepo()
    repo.failed_errors = {"FINN mailbox unreachable: the connection dropped (network?)"}
    n, _, _ = run(FinnConnectionError("x"), repo=repo)
    assert n.alerts == []  # an earlier run today already told the user


def test_an_unexpected_crash_becomes_an_alert_not_a_traceback() -> None:
    class Boom(FakeFilter):
        def decide(self, ref: PostingRef, posting: CleanPosting) -> FilterDecision:
            raise ValueError("boom")

    n, repo = FakeNotifier(), FakeRepo()
    out = DailyRun(FakeSource(batch([ref(1)])), repo, Boom(), FakeScorer(), [n], lambda: NOW).run()
    assert out.status == "failed"
    assert "crashed (ValueError)" in n.alerts[0].problems[0]
    assert repo.status == "failed"


def test_skip_reason_too_early_and_already_done() -> None:
    def at(h: int, m: int = 0) -> datetime:
        return datetime(2026, 12, 20, h, m, tzinfo=OSLO)

    assert skip_reason(at(3, 30), None) is not None  # before the alerts arrive
    assert skip_reason(at(13), None) is None  # first run of the day
    assert skip_reason(at(13), at(7, 31)) is not None  # already succeeded this morning
    assert skip_reason(at(13), at(2, 0) - timedelta(days=1)) is None  # only yesterday's success
    assert skip_reason(at(13), at(3, 59)) is None  # a success before 04:00 does not count
