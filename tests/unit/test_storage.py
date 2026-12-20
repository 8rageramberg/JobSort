import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from jobbsorterer.domain.interfaces import Repository
from jobbsorterer.domain.models import Assessment, PostingRef
from jobbsorterer.storage.migrations import MIGRATIONS, current_version, migrate
from jobbsorterer.storage.sqlite_repository import SqliteRepository, posting_hash

NOW = datetime(2026, 12, 18, tzinfo=UTC)


def ref(title: str = "ML Engineer", company: str = "Acme AS") -> PostingRef:
    return PostingRef(source="nav", title=title, company=company, seen_at=NOW)


def assessment(score: int = 7) -> Assessment:
    return Assessment(
        score=score,
        category="llm",
        match="Good.",
        prompt_version="v001",
        model="m",
        deadline=date(2027, 1, 15),
    )


def run_once(repo: SqliteRepository, refs: list[PostingRef]) -> None:
    repo.start_run()
    for r in refs:
        repo.save(r, None, None)
    repo.finish_run("ok")


def test_two_consecutive_runs_produce_no_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    refs = [ref("A"), ref("B"), ref("C")]
    repo = SqliteRepository(path)
    run_once(repo, refs)
    repo.close()
    repo = SqliteRepository(path)  # second run, new process-like connection
    run_once(repo, refs)
    assert repo.count_postings() == 3
    first, second = repo.runs()
    assert (first["n_new"], first["n_skipped"]) == (3, 0)
    assert (second["n_new"], second["n_skipped"]) == (0, 3)
    assert first["status"] == second["status"] == "ok"


def test_repeat_with_assessment_fills_missing_but_never_overwrites() -> None:
    repo = SqliteRepository(":memory:")
    h = posting_hash("A", "Acme AS", None)
    repo.start_run()
    repo.save(ref("A"), None, None)
    repo.save(ref("A"), None, assessment(7))
    repo.save(ref("A"), None, assessment(2))
    row = repo._conn.execute("SELECT score FROM postings WHERE hash=?", (h,)).fetchone()
    assert row["score"] == 7
    assert repo.count_postings() == 1


def test_has_seen_and_protocol_conformance() -> None:
    repo: Repository = SqliteRepository(":memory:")
    assert not repo.has_seen(ref(), None)
    assert isinstance(repo, SqliteRepository)
    repo.start_run()
    repo.save(ref(), None, None)
    assert repo.has_seen(ref(), None)


def test_hash_is_stable_and_normalised() -> None:
    assert posting_hash(" ML  Engineer", "ACME as", None) == posting_hash(
        "ml engineer", "acme AS", None
    )
    assert posting_hash("a", "b", date(2027, 1, 1)) != posting_hash("a", "b", None)


def test_save_requires_run() -> None:
    with pytest.raises(RuntimeError):
        SqliteRepository(":memory:").save(ref(), None, None)


def test_no_posting_text_columns() -> None:
    conn = SqliteRepository(":memory:")._conn
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(postings)")}
    assert not cols & {"text", "body", "requirements", "about", "content", "html"}


def test_migrations_apply_once_and_are_versioned(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    assert current_version(conn) == 0
    assert migrate(conn) == len(MIGRATIONS)
    assert migrate(conn) == len(MIGRATIONS)  # idempotent
    assert current_version(conn) == len(MIGRATIONS)


def test_newer_database_is_refused(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    conn.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    with pytest.raises(RuntimeError):
        migrate(conn)


def test_failed_run_is_logged() -> None:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    repo.finish_run("failed", "boom")
    (row,) = repo.runs()
    assert row["status"] == "failed" and row["error"] == "boom"


def test_save_dedupes_case_and_whitespace_variants() -> None:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    repo.save(ref("ML Engineer", "Acme AS"), None, None)
    repo.save(ref("  ml   ENGINEER", "acme as"), None, None)
    assert repo.count_postings() == 1


def test_has_seen_lets_pipeline_skip_before_scoring() -> None:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    repo.save(ref("A"), date(2027, 1, 15), assessment())
    assert repo.has_seen(ref("A"), date(2027, 1, 15))
    assert not repo.has_seen(ref("A"), date(2027, 2, 1))  # different deadline = different posting


def test_remove_inactive_deletes_only_matching_source_ids() -> None:
    repo = SqliteRepository(":memory:")
    repo.start_run()
    for sid in ("a", "b", "c"):
        r = PostingRef(source="nav", title=f"T{sid}", company="C", seen_at=NOW, source_id=sid)
        repo.save(r, None, None)
    assert repo.remove_inactive("nav", ["a", "c", "missing"]) == 2
    assert repo.count_postings() == 1
    assert repo.remove_inactive("finn_email", ["b"]) == 0


def test_cursor_roundtrip_and_update() -> None:
    repo = SqliteRepository(":memory:")
    assert repo.get_cursor("x") is None
    repo.set_cursor("x", "1")
    repo.set_cursor("x", "2")
    assert repo.get_cursor("x") == "2"


def test_upgrade_from_v1_keeps_existing_data(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "old.db", isolation_level=None)
    for statement in filter(None, (s.strip() for s in MIGRATIONS[0].split(";"))):
        conn.execute(statement)
    conn.execute("PRAGMA user_version = 1")
    conn.execute(
        "INSERT INTO postings (hash, source, title, company, first_seen_at, run_id) "
        "VALUES ('h','nav','T','C','2026-12-18','r')"
    )
    conn.close()
    repo = SqliteRepository(tmp_path / "old.db")
    assert repo.count_postings() == 1
    assert current_version(repo._conn) == len(MIGRATIONS)


def test_same_source_id_is_the_same_posting_even_if_the_title_changed(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    old = PostingRef(source="finn_email", title="Ad headline", company="Acme AS",
                     seen_at=NOW, source_id="483077929")  # fmt: skip
    new = old.model_copy(update={"title": "Data Engineer", "headline": "Ad headline"})
    repo.start_run()
    repo.save(old, None, None)
    assert repo.has_seen(new, None)  # parsed with the job title later: still the same ad
    repo.save(new, None, None)
    assert repo.count_postings() == 1
    other = new.model_copy(update={"source_id": "999", "title": "Other", "company": "Other AS"})
    assert not repo.has_seen(other, None)


def test_last_success_at_ignores_failed_and_running_runs(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    assert repo.last_success_at() is None
    repo.start_run()
    repo.finish_run("failed", "x")
    assert repo.last_success_at() is None
    repo.start_run()
    repo.finish_run("ok")
    first = repo.last_success_at()
    assert first is not None
    repo.start_run()  # running, not a success yet
    assert repo.last_success_at() == first


def test_orphaned_running_run_is_marked_crashed_and_failed_errors_are_found(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "db.sqlite")
    repo.start_run()  # never finished: the process was killed
    repo.start_run()
    repo.finish_run("failed", "same problem")
    statuses = [r["status"] for r in repo.runs()]
    assert sorted(statuses) == ["crashed", "failed"]
    day = datetime(2026, 1, 1, tzinfo=UTC)
    assert repo.failed_with_error_since("same problem", day)
    assert not repo.failed_with_error_since("other problem", day)
    assert not repo.failed_with_error_since("same problem", datetime(2999, 1, 1, tzinfo=UTC))
