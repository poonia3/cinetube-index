"""Low-RAM streaming importer for official IMDb non-commercial .tsv.gz datasets."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import Callable

import httpx

from backend.db import sync_movie_fts, utc_now_iso
from backend.services.matcher import canonicalize_for_match


IMDB_DATASETS_BASE = "https://datasets.imdbws.com"
DATASET_FILES = {
    "basics": "title.basics.tsv.gz",
    "ratings": "title.ratings.tsv.gz",
    "principals": "title.principals.tsv.gz",
    "names": "name.basics.tsv.gz",
}


def download_imdb_dataset(
    cache_dir: Path,
    filename: str,
    force: bool = False,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """Stream-download an official IMDb .tsv.gz file directly to disk without buffering in RAM."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / filename
    if target.exists() and not force:
        if log_cb:
            log_cb(f"Using cached IMDb file: {target.name}")
        return target

    url = f"{IMDB_DATASETS_BASE}/{filename}"
    if log_cb:
        log_cb(f"Streaming download {url} -> {target.name}...")

    tmp_target = target.with_suffix(target.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as resp:
        resp.raise_for_status()
        with open(tmp_target, "wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                if chunk:
                    fh.write(chunk)
    tmp_target.replace(target)
    return target


def _safe_int(value: str) -> int | None:
    if not value or value == r"\N":
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _safe_float(value: str) -> float | None:
    if not value or value == r"\N":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def import_imdb_basics_and_ratings(
    conn: sqlite3.Connection,
    basics_path: Path,
    ratings_path: Path | None = None,
    batch_size: int = 5000,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Stream-decompress title.basics.tsv.gz (strictly titleType == 'movie') and title.ratings.tsv.gz."""
    movies_imported = 0
    ratings_updated = 0

    if log_cb:
        log_cb(f"Streaming {basics_path.name} (filtering strictly to titleType == 'movie')...")

    batch: list[tuple] = []
    with gzip.open(basics_path, "rt", encoding="utf-8", errors="replace") as fh:
        header_line = fh.readline()
        if not header_line:
            return {"movies_imported": 0, "ratings_updated": 0}
        for line in fh:
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) < 9:
                continue
            tconst, title_type, primary_title, original_title, is_adult, start_year, _end_year, runtime, genres_raw = (
                cols[:9]
            )
            if title_type != "movie" or is_adult == "1":
                continue
            year = _safe_int(start_year)
            runtime_minutes = _safe_int(runtime)
            genres = (
                [g.strip() for g in genres_raw.split(",") if g.strip()]
                if genres_raw and genres_raw != r"\N"
                else []
            )
            orig = None if original_title == r"\N" else original_title
            batch.append(
                (
                    tconst,
                    primary_title,
                    orig,
                    canonicalize_for_match(primary_title),
                    year,
                    runtime_minutes,
                    json.dumps(genres, ensure_ascii=False),
                )
            )
            if len(batch) >= batch_size:
                conn.executemany(
                    """
                    INSERT INTO imdb_reference (
                        imdb_id, title, original_title, norm_title, year, runtime_minutes, genres
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(imdb_id) DO UPDATE SET
                        title = excluded.title,
                        original_title = excluded.original_title,
                        norm_title = excluded.norm_title,
                        year = excluded.year,
                        runtime_minutes = excluded.runtime_minutes,
                        genres = excluded.genres
                    """,
                    batch,
                )
                conn.commit()
                movies_imported += len(batch)
                batch.clear()

    if batch:
        conn.executemany(
            """
            INSERT INTO imdb_reference (
                imdb_id, title, original_title, norm_title, year, runtime_minutes, genres
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(imdb_id) DO UPDATE SET
                title = excluded.title,
                original_title = excluded.original_title,
                norm_title = excluded.norm_title,
                year = excluded.year,
                runtime_minutes = excluded.runtime_minutes,
                genres = excluded.genres
            """,
            batch,
        )
        conn.commit()
        movies_imported += len(batch)
        batch.clear()

    if ratings_path and ratings_path.exists():
        if log_cb:
            log_cb(f"Streaming {ratings_path.name} into imdb_reference...")
        r_batch: list[tuple] = []
        with gzip.open(ratings_path, "rt", encoding="utf-8", errors="replace") as fh:
            fh.readline()
            for line in fh:
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) < 3:
                    continue
                tconst, avg_raw, votes_raw = cols[:3]
                avg = _safe_float(avg_raw)
                votes = _safe_int(votes_raw) or 0
                if avg is None:
                    continue
                r_batch.append((avg, votes, tconst))
                if len(r_batch) >= batch_size:
                    conn.executemany(
                        "UPDATE imdb_reference SET imdb_rating = ?, imdb_votes = ? WHERE imdb_id = ?",
                        r_batch,
                    )
                    conn.commit()
                    ratings_updated += len(r_batch)
                    r_batch.clear()
        if r_batch:
            conn.executemany(
                "UPDATE imdb_reference SET imdb_rating = ?, imdb_votes = ? WHERE imdb_id = ?",
                r_batch,
            )
            conn.commit()
            ratings_updated += len(r_batch)

    if log_cb:
        log_cb("Rebuilding imdb_reference_fts index...")
    conn.execute("DELETE FROM imdb_reference_fts")
    conn.execute(
        """
        INSERT INTO imdb_reference_fts (imdb_id, title, original_title)
        SELECT imdb_id, title, COALESCE(original_title, '') FROM imdb_reference
        """
    )
    conn.commit()

    if log_cb:
        log_cb(f"IMDb import complete: {movies_imported} movies indexed.")
    return {"movies_imported": movies_imported, "ratings_updated": ratings_updated}


def _parse_characters(raw_chars: str) -> str:
    if not raw_chars or raw_chars == r"\N":
        return ""
    try:
        parsed = json.loads(raw_chars)
        if isinstance(parsed, list):
            return " / ".join(str(c).strip() for c in parsed if str(c).strip())
    except json.JSONDecodeError:
        pass
    return raw_chars.strip('[]" ')


def resolve_principals_for_matched_movies(
    conn: sqlite3.Connection,
    principals_path: Path,
    names_path: Path,
    imdb_ids: set[str] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Lazily resolve top 5 billed actor/actress lead cast + director ONLY for matched movies (low RAM)."""
    if imdb_ids is None:
        rows = conn.execute("SELECT imdb_id FROM movies").fetchall()
        target_ids = {str(r["imdb_id"]) for r in rows}
    else:
        target_ids = set(imdb_ids)

    if not target_ids:
        return 0

    if log_cb:
        log_cb(f"Streaming {principals_path.name} for {len(target_ids)} matched movies...")

    cast_by_movie: dict[str, list[tuple[int, str, str]]] = {}
    directors_by_movie: dict[str, list[tuple[int, str]]] = {}
    needed_nconsts: set[str] = set()

    with gzip.open(principals_path, "rt", encoding="utf-8", errors="replace") as fh:
        fh.readline()
        for line in fh:
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) < 6:
                continue
            tconst = cols[0]
            if tconst not in target_ids:
                continue
            ordering = _safe_int(cols[1]) or 99
            nconst = cols[2]
            category = cols[3]
            characters_raw = cols[5]

            if category in ("actor", "actress"):
                cast_by_movie.setdefault(tconst, []).append(
                    (ordering, nconst, _parse_characters(characters_raw))
                )
                needed_nconsts.add(nconst)
            elif category == "director":
                directors_by_movie.setdefault(tconst, []).append((ordering, nconst))
                needed_nconsts.add(nconst)

    if not needed_nconsts:
        return 0

    if log_cb:
        log_cb(f"Streaming {names_path.name} to resolve {len(needed_nconsts)} cast & director names...")

    name_map: dict[str, str] = {}
    with gzip.open(names_path, "rt", encoding="utf-8", errors="replace") as fh:
        fh.readline()
        for line in fh:
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) < 2:
                continue
            nconst = cols[0]
            if nconst in needed_nconsts:
                name_map[nconst] = cols[1]
                if len(name_map) >= len(needed_nconsts):
                    break

    now = utc_now_iso()
    updated = 0
    for tconst in target_ids:
        raw_cast = sorted(cast_by_movie.get(tconst, []), key=lambda x: x[0])[:5]
        lead_cast = [
            {"name": name_map[nconst], "character": char}
            for _ord, nconst, char in raw_cast
            if nconst in name_map
        ]
        raw_dirs = sorted(directors_by_movie.get(tconst, []), key=lambda x: x[0])
        dir_names = [name_map[nconst] for _ord, nconst in raw_dirs if nconst in name_map]
        director = ", ".join(dict.fromkeys(dir_names)) if dir_names else None

        if not lead_cast and not director:
            continue

        conn.execute(
            """
            UPDATE movies
            SET lead_cast = CASE WHEN ? != '[]' THEN ? ELSE lead_cast END,
                director = COALESCE(?, director),
                updated_at = ?
            WHERE imdb_id = ?
            """,
            (
                json.dumps(lead_cast, ensure_ascii=False),
                json.dumps(lead_cast, ensure_ascii=False),
                director,
                now,
                tconst,
            ),
        )
        sync_movie_fts(conn, tconst)
        updated += 1

    conn.commit()
    if log_cb:
        log_cb(f"Resolved lead cast & directors for {updated} movies.")
    return updated
