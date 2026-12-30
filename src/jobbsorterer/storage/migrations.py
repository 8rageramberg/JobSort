"""Versioned SQLite migrations, tracked with ``PRAGMA user_version``.

Why: schema changes must be repeatable and never run twice.
Errors: ``RuntimeError`` if the database is newer than this code.
"""

import sqlite3

# Append only. Never edit a migration that has been released.
MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE postings (
        hash TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        title TEXT NOT NULL,
        company TEXT NOT NULL,
        location TEXT,
        deadline TEXT,
        source_url TEXT,
        first_seen_at TEXT NOT NULL,
        run_id TEXT NOT NULL,
        score INTEGER,
        prompt_version TEXT,
        assessment_json TEXT
    );
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        n_new INTEGER NOT NULL DEFAULT 0,
        n_skipped INTEGER NOT NULL DEFAULT 0,
        error TEXT
    );
    """,
    """
    ALTER TABLE postings ADD COLUMN source_id TEXT;
    CREATE INDEX idx_postings_source_id ON postings (source, source_id);
    CREATE TABLE cursors (
        name TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE llm_calls (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT,
        at TEXT NOT NULL,
        purpose TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        model TEXT NOT NULL,
        attempt INTEGER NOT NULL,
        ok INTEGER NOT NULL,
        n_postings INTEGER NOT NULL,
        n_chars INTEGER NOT NULL,
        input_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        cache_creation_tokens INTEGER NOT NULL,
        cache_read_tokens INTEGER NOT NULL,
        duration_ms INTEGER NOT NULL,
        cost_usd_list REAL NOT NULL,
        error TEXT
    );
    """,
    """
    CREATE TABLE nav_ads (
        uuid TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        employer TEXT NOT NULL,
        municipal TEXT,
        last_seen TEXT NOT NULL
    );
    CREATE TABLE resolutions (
        source_id TEXT NOT NULL,
        source TEXT NOT NULL,
        status TEXT NOT NULL,
        resolver TEXT,
        confidence REAL,
        text_url TEXT,
        text_hash TEXT,
        match_id TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (source, source_id)
    );
    CREATE INDEX idx_resolutions_match ON resolutions (resolver, match_id);
    """,
    """
    ALTER TABLE nav_ads ADD COLUMN details_state TEXT NOT NULL DEFAULT 'pending';
    ALTER TABLE nav_ads ADD COLUMN job_title TEXT;
    ALTER TABLE nav_ads ADD COLUMN occupations TEXT;
    ALTER TABLE nav_ads ADD COLUMN link TEXT;
    ALTER TABLE nav_ads ADD COLUMN application_url TEXT;
    ALTER TABLE nav_ads ADD COLUMN deadline TEXT;
    ALTER TABLE nav_ads ADD COLUMN feed_updated TEXT;
    ALTER TABLE nav_ads ADD COLUMN details_at TEXT;
    CREATE INDEX idx_nav_ads_state ON nav_ads (details_state);
    """,
    # 6: mail watch (ADR-0008): only a SHA-256 of each Message-ID, never any mail content
    """
    CREATE TABLE mail_seen (
        key TEXT PRIMARY KEY,
        seen_at TEXT NOT NULL
    );
    """,
)


def current_version(conn: sqlite3.Connection) -> int:
    """Return the schema version stored in the database."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations in order; return the final version."""
    version = current_version(conn)
    if version > len(MIGRATIONS):
        raise RuntimeError(
            f"database schema v{version} is newer than this code (v{len(MIGRATIONS)})"
        )
    for number, script in enumerate(MIGRATIONS, start=1):
        if number <= version:
            continue
        try:
            conn.execute("BEGIN")
            for statement in filter(None, (s.strip() for s in script.split(";"))):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return len(MIGRATIONS)
