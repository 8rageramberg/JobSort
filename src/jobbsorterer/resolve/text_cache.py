"""TextCache: cleaned ad text kept on this machine for at most 30 days.

Why: CLAUDE.md: text from NAV/employers is cached locally, max 30 days, never exposed.
It lets a failed scoring run retry without fetching again. Files live only under the cache
directory (``data/cache/text``); the gate and the notifiers never read them.
Errors: none raised for missing or corrupt files (treated as a cache miss).
"""

import re
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from jobbsorterer.domain.models import ResolvedText

MAX_AGE_DAYS = 30


class TextCache:
    """One JSON file per posting, named by its source id."""

    def __init__(self, directory: Path, clock: Callable[[], float] = time.time) -> None:
        self._dir = directory
        self._clock = clock

    def _path(self, source_id: str) -> Path:
        return self._dir / (re.sub(r"[^A-Za-z0-9_-]", "_", source_id) + ".json")

    def get(self, source_id: str) -> ResolvedText | None:
        """The cached text, or None if absent, expired or unreadable."""
        path = self._path(source_id)
        try:
            if self._clock() - path.stat().st_mtime > MAX_AGE_DAYS * 86400:
                path.unlink(missing_ok=True)
                return None
            return ResolvedText.model_validate_json(path.read_text())
        except (OSError, ValidationError, ValueError):
            return None

    def put(self, source_id: str, text: ResolvedText) -> None:
        """Store the text."""
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(source_id).write_text(text.model_dump_json())

    def delete(self, source_id: str) -> None:
        """Remove the text (an inactive NAV ad must disappear at once)."""
        self._path(source_id).unlink(missing_ok=True)

    def purge(self) -> int:
        """Delete everything older than 30 days; return how many files went."""
        if not self._dir.exists():
            return 0
        removed = 0
        for path in self._dir.glob("*.json"):
            try:
                if self._clock() - path.stat().st_mtime > MAX_AGE_DAYS * 86400:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed
