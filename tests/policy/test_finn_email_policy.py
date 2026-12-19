import re
from pathlib import Path

SRC = Path("src/jobbsorterer/sources/finn_email.py")
WRITE_CMDS = [
    "store",
    "copy",
    "move",
    "expunge",
    "append",
    "delete",
    "create",
    "rename",
    "send",
    "sendmail",
    "uid",
    "setflags",
    "close",
]


def test_no_imap_write_commands() -> None:
    code = "\n".join(
        ln for ln in SRC.read_text().splitlines() if not ln.strip().startswith(('"""', "#"))
    )
    for cmd in WRITE_CMDS:
        assert not re.search(rf"\b(conn|connection|imap)\w*\.{cmd}\(", code), (
            f"forbidden IMAP call: {cmd}"
        )
    assert "smtplib" not in code


def test_mailbox_opened_readonly_and_peek() -> None:
    text = SRC.read_text()
    assert "readonly=True" in text
    assert "BODY.PEEK" in text
    assert "BODY[]" not in text.replace("(BODY.PEEK[])", "")


def test_finn_source_has_no_http_client() -> None:
    text = SRC.read_text()
    for banned in ("PolicyHttpClient", "policy_client", "httpx", "requests", "urllib.request"):
        assert banned not in text
