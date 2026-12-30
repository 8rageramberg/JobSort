"""SqliteRepository: stores derived data only, idempotently.

What: implements ``Repository`` plus a run log.
Why: CLAUDE.md data rules: title, company, location, deadline, source URL, assessment,
hash. Posting text is never stored here. The same posting (hash) is stored once.
Errors: ``sqlite3.Error`` (an ``OSError``-like storage failure) on database problems;
``RuntimeError`` if the database schema is newer than this code.
"""

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from jobbsorterer.domain.models import Assessment, LlmCall, PostingRef
from jobbsorterer.storage.migrations import migrate


def posting_hash(title: str, company: str, deadline: date | None) -> str:
    """Stable id of a posting: hash of normalised title, company and deadline."""
    norm = "|".join(
        [" ".join(title.lower().split()), " ".join(company.lower().split()), str(deadline or "")]
    )
    return hashlib.sha256(norm.encode()).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SqliteRepository:
    """SQLite-backed ``Repository`` and run log."""

    def __init__(self, path: Path | str, now: Callable[[], datetime] = _utcnow) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._now = now
        self._run_id: str | None = None
        self._skipped: dict[str, int] = {}
        migrate(self._conn)

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()

    # -- run log ------------------------------------------------------------

    def start_run(self) -> str:
        """Open a run and return its id; later ``save`` calls are tagged with it."""
        # A run still marked running was killed or crashed (e.g. the Mac went to sleep).
        self._conn.execute("UPDATE runs SET status='crashed' WHERE status='running'")
        run_id = uuid.uuid4().hex
        self._conn.execute(
            "INSERT INTO runs (id, started_at, status) VALUES (?, ?, 'running')",
            (run_id, self._now().isoformat()),
        )
        self._run_id = run_id
        return run_id

    def finish_run(self, status: str, error: str | None = None) -> None:
        """Close the current run with counts of new and skipped postings."""
        if self._run_id is None:
            raise RuntimeError("no run in progress")
        n_new = self._count("SELECT COUNT(*) FROM postings WHERE run_id = ?", self._run_id)
        n_skipped = self._skipped.get(self._run_id, 0)
        self._conn.execute(
            "UPDATE runs SET finished_at=?, status=?, n_new=?, n_skipped=?, error=? WHERE id=?",
            (self._now().isoformat(), status, n_new, n_skipped, error, self._run_id),
        )
        self._run_id = None

    def last_success_at(self) -> datetime | None:
        """Start time of the most recent finished run with status ok (None if there is none)."""
        row = self._conn.execute("SELECT MAX(started_at) FROM runs WHERE status = 'ok'").fetchone()
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    # -- NAV index and resolutions (no posting text is ever stored here) ---------

    def upsert_nav_ads(self, refs: Sequence[PostingRef]) -> None:
        """Remember which NAV ads exist (title, employer, municipality; text is never here).

        An ad whose feed timestamp changed goes back to ``pending`` so its details are re-read.
        """
        self._conn.executemany(
            "INSERT INTO nav_ads (uuid, title, employer, municipal, last_seen, feed_updated)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT(uuid) DO UPDATE SET title=excluded.title,"
            " employer=excluded.employer, municipal=excluded.municipal,"
            " last_seen=excluded.last_seen, feed_updated=excluded.feed_updated,"
            " details_state=CASE WHEN nav_ads.feed_updated IS excluded.feed_updated"
            " THEN nav_ads.details_state ELSE 'pending' END",
            [
                (
                    r.source_id, r.title, r.company, r.location,
                    self._now().isoformat(), r.seen_at.isoformat(),
                )
                for r in refs
                if r.source_id
            ],
        )  # fmt: skip

    def mail_seen(self, keys: Iterable[str]) -> set[str]:
        """Which of these mail keys (Message-ID hashes) were looked at before."""
        wanted = list(keys)
        found: set[str] = set()
        for i in range(0, len(wanted), 500):
            chunk = wanted[i : i + 500]
            marks = ",".join("?" * len(chunk))
            found |= {
                r[0]
                for r in self._conn.execute(
                    f"SELECT key FROM mail_seen WHERE key IN ({marks})", chunk
                )
            }
        return found

    def mark_mail_seen(self, keys: Iterable[str]) -> None:
        """Remember mail keys; entries older than 120 days are dropped."""
        now = self._now()
        self._conn.executemany(
            "INSERT OR IGNORE INTO mail_seen (key, seen_at) VALUES (?, ?)",
            [(k, now.isoformat()) for k in keys],
        )
        cutoff = (now - timedelta(days=120)).isoformat()
        self._conn.execute("DELETE FROM mail_seen WHERE seen_at < ?", (cutoff,))

    def nav_pending(self, limit: int) -> list[str]:
        """Ids of ads whose details are still to be fetched, newest first."""
        rows = self._conn.execute(
            "SELECT uuid FROM nav_ads WHERE details_state = 'pending'"
            " ORDER BY feed_updated DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [r[0] for r in rows]

    def nav_save_details(
        self,
        uuid_: str,
        job_title: str | None,
        occupations: Sequence[str],
        link: str | None,
        application_url: str | None,
        deadline: date | None,
    ) -> None:
        """Save the whitelisted detail fields of one ad and mark it done."""
        self._conn.execute(
            "UPDATE nav_ads SET details_state='done', job_title=?, occupations=?, link=?,"
            " application_url=?, deadline=?, details_at=? WHERE uuid=?",
            (
                job_title, json.dumps(list(occupations), ensure_ascii=False), link,
                application_url, str(deadline) if deadline else None,
                self._now().isoformat(), uuid_,
            ),
        )  # fmt: skip

    def nav_row(self, uuid_: str) -> tuple[str, str, str | None] | None:
        """``(title, employer, municipal)`` of one indexed ad."""
        row = self._conn.execute(
            "SELECT title, employer, municipal FROM nav_ads WHERE uuid = ?", (uuid_,)
        ).fetchone()
        return (row[0], row[1], row[2]) if row else None

    def nav_counts(self) -> dict[str, int]:
        """Number of indexed ads per details state (pending, done)."""
        rows = self._conn.execute(
            "SELECT details_state, COUNT(*) FROM nav_ads GROUP BY 1"
        ).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def nav_category_counts(self) -> dict[str, int]:
        """How many ads per occupation category (``level1 > level2``), for the IT allow-list."""
        counts: dict[str, int] = {}
        for (raw,) in self._conn.execute(
            "SELECT occupations FROM nav_ads"
            " WHERE details_state = 'done' AND occupations IS NOT NULL"
        ):
            for cat in json.loads(raw):
                counts[cat] = counts.get(cat, 0) + 1
        return counts

    def remove_nav_ads(self, uuids: Sequence[str]) -> list[str]:
        """Forget inactive NAV ads at once (NAV terms) and return the FINN ids resolved to them.

        The caller deletes the cached text of those postings.
        """
        affected: list[str] = []
        for ad_id in uuids:
            self._conn.execute("DELETE FROM nav_ads WHERE uuid = ?", (ad_id,))
            rows = self._conn.execute(
                "SELECT source_id FROM resolutions WHERE resolver = 'nav' AND match_id = ?",
                (ad_id,),
            ).fetchall()
            affected += [r[0] for r in rows]
            self._conn.execute(
                "UPDATE resolutions SET status='removed', text_url=NULL, text_hash=NULL "
                "WHERE resolver = 'nav' AND match_id = ?",
                (ad_id,),
            )
        return affected

    def nav_ads(self) -> list[tuple[str, str, str, str | None]]:
        """All indexed active NAV ads as ``(uuid, title, employer, municipal)``."""
        rows = self._conn.execute("SELECT uuid, title, employer, municipal FROM nav_ads").fetchall()
        return [(r[0], r[1], r[2], r[3]) for r in rows]

    def save_resolution(
        self,
        ref: PostingRef,
        status: str,
        resolver: str | None = None,
        confidence: float | None = None,
        text_url: str | None = None,
        text_hash: str | None = None,
        match_id: str | None = None,
    ) -> None:
        """Record how a posting was resolved (for the 2-week coverage measurement)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO resolutions (source_id, source, status, resolver, confidence,"
            " text_url, text_hash, match_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                ref.source_id, ref.source, status, resolver, confidence,
                text_url, text_hash, match_id, self._now().isoformat(),
            ),
        )  # fmt: skip

    def resolution_counts(self) -> dict[str, int]:
        """Counts per ``resolver/status`` (status alone when no resolver), for the report."""
        rows = self._conn.execute(
            "SELECT COALESCE(resolver || '/', '') || status, COUNT(*) FROM resolutions GROUP BY 1"
        ).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def failed_with_error_since(self, error: str, since: datetime) -> bool:
        """True if a finished run since ``since`` failed with exactly this error text."""
        row = self._conn.execute(
            "SELECT 1 FROM runs WHERE status = 'failed' AND error = ? AND started_at >= ?",
            (error, since.astimezone(UTC).isoformat()),
        ).fetchone()
        return row is not None

    # -- Repository ---------------------------------------------------------

    def has_seen(self, ref: PostingRef, deadline: date | None) -> bool:
        """True if this posting is already stored (same hash or same source id).

        Call before scoring to save tokens.
        """
        row = self._conn.execute(
            "SELECT 1 FROM postings WHERE hash = ? OR (source = ? AND source_id = ?)",
            (posting_hash(ref.title, ref.company, deadline), ref.source, ref.source_id),
        )
        return row.fetchone() is not None  # same source id = same posting, whatever its title

    def save(self, ref: PostingRef, deadline: date | None, assessment: Assessment | None) -> None:
        """Store a posting once; the hash is computed here, never by the caller.

        A repeat only fills in a missing assessment and never overwrites one.
        """
        if self._run_id is None:
            raise RuntimeError("call start_run() before save()")
        hash_ = posting_hash(ref.title, ref.company, deadline)
        if self.has_seen(ref, deadline):
            self._skipped[self._run_id] = self._skipped.get(self._run_id, 0) + 1
            if assessment is not None:
                self._conn.execute(
                    "UPDATE postings SET score=?, prompt_version=?, assessment_json=? "
                    "WHERE hash=? AND assessment_json IS NULL",
                    (
                        assessment.score,
                        assessment.prompt_version,
                        assessment.model_dump_json(),
                        hash_,
                    ),
                )
            return
        self._conn.execute(
            "INSERT INTO postings (hash, source, title, company, location, deadline, source_url,"
            " first_seen_at, run_id, score, prompt_version, assessment_json, source_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                hash_,
                ref.source,
                ref.title,
                ref.company,
                ref.location,
                str(deadline) if deadline else None,
                str(ref.finn_url) if ref.finn_url else None,
                ref.seen_at.isoformat(),
                self._run_id,
                assessment.score if assessment else None,
                assessment.prompt_version if assessment else None,
                assessment.model_dump_json() if assessment else None,
                ref.source_id,
            ),
        )

    def remove_inactive(self, source: str, source_ids: Sequence[str]) -> int:
        """Delete stored postings that the source reports as inactive; return the count."""
        removed = 0
        for source_id in source_ids:
            cur = self._conn.execute(
                "DELETE FROM postings WHERE source = ? AND source_id = ?", (source, source_id)
            )
            removed += cur.rowcount
        return removed

    # -- LLM usage log ------------------------------------------------------

    def log_llm_call(self, call: LlmCall) -> None:
        """Record one ``claude -p`` call, tagged with the current run if any."""
        self._conn.execute(
            "INSERT INTO llm_calls (run_id, at, purpose, prompt_version, model, attempt, ok,"
            " n_postings, n_chars, input_tokens, output_tokens, cache_creation_tokens,"
            " cache_read_tokens, duration_ms, cost_usd_list, error)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                self._run_id,
                self._now().isoformat(),
                call.purpose,
                call.prompt_version,
                call.model,
                call.attempt,
                int(call.ok),
                call.n_postings,
                call.n_chars,
                call.input_tokens,
                call.output_tokens,
                call.cache_creation_tokens,
                call.cache_read_tokens,
                call.duration_ms,
                call.cost_usd_list,
                call.error,
            ),
        )

    def llm_calls(self) -> list[sqlite3.Row]:
        """All logged LLM calls, oldest first."""
        return self._conn.execute("SELECT * FROM llm_calls ORDER BY id").fetchall()

    # -- cursors ------------------------------------------------------------

    def get_cursor(self, name: str) -> str | None:
        """Return a saved source cursor, or None."""
        row = self._conn.execute("SELECT value FROM cursors WHERE name = ?", (name,)).fetchone()
        return None if row is None else str(row[0])

    def set_cursor(self, name: str, value: str) -> None:
        """Save a source cursor."""
        self._conn.execute(
            "INSERT INTO cursors (name, value, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (name, value, self._now().isoformat()),
        )

    # -- reading ------------------------------------------------------------

    def count_postings(self) -> int:
        """Number of stored postings."""
        return self._count("SELECT COUNT(*) FROM postings")

    def runs(self) -> list[sqlite3.Row]:
        """All runs, oldest first."""
        return self._conn.execute("SELECT * FROM runs ORDER BY started_at, rowid").fetchall()

    def _count(self, sql: str, *args: str) -> int:
        return int(self._conn.execute(sql, args).fetchone()[0])
