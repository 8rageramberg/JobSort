"""Job-inbox watch (ADR-0008): rules, Claude check, seen-store, no stored content."""

from datetime import UTC, datetime
from email.message import EmailMessage

import pytest

from jobbsorterer.domain.interfaces import ScoringError, ScoringLimitError
from jobbsorterer.domain.models import LlmCall
from jobbsorterer.mail.service import ImportantMail
from jobbsorterer.mail.triage import MailTriage, parse_triage
from jobbsorterer.mail.watch import MailWatch, MailWatchConfig, MailWatchError, mail_key
from jobbsorterer.scoring.runner import RunnerResult
from jobbsorterer.storage.sqlite_repository import SqliteRepository

NOW = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
ME = "job.account@example.invalid"
SECRET_BODY = "PRIVATE BODY TEXT 12345"


def mail(
    mid: str,
    sender: str,
    subject: str,
    body: str = SECRET_BODY,
    reply_to: str | None = None,
    **headers: str,
) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, ME, subject, mid
    if reply_to:
        m["In-Reply-To"] = reply_to
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return bytes(m)


class FakeImap:
    """Serves INBOX and a localised Sent folder; records every command."""

    def __init__(self, inbox: list[bytes], sent: list[bytes], fail: bool = False) -> None:
        self.boxes = {"INBOX": inbox, '"[Gmail]/Sendt e-post"': sent}
        self.current: list[bytes] = []
        self.commands: list[str] = []
        self.readonly: list[bool] = []
        self.fail = fail

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.commands.append("login")
        if self.fail:
            raise OSError("network")
        return "OK", []

    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]:
        self.commands.append(f"select {mailbox}")
        self.readonly.append(readonly)
        self.current = self.boxes[mailbox]
        return "OK", []

    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]:
        self.commands.append("search")
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.current)))]

    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
        self.commands.append(f"fetch {message_parts.split()[0]}")
        raw = self.current[int(message_set) - 1]
        if "HEADER.FIELDS" in message_parts:
            head = raw.split(b"\n\n", 1)[0] + b"\n\n"
            return "OK", [(f"{message_set} (RFC822.SIZE {len(raw)} BODY[...]".encode(), head)]
        return "OK", [(f"{message_set} (BODY[]".encode(), raw)]

    def logout(self) -> tuple[str, list[bytes]]:
        self.commands.append("logout")
        return "OK", []

    def list(self) -> tuple[str, list[bytes]]:
        self.commands.append("list")
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sendt e-post"',
        ]  # last: shadows ``list``


CFG = MailWatchConfig(
    important_senders=["nav.no"], subject_words=["intervju"], ignore_senders=["agent@finn.no"]
)


def watch(imap: FakeImap, repo: SqliteRepository) -> MailWatch:
    return MailWatch("u", "p", CFG, repo, [ME], connect=lambda: imap, now=lambda: NOW)


def repo() -> SqliteRepository:
    r = SqliteRepository(":memory:")
    r.start_run()
    return r


SENT = [mail("<sent-1@me>", ME, "Nytt token til pam-stilling-feed")]


def test_reply_to_a_mail_you_sent_is_important_without_claude() -> None:
    inbox = [mail("<r1@x>", "Some Person <p@company.example>", "Re: something",
                  reply_to="<sent-1@me>")]  # fmt: skip
    imap = FakeImap(inbox, SENT)
    result = watch(imap, repo()).check()
    assert [n.why for n in result.important] == ["reply to a mail you sent"]
    assert result.unsure == []
    assert "fetch (BODY.PEEK[])" not in imap.commands  # rule hit: body never read


def test_sender_list_and_subject_words() -> None:
    inbox = [
        mail("<a@x>", "Team arbeidsplassen <team@nav.no>", "Ditt token"),
        mail("<b@x>", "Recruiter <r@firm.example>", "Invitasjon til intervju"),
    ]
    result = watch(FakeImap(inbox, SENT), repo()).check()
    assert [n.why for n in result.important] == [
        "sender on your list",
        "subject mentions “intervju”",
    ]


def test_bulk_finn_and_own_mail_are_skipped_without_reading_bodies() -> None:
    inbox = [
        mail("<n@x>", "Shop <news@shop.example>", "Sale", List_Unsubscribe="<mailto:u@x>"),
        mail("<q@x>", "noreply@service.example", "Your receipt"),
        mail("<f@x>", "FINN <agent@finn.no>", "Nye annonser"),
        mail("<d@x>", f"Jobbradar <{ME}>", "Jobbradar digest"),
        mail("<s@x>", "Svc <svc@x.example>", "Update", Auto_Submitted="auto-generated"),
    ]
    imap = FakeImap(inbox, SENT)
    result = watch(imap, repo()).check()
    assert result.important == [] and result.unsure == []
    assert len(result.checked) == 5  # all looked at, so not looked at again
    assert "fetch (BODY.PEEK[])" not in imap.commands


def test_personal_unknown_mail_goes_to_claude_with_a_short_snippet() -> None:
    inbox = [mail("<u@x>", "Kari <kari@firm.example>", "Hei", body="Hei! " + "x" * 2000)]
    result = watch(FakeImap(inbox, SENT), repo()).check()
    assert len(result.unsure) == 1
    assert result.unsure[0].snippet.startswith("Hei!") and len(result.unsure[0].snippet) == 300


def test_mailbox_is_opened_read_only_and_never_written() -> None:
    inbox = [mail("<u@x>", "Kari <kari@firm.example>", "Hei")]
    imap = FakeImap(inbox, SENT)
    watch(imap, repo()).check()
    assert imap.readonly and all(imap.readonly)
    allowed = ("login", "list", "select", "search", "fetch", "logout")
    assert all(c.split()[0] in allowed for c in imap.commands)


def test_seen_mail_is_not_reported_twice_and_nothing_but_a_hash_is_stored() -> None:
    r = repo()
    inbox = [mail("<a@x>", "Team <team@nav.no>", "Ditt token: SECRET-TOKEN-VALUE")]
    svc = ImportantMail(watch(FakeImap(inbox, SENT), r), None, r)
    first = svc.find()
    assert len(first.notes) == 1
    svc.mark_seen(first)
    assert ImportantMail(watch(FakeImap(inbox, SENT), r), None, r).find().notes == []
    dump = "\n".join(r._conn.iterdump())  # noqa: SLF001
    assert mail_key("<a@x>") in dump
    for private in ("SECRET-TOKEN-VALUE", "team@nav.no", SECRET_BODY, "Ditt token"):
        assert private not in dump


def test_imap_failure_raises_mail_watch_error() -> None:
    with pytest.raises(MailWatchError):
        watch(FakeImap([], [], fail=True), repo()).check()


class FakeRunner:
    def __init__(self, replies: list[str | Exception]) -> None:
        self.replies, self.calls = replies, 0
        self.payloads: list[str] = []

    def run(self, system: str, user: str) -> RunnerResult:
        self.payloads.append(user)
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        if isinstance(reply, Exception):
            raise reply
        return RunnerResult(text=reply, model="m")


def unsure_inbox() -> list[bytes]:
    return [
        mail("<u1@x>", "Kari <kari@firm.example>", "Spørsmål om søknad", body="Kan du komme?"),
        mail("<u2@x>", "Ola <ola@friend.example>", "Middag?", body="Middag fredag?"),
    ]


def test_claude_picks_from_unsure_mail_and_the_call_is_logged() -> None:
    r, calls = repo(), list[LlmCall]()
    runner = FakeRunner(['{"important": [{"id": "1", "why": "employer asks about interview"}]}'])
    svc = ImportantMail(watch(FakeImap(unsure_inbox(), SENT), r),
                        MailTriage(runner, calls.append), r)  # fmt: skip
    found = svc.find()
    assert [(n.sender, n.why) for n in found.notes] == [("Kari", "employer asks about interview")]
    assert runner.calls == 1 and isinstance(calls[0], LlmCall) and calls[0].purpose == "mail"
    assert "Kan du komme?" in runner.payloads[0]  # the snippet is what Claude sees


def test_invalid_claude_reply_is_retried_once() -> None:
    runner = FakeRunner(["not json", '{"important": []}'])
    r = repo()
    svc = ImportantMail(
        watch(FakeImap(unsure_inbox(), SENT), r), MailTriage(runner, lambda _c: None), r
    )
    assert svc.find().notes == [] and runner.calls == 2


@pytest.mark.parametrize("error", [ScoringLimitError("limit"), ScoringError("offline")])
def test_claude_failure_keeps_rule_hits_and_rechecks_unsure_mail_next_time(
    error: Exception,
) -> None:
    inbox = [mail("<a@x>", "Team <team@nav.no>", "Token"), *unsure_inbox()]
    r = repo()
    svc = ImportantMail(
        watch(FakeImap(inbox, SENT), r), MailTriage(FakeRunner([error]), lambda _c: None), r
    )
    found = svc.find()
    assert [n.why for n in found.notes] == ["sender on your list"]
    assert found.warning and "rules only" in found.warning
    assert mail_key("<a@x>") in found.checked
    assert mail_key("<u1@x>") not in found.checked  # not marked: asked again next run


def test_triage_reply_with_unknown_id_is_rejected() -> None:
    with pytest.raises(ValueError):
        parse_triage('{"important": [{"id": "99", "why": "x"}]}', ["1", "2"])
