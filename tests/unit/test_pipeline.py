from collections.abc import Sequence
from datetime import date, datetime, timedelta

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
    MailFindings,
    MailNote,
    PostingRef,
    ResolvedPosting,
    ResolvedText,
    ScoringItem,
    ScoringResult,
    SearchReport,
    SourceBatch,
)
from jobbsorterer.pipeline import OSLO, DailyRun, skip_reason
from jobbsorterer.sources.finn_email import FinnConnectionError, FinnEmailError, FinnLoginError

NOW = datetime(2026, 12, 19, 7, 30, tzinfo=OSLO)
ALERT_AT = datetime(2026, 12, 19, 3, 17, tzinfo=OSLO)
LAST = datetime(2026, 12, 19, 21, 30, tzinfo=OSLO)  # the last hourly trigger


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


def yesterday() -> list[SearchReport]:
    return [SearchReport(search_name="X", listed=1, total=1, sent_at=ALERT_AT - timedelta(days=1))]


def test_no_new_jobs_sends_nothing_and_ends_the_day() -> None:
    # Quiet day (no FINN alert today) or only already-seen ads: no notification at all.
    for source in (batch([], yesterday()), batch([], None)):
        n, repo, scorer = run(source)
        assert n.reports == [] and n.alerts == [] and scorer.calls == 0
        assert repo.status == "ok"  # a success: the remaining triggers today skip


def test_already_seen_postings_count_as_no_new_jobs() -> None:
    repo = FakeRepo()
    repo.seen = {ref(1).title}  # yesterday's run already handled this ad
    n, _, scorer = run(batch([ref(1)]), repo=repo)
    assert n.reports == [] and n.alerts == [] and scorer.calls == 0
    assert repo.status == "ok"


def test_no_alert_in_the_whole_window_is_a_real_problem() -> None:
    n, repo, _ = run(batch([], []))
    assert "no FINN alerts for 2 days" in n.alerts[0].problems[0]
    assert repo.status == "failed"


def test_leftover_postings_on_a_quiet_day_are_still_scored() -> None:
    n, repo, scorer = run(batch([ref(1)], yesterday()))
    assert scorer.calls == 1 and repo.status == "ok" and not n.alerts


def test_zero_alerts_sends_alert_and_no_heartbeat() -> None:
    n, _, scorer = run(batch([], []))
    assert n.alerts and not n.reports and scorer.calls == 0


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (FinnLoginError("x"), "IMAP login failed"),
        (FinnEmailError("parse rate"), "unreadable"),
    ],
)
def test_problems_that_do_not_pass_by_themselves_alert_at_once(error: Exception, text: str) -> None:
    n, repo, scorer = run(error)
    assert text in n.alerts[0].problems[0]
    assert not n.reports and scorer.calls == 0
    assert repo.status == "failed"


def test_claude_not_logged_in_is_told_once_in_the_report() -> None:
    n, repo, _ = run(batch([ref(1)]), FakeScorer(error=ScoringAuthError("not logged in")))
    assert len(n.reports) == 1 and n.alerts == []  # one notification, the problem rides along
    assert n.reports[0].unscored and "not logged in" in n.reports[0].problems[0]
    assert repo.saved == {}  # nothing saved, so a later run can still score it


def test_scoring_error_is_retried_silently_until_the_last_trigger() -> None:
    n, repo, _ = run(batch([ref(1)]), FakeScorer(error=ScoringError("bad json")))
    assert n.reports == [] and n.alerts == [] and repo.status == "failed"
    assert repo.saved == {}
    n2, _, _ = run(batch([ref(1)]), FakeScorer(error=ScoringError("bad json")), now=LAST)
    assert len(n2.reports) == 1 and n2.alerts == []
    assert "scoring failed" in n2.reports[0].problems[0] and n2.reports[0].unscored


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


@pytest.mark.parametrize("error", [FinnConnectionError("x"), OSError("net")])
def test_network_trouble_is_retried_silently_then_told_at_the_last_trigger(
    error: Exception,
) -> None:
    n, repo, _ = run(error)
    assert repo.fetch_calls in (1, 3) and n.alerts == [] and n.reports == []
    assert repo.status == "failed"  # not a success: the next hourly trigger tries again
    n2, _, _ = run(error, now=LAST)
    assert "unreachable" in n2.alerts[0].problems[0]


def test_login_failure_is_not_retried() -> None:
    _, repo, _ = run(FinnLoginError("x"))
    assert repo.fetch_calls == 1


def test_same_problem_is_not_alerted_twice_in_a_day() -> None:
    repo = FakeRepo()
    repo.failed_errors = {"FINN mailbox unreachable: the connection dropped (network?)"}
    n, _, _ = run(FinnConnectionError("x"), repo=repo)
    assert n.alerts == []  # an earlier run today already told the user


def test_an_unexpected_crash_is_retried_then_told_not_a_traceback() -> None:
    class Boom(FakeFilter):
        def decide(self, ref: PostingRef, posting: CleanPosting) -> FilterDecision:
            raise ValueError("boom")

    for now, told in ((NOW, False), (LAST, True)):
        n, repo = FakeNotifier(), FakeRepo()

        def clock(now: datetime = now) -> datetime:
            return now

        out = DailyRun(FakeSource(batch([ref(1)])), repo, Boom(), FakeScorer(), [n], clock).run()
        assert out.status == "failed" and repo.status == "failed"
        assert bool(n.alerts) is told
        if told:
            assert "crashed (ValueError)" in n.alerts[0].problems[0]


def test_skip_reason_too_early_and_already_done() -> None:
    def at(h: int, m: int = 0) -> datetime:
        return datetime(2026, 12, 20, h, m, tzinfo=OSLO)

    assert skip_reason(at(3, 30), None) is not None  # before the alerts arrive
    assert skip_reason(at(13), None) is None  # first run of the day
    assert skip_reason(at(13), at(7, 31)) is not None  # already succeeded this morning
    assert skip_reason(at(13), at(2, 0) - timedelta(days=1)) is None  # only yesterday's success
    assert skip_reason(at(13), at(3, 59)) is None  # a success before 04:00 does not count


def test_no_run_late_at_night_even_if_today_has_not_run() -> None:
    # Opening the laptop at 23:16 must not send a notification; tomorrow's run catches up.
    assert skip_reason(datetime(2026, 12, 26, 23, 16, tzinfo=OSLO), None) is not None
    assert skip_reason(datetime(2026, 12, 26, 21, 59, tzinfo=OSLO), None) is None


# -- step 9a: resolver wiring ------------------------------------------------------------------


class RecordingScorer(FakeScorer):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[ScoringItem] = []

    def score(self, items: Sequence[ScoringItem]) -> ScoringResult:
        self.items = list(items)
        return super().score(items)


class FakeResolving:
    def __init__(self, texts: dict[str, str], warnings: list[str] | None = None) -> None:
        self.texts, self.warnings, self.prepared = texts, warnings or [], 0

    def prepare(self) -> list[str]:
        self.prepared += 1
        return self.warnings

    def resolve(self, ref: PostingRef) -> ResolvedText | None:
        req = self.texts.get(ref.source_id or "")
        if req is None:
            return None
        resolved = ResolvedPosting(
            ref=ref, text_url="https://arbeidsplassen.nav.no/stillinger/stilling/x",  # type: ignore[arg-type]
            resolver="nav", match_confidence=0.95, text_hash="h",
        )  # fmt: skip
        clean = CleanPosting(requirements=req, deadline=date(2027, 1, 15), language="nb")
        return ResolvedText(resolved=resolved, clean=clean)


def run_with_resolver(
    refs: list[PostingRef], resolving: FakeResolving, flt: object | None = None
) -> tuple[FakeNotifier, RecordingScorer, FakeRepo]:
    n, repo, scorer = FakeNotifier(), FakeRepo(), RecordingScorer()
    DailyRun(
        FakeSource(batch(refs)), repo, flt or FakeFilter(), scorer, [n],  # type: ignore[arg-type]
        lambda: NOW, sleep=lambda _s: None, resolver=resolving,
    ).run()  # fmt: skip
    return n, scorer, repo


def test_resolved_text_reaches_the_scorer_and_the_report() -> None:
    n, scorer, _ = run_with_resolver([ref(1), ref(2)], FakeResolving({"1": "Krav: Python"}))
    by_id = {i.id: i for i in scorer.items}
    assert by_id["1"].requirements == "Krav: Python" and by_id["1"].deadline == date(2027, 1, 15)
    assert by_id["2"].requirements == ""  # not found: metadata only
    items = {i.ref.source_id: i for i in n.reports[0].items}
    assert items["1"].text_found and items["1"].ad_url and not items["2"].text_found


def test_prefilter_now_sees_the_ad_text() -> None:
    from pathlib import Path

    from jobbsorterer.filter.rules import RuleFilter, load_filter_config

    flt = RuleFilter(load_filter_config(Path("config/filters.yaml")), date(2026, 12, 20))
    text = "Du har minst 5 års erfaring med Java."
    n, scorer, _ = run_with_resolver([ref(1), ref(2)], FakeResolving({"1": text}), flt)
    assert [i.id for i in scorer.items] == ["2"]  # ad 1 needs 5 years: dropped before scoring
    assert n.reports[0].n_dropped == 1


def test_resolver_warnings_go_into_the_report() -> None:
    n, _, _ = run_with_resolver([ref(1)], FakeResolving({}, ["⚠ NAV index not refreshed today"]))
    assert "⚠ NAV index not refreshed today" in n.reports[0].warnings


def test_resolver_is_not_used_when_there_is_nothing_new() -> None:
    resolving = FakeResolving({})
    run_with_resolver([], resolving)
    assert resolving.prepared == 0


def test_network_must_be_up_twice_in_a_row_before_the_run_starts() -> None:
    from jobbsorterer.run import network_ready

    # up, down (wifi drops right after wake), up, up -> ready only after the last two
    pattern = iter([True, False, True, True])
    checks: list[str] = []

    def connect(host: str, port: int) -> None:
        checks.append(host)
        if not next(pattern):
            raise OSError("no route")

    sleeps: list[float] = []
    assert network_ready((("a", 1),), 600, 20, sleeps.append, connect) is True
    assert len(checks) == 4 and sleeps == [20, 10, 20]


def test_network_that_never_settles_gives_up_quietly() -> None:
    from jobbsorterer.run import network_ready

    def down(host: str, port: int) -> None:
        raise OSError("no route")

    sleeps: list[float] = []
    assert network_ready((("a", 1),), 30, 20, sleeps.append, down) is False
    assert sum(sleeps) >= 30  # it really waited before giving up


def test_every_target_must_answer_not_just_one() -> None:
    from jobbsorterer.run import network_ready

    def only_mail(host: str, port: int) -> None:
        if host != "mail":
            raise OSError("no route")

    assert network_ready((("mail", 1), ("claude", 2)), 20, 20, lambda _s: None, only_mail) is False


class FlakyScorer(FakeScorer):
    """Fails with ``error`` for the first ``failures`` calls, then scores normally."""

    def __init__(self, failures: int, error: Exception) -> None:
        super().__init__()
        self.failures, self.flaky_error = failures, error

    def score(self, items: Sequence[ScoringItem]) -> ScoringResult:
        if self.calls < self.failures:
            self.calls += 1
            raise self.flaky_error
        return super().score(items)


def run_flaky(
    scorer: FakeScorer, now: datetime = NOW
) -> tuple[FakeNotifier, FakeRepo, list[float]]:
    sleeps: list[float] = []
    n, repo = FakeNotifier(), FakeRepo()
    DailyRun(
        FakeSource(batch([ref(1)])), repo, FakeFilter(), scorer, [n], lambda: now,
        sleep=sleeps.append,
    ).run()  # fmt: skip
    return n, repo, sleeps


def test_scoring_failure_right_after_wake_is_retried_and_succeeds_without_alert() -> None:
    n, repo, sleeps = run_flaky(FlakyScorer(2, ScoringError("claude -p error (exit 1): offline")))
    assert not n.alerts and not n.reports[0].unscored
    assert n.reports[0].items and repo.status == "ok"
    assert len(sleeps) == 2 and all(s >= 60 for s in sleeps)  # real pauses between attempts


def test_scoring_failure_that_persists_is_told_with_the_cause_at_the_last_trigger() -> None:
    scorer = FlakyScorer(99, ScoringError("claude -p error (exit 1): offline"))
    n, repo, sleeps = run_flaky(scorer, now=LAST)
    assert scorer.calls == 3 and len(sleeps) == 2
    assert n.alerts == [] and "offline" in n.reports[0].problems[0] and n.reports[0].unscored
    assert repo.saved == {}  # nothing saved, so the next hourly run scores them


def test_auth_and_limit_errors_are_not_retried() -> None:
    for err in (ScoringAuthError("not logged in"), ScoringLimitError("limit")):
        scorer = FlakyScorer(99, err)
        _, _, sleeps = run_flaky(scorer)
        assert scorer.calls == 1 and sleeps == []


# -- job-inbox watch (ADR-0008) -----------------------------------------------------------------


class FakeMail:
    def __init__(self, notes: int = 1, error: Exception | None = None) -> None:
        self.findings = MailFindings(
            notes=[
                MailNote(key=f"k{i}", sender="S", subject="Subj", why="w") for i in range(notes)
            ],
            checked=["k0", "k-other"],
        )
        self.error = error
        self.marked: list[list[str]] = []

    def find(self) -> MailFindings:
        if self.error:
            raise self.error
        return self.findings

    def mark_seen(self, findings: MailFindings) -> None:
        self.marked.append(findings.checked)


def run_mail(
    source: SourceBatch | Exception, mail: FakeMail, scorer: FakeScorer | None = None,
    now: datetime = NOW,
) -> tuple[FakeNotifier, FakeRepo]:  # fmt: skip
    n, repo = FakeNotifier(), FakeRepo()
    DailyRun(FakeSource(source), repo, FakeFilter(), scorer or FakeScorer(), [n], lambda: now,
             sleep=lambda _s: None, mail=mail).run()  # fmt: skip
    return n, repo


def test_important_mail_alone_is_worth_the_one_notification() -> None:
    mail = FakeMail(notes=1)
    n, repo = run_mail(batch([], yesterday()), mail)  # quiet FINN day
    assert len(n.reports) == 1 and n.reports[0].mail[0].subject == "Subj"
    assert repo.status == "ok" and mail.marked == [["k0", "k-other"]]  # told once


def test_mail_rides_along_with_the_job_report() -> None:
    mail = FakeMail(notes=2)
    n, _ = run_mail(batch([ref(1)]), mail)
    assert len(n.reports) == 1 and len(n.reports[0].mail) == 2 and n.reports[0].items


def test_quiet_day_and_no_important_mail_sends_nothing_but_marks_mail_seen() -> None:
    mail = FakeMail(notes=0)
    n, repo = run_mail(batch([], yesterday()), mail)
    assert n.reports == [] and repo.status == "ok" and mail.marked == [["k0", "k-other"]]


def test_mail_is_not_marked_seen_when_the_run_retries_silently() -> None:
    mail = FakeMail(notes=1)
    n, repo = run_mail(batch([ref(1)]), mail, FakeScorer(error=ScoringError("offline")))
    assert n.reports == [] and repo.status == "failed"
    assert mail.marked == []  # the next trigger tells it


def test_inbox_check_failure_is_a_warning_never_a_failed_run() -> None:
    n, repo = run_mail(batch([ref(1)]), FakeMail(error=OSError("imap down")))
    assert repo.status == "ok" and not n.alerts
    assert any("Could not check the job inbox" in w for w in n.reports[0].warnings)
