"""Subscription safety: `claude` is started in one place and never with --bare."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RUNNER = ROOT / "src" / "jobbsorterer" / "scoring" / "runner.py"
ALLOWED_SUBPROCESS = {RUNNER, ROOT / "scripts" / "doctor.py"}


def test_only_known_modules_start_processes() -> None:
    offenders = [
        str(p.relative_to(ROOT))
        for base in ("src", "scripts")
        for p in (ROOT / base).rglob("*.py")
        if "import subprocess" in p.read_text() and p not in ALLOWED_SUBPROCESS
    ]
    assert not offenders, offenders


def test_bare_flag_is_never_passed() -> None:
    # "--bare" in a comment/docstring is fine; as a command-list string it is not.
    for base in ("src", "scripts"):
        for p in (ROOT / base).rglob("*.py"):
            assert '"--bare"' not in p.read_text(), p
