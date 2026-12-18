"""Versioned scoring prompts and the compact input format.

What: loads ``prompts/score/vNNN.md``, fills in profile and preference memo, and renders
postings as compact JSON (short keys, requirements only) to save tokens.
Errors: ``FileNotFoundError`` if the prompt version or the profile file is missing.
"""

import json
from collections.abc import Sequence
from pathlib import Path

from jobbsorterer.domain.models import ScoringItem

ROOT = Path(__file__).resolve().parent.parent.parent.parent
ABOUT_MAX_CHARS = 600
PROMPT_DIR = ROOT / "prompts" / "score"


def load_system_prompt(
    version: str, profile: str, memo: str = "", prompt_dir: Path = PROMPT_DIR
) -> str:
    """Return the system prompt for ``version`` with profile and memo filled in."""
    template = (prompt_dir / f"{version}.md").read_text()
    return template.replace("{{profile}}", profile.strip()).replace(
        "{{memo}}", memo.strip() or "(none yet)"
    )


def render_items(items: Sequence[ScoringItem]) -> str:
    """Compact JSON list: id, t, c, loc, req, dl."""

    def one(i: ScoringItem) -> dict[str, str | None]:
        row: dict[str, str | None] = {
            "id": i.id,
            "t": i.title,
            "c": i.company,
            "loc": i.location,
            "req": i.requirements,
            "dl": str(i.deadline) if i.deadline else None,
        }
        if i.about:
            row["ab"] = i.about[:ABOUT_MAX_CHARS]
        return row

    return json.dumps(
        [one(i) for i in items],
        ensure_ascii=False,
        separators=(",", ":"),
    )
