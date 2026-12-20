"""Print the "Open items" section of docs/STATUS.md (shown at the top of `make doctor`)."""

import sys
from pathlib import Path

STATUS = Path(__file__).resolve().parent.parent / "docs" / "STATUS.md"


def open_items(text: str) -> str | None:
    """The lines of the ``## Open items`` section (heading included), or None if absent."""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().lower() == "## open items")
    except StopIteration:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end]).rstrip()


def main() -> int:
    section = open_items(STATUS.read_text()) if STATUS.exists() else None
    print(section or "## Open items\n- (none listed in docs/STATUS.md)")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
