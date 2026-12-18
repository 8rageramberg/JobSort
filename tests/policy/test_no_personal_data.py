"""CLAUDE.md: the user's address must never appear in tracked files.

The address is read at runtime from JOBBSORTERER_USER_EMAIL (env or untracked .env),
so it is never written into the repo. Skipped when not configured (e.g. in CI).
"""

import subprocess
from pathlib import Path

import pytest

from jobbsorterer.config import Settings

ROOT = Path(__file__).resolve().parent.parent.parent


def test_user_email_not_in_tracked_files() -> None:
    secret = Settings(_env_file=ROOT / ".env").user_email  # type: ignore[call-arg]
    if secret is None:
        pytest.skip("JOBBSORTERER_USER_EMAIL not configured")
    email = secret.get_secret_value().lower()
    files = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    hits = []
    for f in filter(None, files):
        try:
            if email in (ROOT / f).read_text(errors="ignore").lower():
                hits.append(f)
        except (IsADirectoryError, FileNotFoundError):
            continue
    assert not hits, f"personal email found in: {hits}"
