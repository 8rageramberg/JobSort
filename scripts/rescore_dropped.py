"""One-off: re-check postings the pre-filter dropped, and score the ones that now pass.

Used after a filter fix (2026-12-30: FINN place names like Fornebu or Lysaker were treated as
outside the area). Takes dropped postings from the last N days (default 14), runs them through
the normal daily pipeline (current filter, NAV text lookup, one `claude -p` call) and sends the
result by digest email only: no push, so it does not ring at odd hours. The run is recorded
with status `rescore`, so it never counts as the day's scheduled run.
Run: `uv run python scripts/rescore_dropped.py [days]`.
"""

import sys
from datetime import UTC, datetime, timedelta

from jobbsorterer.domain.models import PostingRef, SearchReport, SourceBatch
from jobbsorterer.run import main
from jobbsorterer.storage.sqlite_repository import SqliteRepository


class DroppedSource:
    """Serves the dropped postings as if they were today's new ones."""

    def __init__(self, repo: SqliteRepository, days: int) -> None:
        since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        rows = repo._conn.execute(  # noqa: SLF001 (maintenance script)
            "SELECT title, company, location, source_url, source_id FROM postings"
            " WHERE score IS NULL AND assessment_json IS NULL AND source = 'finn_email'"
            " AND first_seen_at >= ? AND source_id IS NOT NULL",
            (since,),
        ).fetchall()
        now = datetime.now(UTC)
        self.refs = [
            PostingRef(source="finn_email", title=t, company=c, location=loc, seen_at=now,
                       finn_url=url, source_id=sid)
            for t, c, loc, url, sid in rows
        ]  # fmt: skip

    def fetch_new(self) -> SourceBatch:
        n = len(self.refs)
        report = SearchReport(search_name="Re-score", listed=n, total=n, sent_at=datetime.now(UTC))
        return SourceBatch(new=self.refs, search_reports=[report])


class RescoreRepo:
    """The real repository, but these postings count as unseen and the run is not 'ok'."""

    def __init__(self, repo: SqliteRepository, ids: set[str]) -> None:
        self._repo, self._ids = repo, ids

    def has_seen(self, ref: PostingRef, deadline: object) -> bool:
        return ref.source_id not in self._ids and self._repo.has_seen(ref, deadline)  # type: ignore[arg-type]

    def finish_run(self, status: str, error: str | None = None) -> None:
        self._repo.finish_run("rescore" if status == "ok" else f"rescore-{status}", error)

    def __getattr__(self, name: str) -> object:
        return getattr(self._repo, name)


def run(days: int) -> int:
    holder: dict[str, DroppedSource] = {}

    def make_source(repo: SqliteRepository) -> DroppedSource:
        holder["src"] = DroppedSource(repo, days)
        print(f"dropped postings in the last {days} days: {len(holder['src'].refs)}")
        return holder["src"]

    def wrap(repo: SqliteRepository) -> RescoreRepo:
        return RescoreRepo(repo, {r.source_id or "" for r in holder["src"].refs})

    return main(["--force"], make_source=make_source, wrap_repo=wrap, push=False)  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(run(int(sys.argv[1]) if len(sys.argv) > 1 else 14))
