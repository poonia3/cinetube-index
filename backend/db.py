"""SQLite connection helper, schema DDL, and FTS5 synchronization utilities."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS channels (
    channel_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    handle TEXT,
    region TEXT,
    crawl_mode TEXT NOT NULL DEFAULT 'playlists',
    fallback_to_uploads INTEGER NOT NULL DEFAULT 1,
    playlist_keywords TEXT NOT NULL DEFAULT '[]',
    yt_video_count INTEGER,
    scanned_video_count INTEGER NOT NULL DEFAULT 0,
    last_crawled_at TEXT
);

CREATE TABLE IF NOT EXISTS movies (
    imdb_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    original_title TEXT,
    year INTEGER,
    runtime_minutes INTEGER,
    imdb_rating REAL,
    imdb_votes INTEGER NOT NULL DEFAULT 0,
    genres TEXT NOT NULL DEFAULT '[]',
    director TEXT,
    lead_cast TEXT NOT NULL DEFAULT '[]',
    synopsis TEXT,
    poster_url TEXT,
    original_language TEXT,
    tmdb_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS youtube_uploads (
    video_id TEXT PRIMARY KEY,
    imdb_id TEXT REFERENCES movies(imdb_id) ON DELETE SET NULL,
    channel_id TEXT NOT NULL REFERENCES channels(channel_id) ON DELETE CASCADE,
    raw_title TEXT NOT NULL,
    cleaned_title TEXT,
    extracted_year INTEGER,
    description TEXT,
    published_at TEXT,
    duration_seconds INTEGER NOT NULL,
    thumbnail_url TEXT,
    has_captions INTEGER NOT NULL DEFAULT 0,
    region_allowed TEXT,
    region_blocked TEXT,
    privacy_status TEXT NOT NULL DEFAULT 'public',
    embeddable INTEGER NOT NULL DEFAULT 1,
    is_available INTEGER NOT NULL DEFAULT 1,
    match_confidence REAL,
    match_status TEXT NOT NULL DEFAULT 'unmatched',
    indexed_at TEXT NOT NULL,
    last_checked_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS movies_fts USING fts5(
    imdb_id UNINDEXED,
    title,
    original_title,
    lead_cast_text,
    director,
    genres_text,
    channel_names,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS imdb_reference (
    imdb_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    original_title TEXT,
    norm_title TEXT NOT NULL,
    year INTEGER,
    runtime_minutes INTEGER,
    genres TEXT NOT NULL DEFAULT '[]',
    imdb_rating REAL,
    imdb_votes INTEGER NOT NULL DEFAULT 0
);

CREATE VIRTUAL TABLE IF NOT EXISTS imdb_reference_fts USING fts5(
    imdb_id UNINDEXED,
    title,
    original_title,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS quota_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    units INTEGER NOT NULL,
    context TEXT
);

CREATE TABLE IF NOT EXISTS crawl_jobs (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    quota_spent INTEGER NOT NULL DEFAULT 0,
    summary TEXT
);

CREATE INDEX IF NOT EXISTS idx_movies_rating_votes ON movies(imdb_rating DESC, imdb_votes DESC);
CREATE INDEX IF NOT EXISTS idx_movies_votes ON movies(imdb_votes DESC);
CREATE INDEX IF NOT EXISTS idx_movies_year ON movies(year DESC);
CREATE INDEX IF NOT EXISTS idx_uploads_imdb_avail ON youtube_uploads(imdb_id, is_available);
CREATE INDEX IF NOT EXISTS idx_uploads_channel ON youtube_uploads(channel_id);
CREATE INDEX IF NOT EXISTS idx_uploads_indexed_at ON youtube_uploads(indexed_at DESC);
CREATE INDEX IF NOT EXISTS idx_imdb_ref_year_runtime ON imdb_reference(year, runtime_minutes);
CREATE INDEX IF NOT EXISTS idx_imdb_ref_norm_title ON imdb_reference(norm_title);
CREATE INDEX IF NOT EXISTS idx_quota_created ON quota_logs(created_at);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
    if "yt_video_count" not in cols:
        conn.execute("ALTER TABLE channels ADD COLUMN yt_video_count INTEGER")
    if "scanned_video_count" not in cols:
        conn.execute("ALTER TABLE channels ADD COLUMN scanned_video_count INTEGER NOT NULL DEFAULT 0")
    conn.commit()


def _flatten_lead_cast(lead_cast_json: str | None) -> str:
    if not lead_cast_json:
        return ""
    try:
        items = json.loads(lead_cast_json)
    except (TypeError, json.JSONDecodeError):
        return ""
    parts: list[str] = []
    for item in items:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            char = str(item.get("character") or "").strip()
            if name:
                parts.append(name)
            if char:
                parts.append(char)
        elif isinstance(item, str) and item.strip():
            parts.append(item.strip())
    return " ".join(parts)


def _flatten_genres(genres_json: str | None) -> str:
    if not genres_json:
        return ""
    try:
        items = json.loads(genres_json)
    except (TypeError, json.JSONDecodeError):
        return ""
    return " ".join(str(g).strip() for g in items if g)


def sync_movie_fts(conn: sqlite3.Connection, imdb_id: str) -> None:
    """Refresh the movies_fts entry for a single movie."""
    conn.execute("DELETE FROM movies_fts WHERE imdb_id = ?", (imdb_id,))
    row = conn.execute(
        """
        SELECT
            m.imdb_id,
            m.title,
            m.original_title,
            m.lead_cast,
            m.director,
            m.genres,
            (
                SELECT GROUP_CONCAT(DISTINCT c.name)
                FROM youtube_uploads u
                JOIN channels c ON c.channel_id = u.channel_id
                WHERE u.imdb_id = m.imdb_id
            ) AS channel_names
        FROM movies m
        WHERE m.imdb_id = ?
        """,
        (imdb_id,),
    ).fetchone()
    if not row:
        return

    channel_names = (row["channel_names"] or "").replace(",", " ")
    conn.execute(
        """
        INSERT INTO movies_fts (
            imdb_id, title, original_title, lead_cast_text, director, genres_text, channel_names
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["imdb_id"],
            row["title"] or "",
            row["original_title"] or "",
            _flatten_lead_cast(row["lead_cast"]),
            row["director"] or "",
            _flatten_genres(row["genres"]),
            channel_names,
        ),
    )


def rebuild_all_fts(conn: sqlite3.Connection) -> int:
    """Rebuild the entire movies_fts virtual table from movies + uploads + channels."""
    conn.execute("DELETE FROM movies_fts")
    rows = conn.execute(
        """
        SELECT
            m.imdb_id,
            m.title,
            m.original_title,
            m.lead_cast,
            m.director,
            m.genres,
            (
                SELECT GROUP_CONCAT(DISTINCT c.name)
                FROM youtube_uploads u
                JOIN channels c ON c.channel_id = u.channel_id
                WHERE u.imdb_id = m.imdb_id
            ) AS channel_names
        FROM movies m
        """
    ).fetchall()
    batch = [
        (
            r["imdb_id"],
            r["title"] or "",
            r["original_title"] or "",
            _flatten_lead_cast(r["lead_cast"]),
            r["director"] or "",
            _flatten_genres(r["genres"]),
            (r["channel_names"] or "").replace(",", " "),
        )
        for r in rows
    ]
    if batch:
        conn.executemany(
            """
            INSERT INTO movies_fts (
                imdb_id, title, original_title, lead_cast_text, director, genres_text, channel_names
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
    conn.commit()
    return len(batch)


_FTS_RESERVED = {"AND", "OR", "NOT", "NEAR"}


def build_fts_query(raw_query: str) -> str:
    """Convert raw user search text into a safe FTS5 prefix MATCH expression."""
    if not raw_query:
        return ""
    cleaned = re.sub(r'["*^:()\-+/\\,;!@#$%&=\[\]{}|<>?~`]+', " ", raw_query)
    tokens = [tok.strip() for tok in cleaned.split() if tok.strip()]
    safe_tokens: list[str] = []
    for tok in tokens:
        if tok.upper() in _FTS_RESERVED:
            safe_tokens.append(f'"{tok}"')
        else:
            safe_tokens.append(f'"{tok}"*')
    return " AND ".join(safe_tokens)


def log_quota(conn: sqlite3.Connection, endpoint: str, units: int = 1, context: str = "") -> None:
    conn.execute(
        "INSERT INTO quota_logs (created_at, endpoint, units, context) VALUES (?, ?, ?, ?)",
        (utc_now_iso(), endpoint, units, context),
    )
    conn.commit()


def get_quota_summary(conn: sqlite3.Connection) -> dict[str, int]:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_units = conn.execute(
        "SELECT COALESCE(SUM(units), 0) FROM quota_logs WHERE created_at LIKE ?",
        (f"{today_prefix}%",),
    ).fetchone()[0]
    total_units = conn.execute("SELECT COALESCE(SUM(units), 0) FROM quota_logs").fetchone()[0]
    return {
        "today_units": int(today_units),
        "total_units": int(total_units),
        "daily_limit": 10000,
    }
