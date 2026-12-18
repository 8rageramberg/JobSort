"""Fail if ANTHROPIC_API_KEY is set.

Why: with that variable set, Claude Code and `claude -p` bill the API instead of the
user's subscription. See CLAUDE.md ("Subscription, not API").
"""

import os
import sys
from collections.abc import Mapping

FORBIDDEN = "ANTHROPIC_API_KEY"


def check(env: Mapping[str, str]) -> list[str]:
    """Return a list of problems found in ``env`` (empty means OK)."""
    if FORBIDDEN in env:
        return [
            f"{FORBIDDEN} is set. Unset it: it makes Claude bill the API, not the subscription."
        ]
    return []


def main() -> int:
    problems = check(os.environ)
    for problem in problems:
        print(f"check_env: FAIL: {problem}", file=sys.stderr)
    if not problems:
        print("check_env: OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
