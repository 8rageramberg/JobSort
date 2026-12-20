import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SRC = ROOT / "src" / "jobbsorterer"


def test_smtplib_is_only_in_the_smtp_mailer_module() -> None:
    users = [
        str(p.relative_to(ROOT))
        for p in list(SRC.rglob("*.py")) + list((ROOT / "scripts").rglob("*.py"))
        if re.search(r"^\s*(import|from)\s+smtplib", p.read_text(), re.MULTILINE)
    ]
    assert users == ["src/jobbsorterer/notify/smtp_mailer.py"]


def test_finn_email_source_cannot_reach_smtp() -> None:
    text = (SRC / "sources" / "finn_email.py").read_text()
    assert "smtp" not in text.lower()
    assert "notify" not in text


def test_smtp_mailer_checks_recipient() -> None:
    text = (SRC / "notify" / "smtp_mailer.py").read_text()
    assert "PolicyViolation" in text and "casefold" in text


def test_launchd_plist_never_contains_the_api_key() -> None:
    template = (ROOT / "deploy" / "com.jobbsorterer.daily.plist.template").read_text()
    assert "ANTHROPIC" not in template.upper()
    assert "<key>Hour</key><integer>7</integer>" in template
    assert "<key>Minute</key><integer>30</integer>" in template


def test_ntfy_topic_is_never_hard_coded() -> None:
    for path in [
        SRC / "notify" / "ntfy.py",
        SRC / "run.py",
        ROOT / "scripts" / "ntfy_test_push.py",
    ]:
        text = path.read_text()
        assert not re.search(r"ntfy\.sh/[A-Za-z0-9_-]+", text), path
    assert (
        "ntfy_topic" in (SRC / "logging_setup.py").read_text()
        or "topic" in (SRC / "logging_setup.py").read_text()
    )


def test_ntfy_uses_the_policy_poster_only() -> None:
    text = (SRC / "notify" / "ntfy.py").read_text()
    assert "httpx" not in text and "requests" not in text
    assert "HttpPoster" in text


def test_launchd_runs_hourly_and_at_login_so_a_sleeping_mac_catches_up() -> None:
    template = (ROOT / "deploy" / "com.jobbsorterer.daily.plist.template").read_text()
    assert "<key>RunAtLoad</key><true/>" in template
    assert template.count("<key>Hour</key>") >= 12
    assert "--force" not in template  # scheduled triggers must keep the guard
