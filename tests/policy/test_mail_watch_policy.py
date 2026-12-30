"""ADR-0008: the job-inbox watch reads only, stores no mail content, and keeps it off ntfy."""

import re
from pathlib import Path

SRC = Path("src/jobbsorterer/mail")
WRITE_CMDS = ["store", "copy", "move", "expunge", "append", "delete", "create", "rename",
              "uid", "setflags", "close", "send", "sendmail"]  # fmt: skip


def _code(path: Path) -> str:
    return "\n".join(
        ln for ln in path.read_text().splitlines() if not ln.strip().startswith(('"""', "#"))
    )


def test_mail_modules_never_write_to_the_mailbox_or_send_mail() -> None:
    for path in SRC.glob("*.py"):
        code = _code(path)
        for cmd in WRITE_CMDS:
            assert not re.search(rf"\b(conn|connection|imap)\w*\.{cmd}\(", code), (path, cmd)
        assert "smtplib" not in code, path


def test_mailbox_opened_read_only_and_bodies_peeked() -> None:
    text = (SRC / "watch.py").read_text()
    assert "readonly=True" in text and "BODY.PEEK" in text
    assert "BODY[]" not in text.replace("BODY.PEEK[]", "")
    assert "readonly=False" not in text


def test_mail_modules_have_no_http_client() -> None:
    for path in SRC.glob("*.py"):
        for banned in ("PolicyHttpClient", "httpx", "requests", "urllib.request"):
            assert banned not in path.read_text(), (path, banned)


def test_only_a_hash_of_the_message_id_is_stored() -> None:
    migrations = Path("src/jobbsorterer/storage/migrations.py").read_text()
    table = migrations[migrations.index("CREATE TABLE mail_seen") :].split(");")[0]
    columns = {ln.split()[0] for ln in table.splitlines()[1:] if ln.strip()}
    assert columns == {"key", "seen_at"}
