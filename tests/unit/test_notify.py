import json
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


def posting(
    n: int,
    score: int | None,
    title: str = "Data Engineer",
    match: str = "LLM eval in the research team, open to grads. Second sentence. Third one.",
    gaps: list[str] | None = None,
    deadline: date | None = None,
    location: str | None = "Oslo",
) -> ScoredPosting:
    ref = PostingRef(
        source="finn_email", title=f"{title} {n}", company=f"Firma {n}", location=location,
        seen_at=NOW, finn_url=f"https://www.finn.no/{n}",  # type: ignore[arg-type]
        source_id=str(n), headline="Ad headline that must never be shown",
    )  # fmt: skip
    a = None
    if score is not None:
        a = Assessment(
            score=score, category="data", match=match, gaps=gaps or [],
            deadline=deadline, prompt_version="v001", model="m",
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
                               "warnings": [trunc()], "n_dropped": 19}  # fmt: skip
    return DailyReport.model_validate({**base, **kw})


def push(rep: DailyReport, digest_in_mail: bool = True) -> dict[str, object]:
    return NtfyNotifier(FakePoster(), SecretStr(TOPIC), digest_in_mail=digest_in_mail).render(rep)


def test_truncation_warning_text() -> None:
    assert trunc() == "⚠ Utvikling: 30 of 41 listed"
    assert SearchReport(search_name="X", listed=30, total=30).warning is None


def test_push_title_carries_the_news_and_priority_high_for_nine() -> None:
    p = push(report())
    assert p["title"] == "Jobbradar · 4 strong matches"
    assert p["priority"] == 4  # a 9 is present


def test_push_priority_default_without_nine_and_singular() -> None:
    p = push(report(items=[posting(1, 8), posting(2, 5)]))
    assert p["title"] == "Jobbradar · 1 strong match"
    assert p["priority"] == 3


def test_push_no_strong_matches_is_low_priority() -> None:
    p = push(report(items=[posting(1, 6), posting(2, 3)], warnings=[]))
    assert p["title"] == "Jobbradar · no strong matches today"
    assert p["priority"] == 2
    assert p["message"] == "2 scored · 19 filtered · digest in mail"
    assert "actions" not in p


def test_push_items_why_line_footer_and_buttons() -> None:
    p = push(report())
    lines = str(p["message"]).splitlines()
    assert lines[0] == "9  Data Engineer 1 · Firma 1 · Oslo"
    assert lines[1] == "   LLM eval in the research team, open to…"  # max 8 words
    assert lines[2] == "8  Data Engineer 2 · Firma 2 · Oslo"
    assert "7  Data Engineer 4" not in str(p["message"])  # only the top 3
    assert "⚠ Utvikling: 30 of 41 listed" in lines
    assert lines[-1] == "6 scored · 19 filtered · digest in mail"
    assert p["actions"] == [
        {"action": "view", "label": "Open Firma 1", "url": "https://www.finn.no/1"},
        {"action": "view", "label": "Open Firma 2", "url": "https://www.finn.no/2"},
        {"action": "view", "label": "Open Firma 3", "url": "https://www.finn.no/3"},
    ]
    assert "finn.no" not in str(p["message"])  # no raw links in the text


def test_push_uses_job_title_never_the_headline() -> None:
    assert "headline" not in str(push(report())).lower().replace("ad headline", "AD")
    assert "Ad headline" not in str(push(report()))


def test_push_without_digest_does_not_claim_one() -> None:
    assert "digest" not in str(push(report(), digest_in_mail=False)["message"])


def test_push_has_no_posting_text_beyond_the_why_line() -> None:
    p = push(report())
    assert "Second sentence" not in str(p["message"])


def test_push_unscored() -> None:
    p = push(report(items=[posting(1, None)], unscored=True))
    assert p["title"] == "Jobbradar · 1 new, not scored"
    assert p["priority"] == 3


def test_push_is_json_to_the_server_root_with_topic_in_body() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).notify(report())
    url, body, headers = poster.sent[0]
    assert url == "https://ntfy.sh/"  # the secret topic is never in the URL
    assert headers == {"Content-Type": "application/json"}
    assert json.loads(body)["topic"] == TOPIC


def test_alert_is_high_priority_and_says_problem() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).alert(HealthAlert(problems=["no FINN alerts today"]))
    data = json.loads(poster.sent[0][1])
    assert data["title"] == "Jobbradar problem"
    assert data["message"] == "⚠ no FINN alerts today"
    assert data["priority"] == 4


def test_test_push_has_a_neutral_title() -> None:
    poster = FakePoster()
    NtfyNotifier(poster, SecretStr(TOPIC)).send_test()
    data = json.loads(poster.sent[0][1])
    assert data["title"] == "Jobbradar test"
    assert "problem" not in data["title"].lower() and data["priority"] < 3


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


def digest(rep: DailyReport) -> tuple[str, str, str]:
    return DigestEmailPublisher(mailer(FakeSmtp())).render(rep)


def sample_report() -> DailyReport:
    return report(
        items=[
            posting(1, 9, gaps=["Kubernetes", "Rust"], deadline=date(2027, 1, 15)),
            posting(2, 7),
            posting(3, 6),
            posting(4, 5, location=None),
            posting(5, 3),
            posting(6, 2),
        ],
        problems=["no FINN alerts today (none received since 03:00)"],
    )


def test_digest_subject_sections_and_order() -> None:
    subject, text, _ = digest(sample_report())
    assert subject == "Jobbradar 2026-12-19: 2 strong matches"
    assert text.index("STRONG (7+) (2)") < text.index("MAYBE (5-6) (2)")
    assert text.index("9  Data Engineer 1") < text.index("7  Data Engineer 2")
    assert "2 more scored below 5 · 19 filtered" in text
    assert "3  Data Engineer 5" not in text  # the rest is only counted


def test_digest_warnings_on_top_only_when_present() -> None:
    _, text, _ = digest(sample_report())
    assert text.index("⚠ no FINN alerts today") < text.index("STRONG")
    assert text.index("⚠ Utvikling: 30 of 41 listed") < text.index("STRONG")
    _, clean, _ = digest(report(warnings=[], problems=[]))
    assert "⚠" not in clean


def test_digest_item_has_all_fields() -> None:
    _, text, html = digest(sample_report())
    first = text[text.index("9  Data Engineer 1") : text.index("7  Data Engineer 2")]
    assert "Firma 1 · Oslo · deadline 2027-01-15" in first
    assert "LLM eval in the research team, open to grads. Second sentence." in first
    assert "Third one" not in first  # two sentences
    assert "Gaps: Kubernetes; Rust" in first
    assert "https://www.finn.no/1" in first
    assert 'href="https://www.finn.no/1"' in html
    assert "Ad headline" not in text


def test_digest_note_about_metadata_at_the_bottom() -> None:
    _, text, _ = digest(sample_report())
    assert text.rstrip().endswith("until the full posting text is available (step 9).")


def test_digest_not_scored_day_lists_postings_and_warns() -> None:
    subject, text, _ = digest(report(items=[posting(1, None)], unscored=True, warnings=[]))
    assert subject.endswith("1 new, not scored")
    assert "Scoring failed today" in text and "NOT SCORED (1)" in text


def test_digest_sender_name_is_jobbradar() -> None:
    fake = FakeSmtp()
    DigestEmailPublisher(mailer(fake)).notify(report())
    assert str(fake.sent[0]["From"]).startswith("Jobbradar <")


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


def test_why_line_uses_a_short_first_sentence_whole() -> None:
    from jobbsorterer.notify.format import why

    assert why("LLM eval in research team, open to grads. More text here.") == (
        "LLM eval in research team, open to grads"
    )


def mixed_report() -> DailyReport:
    full = posting(1, 9).model_copy(
        update={"text_found": True, "ad_url": "https://arbeidsplassen.nav.no/x/1"}
    )
    return report(items=[full, posting(2, 8)], warnings=[])


def test_title_only_marker_only_when_the_report_mixes_both() -> None:
    p = push(mixed_report())
    assert str(p["message"]).count("(title only)") == 1
    assert "(title only)" not in str(push(report())["message"])  # none has text: no noise
    _, text, html = digest(mixed_report())
    assert "Firma 2 · Oslo · title only" in text and "Firma 1 · Oslo · title only" not in text
    assert "Ad: https://arbeidsplassen.nav.no/x/1" in text
    assert "1 of 2 scored postings were scored on the full ad text" in text
    assert 'href="https://arbeidsplassen.nav.no/x/1"' in html


def test_digest_note_unchanged_when_no_ad_text_was_found() -> None:
    _, text, _ = digest(report())
    assert text.rstrip().endswith("until the full posting text is available (step 9).")


def test_mail_notes_in_push_are_a_count_only_and_in_digest_in_full() -> None:
    from jobbsorterer.domain.models import MailNote
    from jobbsorterer.notify.digest_email import DigestEmailPublisher

    note = MailNote(
        key="k", sender="Team arbeidsplassen", subject="Ditt nye token", why="sender on your list"
    )
    report = DailyReport(run_date=date(2026, 12, 30), mail=[note])
    push = NtfyNotifier(None, SecretStr(TOPIC)).render(report)  # type: ignore[arg-type]
    assert push["title"] == "Jobbradar · 1 mail to read"
    assert "1 mail in your job inbox worth reading" in push["message"]
    assert "arbeidsplassen" not in json.dumps(push) and "token" not in json.dumps(push)

    class Mailer:
        recipient = "me@example.invalid"

    subject, text, html = DigestEmailPublisher(Mailer()).render(report)  # type: ignore[arg-type]
    assert "1 mail to read" in subject
    assert "Team arbeidsplassen: Ditt nye token (sender on your list)" in text
    assert "Ditt nye token" in html
