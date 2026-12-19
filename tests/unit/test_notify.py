from collections.abc import Mapping
from datetime import UTC, date, datetime
from email.message import EmailMessage

import pytest
from pydantic import SecretStr

from jobbsorterer.domain.interfaces import PolicyViolation
from jobbsorterer.domain.models import (
    Assessment,
    DailyReport,
    HealthAlert,
    HttpResponse,
    PostingRef,
    ScoredPosting,
    SearchReport,
)
from jobbsorterer.notify.digest_email import DigestEmailPublisher
from jobbsorterer.notify.ntfy import NtfyNotifier
from jobbsorterer.notify.smtp_mailer import SmtpMailer

TOPIC = "topic-SECRET-123"
NOW = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


def posting(n: int, score: int | None, title: str = "Data Engineer") -> ScoredPosting:
    ref = PostingRef(
        source="finn_email", title=f"{title} {n}", company=f"Firma {n}", location="Oslo",
        seen_at=NOW, finn_url=f"https://www.finn.no/{n}",  # type: ignore[arg-type]
        source_id=str(n),
    )  # fmt: skip
    a = None
    if score is not None:
        a = Assessment(
            score=score, category="data", match="Good match for data work",
            prompt_version="v001", model="m",
        )  # fmt: skip
    return ScoredPosting(ref=ref, assessment=a)


def trunc() -> str:
    w = SearchReport(search_name="Utvikling", listed=30, total=41).warning
    assert w
    return w


class FakePoster:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict[str, str]]] = []

    def post(self, url: str, body: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.sent.append((url, body, dict(headers or {})))
        return HttpResponse(url=url, status=200, body="")  # type: ignore[arg-type]


def report(**kw: object) -> DailyReport:
    items = [
        posting(1, 9),
        posting(2, 8),
        posting(3, 7),
        posting(4, 7),
        posting(5, 5),
        posting(6, 3),
    ]
    base: dict[str, object] = {"run_date": date(2026, 12, 19), "items": items,
                               "warnings": [trunc()]}  # fmt: skip
    return DailyReport.model_validate({**base, **kw})


def test_truncation_warning_text() -> None:
    assert trunc() == "⚠ Utvikling: 30 of 41 listed"
    assert SearchReport(search_name="X", listed=30, total=30).warning is None


def test_push_has_count_top3_links_and_warning() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).notify(report())
    url, body, headers = poster.sent[0]
    assert url == f"https://ntfy.sh/{TOPIC}"
    lines = body.splitlines()
    assert lines[0] == "4 new postings scored 7+ (of 6 new)"
    assert lines[1] == "1. 9 · Data Engineer 1 · Firma 1"
    assert lines[2] == "   https://www.finn.no/1"
    assert "4. " not in body  # only the top 3
    assert "⚠ Utvikling: 30 of 41 listed" in body
    assert headers["Click"] == "https://www.finn.no/1"
    assert all(ord(c) < 128 for k, v in headers.items() for c in k + v)  # headers stay ASCII


def test_push_contains_no_posting_text_or_assessment() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).notify(report())
    assert "Good match" not in poster.sent[0][1]


def test_push_when_unscored() -> None:
    poster = FakePoster()
    items = [posting(1, None)]
    NtfyNotifier(poster, SecretStr(TOPIC)).notify(report(items=items, unscored=True))
    assert poster.sent[0][1].startswith("1 new postings, NOT scored today")


def test_alert_is_high_priority() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).alert(HealthAlert(problems=["no FINN alerts today"]))
    _, body, headers = poster.sent[0]
    assert body == "⚠ no FINN alerts today"
    assert headers["Priority"] == "high"


# -- email ---------------------------------------------------------------------------------


class FakeSmtp:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def login(self, user: str, password: str) -> tuple[int, bytes]:
        return 235, b""

    def send_message(self, msg: EmailMessage) -> object:
        self.sent.append(msg)
        return {}

    def quit(self) -> tuple[int, bytes]:
        return 221, b""


def mailer(fake: FakeSmtp) -> SmtpMailer:
    return SmtpMailer("job@example.invalid", "pw", "main@example.invalid", lambda: fake)


def test_digest_contains_warning_scores_and_metadata_note() -> None:
    fake = FakeSmtp()
    DigestEmailPublisher(mailer(fake)).notify(report())
    msg = fake.sent[0]
    assert msg["To"] == "main@example.invalid"
    text = msg.get_body(("plain",)).get_content()  # type: ignore[union-attr]
    html = msg.get_body(("html",)).get_content()  # type: ignore[union-attr]
    assert "⚠ Utvikling: 30 of 41 listed" in text
    assert "Scored on email metadata only" in text
    assert text.index("9 · Data Engineer 1") < text.index("3 · Data Engineer 6")  # sorted
    assert "https://www.finn.no/1" in html


def test_digest_html_escapes_titles() -> None:
    fake = FakeSmtp()
    DigestEmailPublisher(mailer(fake)).notify(
        report(items=[posting(1, 8, title="<script>alert(1)</script>")])
    )
    html = fake.sent[0].get_body(("html",)).get_content()  # type: ignore[union-attr]
    assert "<script>" not in html


@pytest.mark.parametrize(
    "to",
    [
        "other@example.invalid",
        "main@example.invalid, other@example.invalid",
        "main@example.invalid\nBcc: x@example.invalid",
        "",
    ],
)
def test_smtp_refuses_any_other_recipient(to: str) -> None:
    fake = FakeSmtp()
    with pytest.raises(PolicyViolation):
        mailer(fake).send(to, "s", "t")
    assert fake.sent == []


def test_smtp_allows_the_configured_address_case_insensitively() -> None:
    fake = FakeSmtp()
    mailer(fake).send("MAIN@example.invalid", "s", "t")
    assert len(fake.sent) == 1


def test_digest_alert_goes_to_the_configured_address() -> None:
    fake = FakeSmtp()
    DigestEmailPublisher(mailer(fake)).alert(HealthAlert(problems=["x"]))
    assert fake.sent[0]["To"] == "main@example.invalid"


def test_test_push_has_a_neutral_title() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).send_test()
    _, body, headers = poster.sent[0]
    assert "problem" not in headers["Title"].lower()
    assert headers["Priority"] != "high"
