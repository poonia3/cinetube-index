"""Catalog search, sorting, filtering, movie detail, and manual match override endpoints."""

from __future__ import annotations

import json
import math
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from backend.config import get_settings
from backend.db import build_fts_query, get_connection, sync_movie_fts
from backend.schemas import (
    CastMember,
    ChannelOut,
    CountryOption,
    FiltersOut,
    MatchOverrideIn,
    MovieCardOut,
    MovieDetailOut,
    MoviesPageOut,
    YouTubeUploadOut,
)
from backend.services.matcher import compute_runtime_verification
from backend.services.region import (
    is_upload_available_in_country,
    parse_region_list,
    summarize_region_status,
)


router = APIRouter(prefix="/api", tags=["catalog"])

CURATED_COUNTRIES: list[tuple[str, str]] = [
    ("ALL", "All Regions (Global)"),
    ("US", "United States (US)"),
    ("GB", "United Kingdom (GB)"),
    ("CA", "Canada (CA)"),
    ("DE", "Germany (DE)"),
    ("FR", "France (FR)"),
    ("IN", "India (IN)"),
    ("KR", "South Korea (KR)"),
    ("JP", "Japan (JP)"),
    ("AU", "Australia (AU)"),
    ("AT", "Austria (AT)"),
    ("CH", "Switzerland (CH)"),
    ("BR", "Brazil (BR)"),
    ("RU", "Russia (RU)"),
    ("AE", "United Arab Emirates (AE)"),
]

SORT_CLAUSES: dict[str, str] = {
    "imdb_rating_desc": "COALESCE(m.imdb_rating, 0) DESC, m.imdb_votes DESC, m.title ASC",
    "imdb_rating_asc": "COALESCE(m.imdb_rating, 0) ASC, m.imdb_votes DESC, m.title ASC",
    "imdb_votes_desc": "m.imdb_votes DESC, COALESCE(m.imdb_rating, 0) DESC, m.title ASC",
    "year_desc": "COALESCE(m.year, 0) DESC, COALESCE(m.imdb_rating, 0) DESC",
    "year_asc": "COALESCE(m.year, 9999) ASC, COALESCE(m.imdb_rating, 0) DESC",
    "runtime_desc": "COALESCE(m.runtime_minutes, 0) DESC, COALESCE(m.imdb_rating, 0) DESC",
    "runtime_asc": "COALESCE(m.runtime_minutes, 9999) ASC, COALESCE(m.imdb_rating, 0) DESC",
    "recently_indexed": "latest_indexed_at DESC, COALESCE(m.imdb_rating, 0) DESC",
}


def _parse_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except json.JSONDecodeError:
        return []


def _parse_cast(raw: str | None) -> list[CastMember]:
    items = _parse_json_list(raw)
    result: list[CastMember] = []
    for item in items:
        if isinstance(item, dict) and item.get("name"):
            result.append(
                CastMember(
                    name=str(item["name"]),
                    character=str(item.get("character") or ""),
                )
            )
        elif isinstance(item, str) and item.strip():
            result.append(CastMember(name=item.strip(), character=""))
    return result


def _upload_availability_sql(country_code: str, params: dict[str, Any]) -> str:
    clauses = ["u.imdb_id = m.imdb_id", "u.is_available = 1"]
    if country_code != "ALL":
        params["country"] = country_code
        clauses.append(
            "("
            "(u.region_allowed IS NULL OR EXISTS ("
            "SELECT 1 FROM json_each(u.region_allowed) WHERE UPPER(value) = :country"
            ")) "
            "AND (u.region_blocked IS NULL OR NOT EXISTS ("
            "SELECT 1 FROM json_each(u.region_blocked) WHERE UPPER(value) = :country"
            "))"
            ")"
        )
    return " AND ".join(clauses)


@router.get("/movies", response_model=MoviesPageOut)
def list_movies(
    q: str = Query(default="", description="Full-text search across title, cast, director, genres, and studio"),
    sort: str = Query(default="imdb_rating_desc"),
    min_votes: int = Query(default=500, ge=0),
    min_rating: float = Query(default=0.0, ge=0.0, le=10.0),
    genres: list[str] | None = Query(default=None),
    year_min: int | None = Query(default=None, ge=1880, le=2050),
    year_max: int | None = Query(default=None, ge=1880, le=2050),
    channel_id: str | None = Query(default=None),
    captions_only: bool = Query(default=False),
    runtime_verified_only: bool = Query(default=False),
    country: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
) -> MoviesPageOut:
    settings = get_settings()
    country_code = (country or settings.user_country_code or "US").strip().upper()
    if not country_code:
        country_code = "ALL"

    order_by = SORT_CLAUSES.get(sort, SORT_CLAUSES["imdb_rating_desc"])

    # Normalize comma-separated or repeated genre params
    selected_genres: list[str] = []
    if genres:
        for g_item in genres:
            for part in g_item.split(","):
                cleaned = part.strip()
                if cleaned:
                    selected_genres.append(cleaned)

    params: dict[str, Any] = {
        "min_votes": min_votes,
        "min_rating": min_rating,
    }
    upload_cond = _upload_availability_sql(country_code, params)
    upload_filter_parts = [upload_cond]
    if channel_id:
        params["channel_id"] = channel_id.strip()
        upload_filter_parts.append("u.channel_id = :channel_id")
    if captions_only:
        upload_filter_parts.append("u.has_captions = 1")
    if runtime_verified_only:
        upload_filter_parts.append(
            "(m.imdb_id LIKE 'tt%' AND m.runtime_minutes > 0 "
            "AND ABS(u.duration_seconds - m.runtime_minutes * 60) <= m.runtime_minutes * 60 * 0.15)"
        )
    full_upload_cond = " AND ".join(upload_filter_parts)

    where_clauses_no_votes = [
        "COALESCE(m.imdb_rating, 0) >= :min_rating",
        f"EXISTS (SELECT 1 FROM youtube_uploads u WHERE {full_upload_cond})",
    ]

    if year_min is not None:
        params["year_min"] = year_min
        where_clauses_no_votes.append("m.year >= :year_min")
    if year_max is not None:
        params["year_max"] = year_max
        where_clauses_no_votes.append("m.year <= :year_max")

    for idx, genre in enumerate(selected_genres):
        key = f"genre_{idx}"
        params[key] = genre.lower()
        where_clauses_no_votes.append(
            f"EXISTS (SELECT 1 FROM json_each(m.genres) WHERE LOWER(value) = :{key})"
        )

    fts_join = ""
    fts_expr = build_fts_query(q)
    if fts_expr:
        fts_join = "JOIN movies_fts fts ON fts.imdb_id = m.imdb_id"
        params["fts_query"] = fts_expr
        where_clauses_no_votes.append("movies_fts MATCH :fts_query")

    where_clauses = ["m.imdb_votes >= :min_votes", *where_clauses_no_votes]
    where_sql = " AND ".join(where_clauses)
    where_no_votes_sql = " AND ".join(where_clauses_no_votes)

    conn = get_connection(settings.database_path)
    try:
        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM movies m {fts_join} WHERE {where_sql}",
                params,
            ).fetchone()[0]
        )
        if min_votes > 0:
            total_all_votes = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM movies m {fts_join} WHERE {where_no_votes_sql}",
                    params,
                ).fetchone()[0]
            )
        else:
            total_all_votes = total

        offset = (page - 1) * page_size
        params["limit"] = page_size
        params["offset"] = offset

        rows = conn.execute(
            f"""
            SELECT
                m.*,
                (
                    SELECT COUNT(*)
                    FROM youtube_uploads u
                    WHERE {full_upload_cond}
                ) AS upload_count,
                (
                    SELECT MAX(u.indexed_at)
                    FROM youtube_uploads u
                    WHERE {full_upload_cond}
                ) AS latest_indexed_at,
                (
                    SELECT MAX(u.has_captions)
                    FROM youtube_uploads u
                    WHERE {full_upload_cond}
                ) AS any_captions,
                (
                    SELECT MAX(u.embeddable)
                    FROM youtube_uploads u
                    WHERE {full_upload_cond}
                ) AS any_embeddable,
                (
                    SELECT u.duration_seconds
                    FROM youtube_uploads u
                    WHERE {full_upload_cond}
                    ORDER BY u.match_confidence DESC, u.duration_seconds DESC
                    LIMIT 1
                ) AS best_duration_seconds,
                (
                    SELECT u.thumbnail_url
                    FROM youtube_uploads u
                    WHERE {full_upload_cond} AND u.thumbnail_url IS NOT NULL AND u.thumbnail_url != ''
                    ORDER BY u.indexed_at DESC
                    LIMIT 1
                ) AS fallback_thumbnail_url,
                (
                    SELECT c.name
                    FROM youtube_uploads u
                    JOIN channels c ON c.channel_id = u.channel_id
                    WHERE {full_upload_cond}
                    ORDER BY u.indexed_at DESC
                    LIMIT 1
                ) AS primary_channel_name
            FROM movies m
            {fts_join}
            WHERE {where_sql}
            ORDER BY {order_by}
            LIMIT :limit OFFSET :offset
            """,
            params,
        ).fetchall()

        items: list[MovieCardOut] = []
        for r in rows:
            best_dur = int(r["best_duration_seconds"] or 0)
            _diff_pct, rt_verified = compute_runtime_verification(
                best_dur, r["runtime_minutes"], r["imdb_id"]
            )
            items.append(
                MovieCardOut(
                    imdb_id=r["imdb_id"],
                    title=r["title"],
                    original_title=r["original_title"],
                    year=r["year"],
                    runtime_minutes=r["runtime_minutes"],
                    imdb_rating=r["imdb_rating"],
                    imdb_votes=int(r["imdb_votes"] or 0),
                    genres=[str(g) for g in _parse_json_list(r["genres"])],
                    director=r["director"],
                    lead_cast=_parse_cast(r["lead_cast"]),
                    poster_url=r["poster_url"],
                    fallback_thumbnail_url=r["fallback_thumbnail_url"],
                    primary_channel_name=r["primary_channel_name"],
                    upload_count=int(r["upload_count"] or 0),
                    has_captions=bool(r["any_captions"]),
                    has_embeddable=bool(r["any_embeddable"]),
                    runtime_verified=rt_verified,
                    yt_duration_minutes=round(best_dur / 60) if best_dur > 0 else None,
                    latest_indexed_at=r["latest_indexed_at"],
                )
            )
    finally:
        conn.close()

    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return MoviesPageOut(
        items=items,
        total=total,
        total_all_votes=total_all_votes,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/movies/{imdb_id}", response_model=MovieDetailOut)
def get_movie_detail(
    imdb_id: str,
    country: str | None = Query(default=None),
) -> MovieDetailOut:
    settings = get_settings()
    country_code = (country or settings.user_country_code or "US").strip().upper() or "ALL"

    conn = get_connection(settings.database_path)
    try:
        movie = conn.execute("SELECT * FROM movies WHERE imdb_id = ?", (imdb_id,)).fetchone()
        if not movie:
            raise HTTPException(status_code=404, detail=f"Movie '{imdb_id}' not found.")

        upload_rows = conn.execute(
            """
            SELECT u.*, c.name AS channel_name
            FROM youtube_uploads u
            JOIN channels c ON c.channel_id = u.channel_id
            WHERE u.imdb_id = ?
            ORDER BY u.is_available DESC, u.has_captions DESC, u.indexed_at DESC
            """,
            (imdb_id,),
        ).fetchall()

        uploads: list[YouTubeUploadOut] = []
        fallback_thumb: str | None = None
        for u in upload_rows:
            reg_allowed = parse_region_list(u["region_allowed"])
            reg_blocked = parse_region_list(u["region_blocked"])
            avail_in_country = bool(u["is_available"]) and is_upload_available_in_country(
                reg_allowed, reg_blocked, country_code
            )
            if not fallback_thumb and u["thumbnail_url"]:
                fallback_thumb = u["thumbnail_url"]
            vid = str(u["video_id"])
            diff_pct, rt_verified = compute_runtime_verification(
                int(u["duration_seconds"]), movie["runtime_minutes"], movie["imdb_id"]
            )
            uploads.append(
                YouTubeUploadOut(
                    video_id=vid,
                    imdb_id=u["imdb_id"],
                    channel_id=u["channel_id"],
                    channel_name=u["channel_name"],
                    raw_title=u["raw_title"],
                    duration_seconds=int(u["duration_seconds"]),
                    thumbnail_url=u["thumbnail_url"],
                    has_captions=bool(u["has_captions"]),
                    region_allowed=reg_allowed,
                    region_blocked=reg_blocked,
                    embeddable=bool(u["embeddable"]),
                    is_available=bool(u["is_available"]),
                    match_confidence=u["match_confidence"],
                    match_status=u["match_status"],
                    available_in_country=avail_in_country,
                    region_status=(
                        "Unavailable"
                        if not u["is_available"]
                        else summarize_region_status(reg_allowed, reg_blocked, country_code)
                    ),
                    official_runtime_minutes=movie["runtime_minutes"] if str(movie["imdb_id"]).startswith("tt") else None,
                    runtime_diff_pct=diff_pct,
                    runtime_verified=rt_verified,
                    watch_url=f"https://www.youtube.com/watch?v={vid}",
                    embed_url=f"https://www.youtube-nocookie.com/embed/{vid}",
                    indexed_at=u["indexed_at"],
                    last_checked_at=u["last_checked_at"],
                )
            )

        synopsis = movie["synopsis"]
        if not synopsis and upload_rows:
            first_desc = (upload_rows[0]["description"] or "").strip()
            synopsis = first_desc[:1000] if first_desc else None

        return MovieDetailOut(
            imdb_id=movie["imdb_id"],
            title=movie["title"],
            original_title=movie["original_title"],
            year=movie["year"],
            runtime_minutes=movie["runtime_minutes"],
            imdb_rating=movie["imdb_rating"],
            imdb_votes=int(movie["imdb_votes"] or 0),
            genres=[str(g) for g in _parse_json_list(movie["genres"])],
            director=movie["director"],
            lead_cast=_parse_cast(movie["lead_cast"]),
            synopsis=synopsis,
            poster_url=movie["poster_url"],
            fallback_thumbnail_url=fallback_thumb,
            original_language=movie["original_language"],
            tmdb_id=movie["tmdb_id"],
            uploads=uploads,
        )
    finally:
        conn.close()


@router.get("/uploads/unmatched", response_model=list[YouTubeUploadOut])
def list_unmatched_uploads(limit: int = Query(default=30, ge=1, le=100)) -> list[YouTubeUploadOut]:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        rows = conn.execute(
            """
            SELECT u.*, c.name AS channel_name
            FROM youtube_uploads u
            JOIN channels c ON c.channel_id = u.channel_id
            WHERE u.imdb_id IS NULL
            ORDER BY u.indexed_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        out: list[YouTubeUploadOut] = []
        for u in rows:
            vid = str(u["video_id"])
            reg_allowed = parse_region_list(u["region_allowed"])
            reg_blocked = parse_region_list(u["region_blocked"])
            out.append(
                YouTubeUploadOut(
                    video_id=vid,
                    imdb_id=None,
                    channel_id=u["channel_id"],
                    channel_name=u["channel_name"],
                    raw_title=u["raw_title"],
                    duration_seconds=int(u["duration_seconds"]),
                    thumbnail_url=u["thumbnail_url"],
                    has_captions=bool(u["has_captions"]),
                    region_allowed=reg_allowed,
                    region_blocked=reg_blocked,
                    embeddable=bool(u["embeddable"]),
                    is_available=bool(u["is_available"]),
                    match_confidence=u["match_confidence"],
                    match_status=u["match_status"],
                    available_in_country=is_upload_available_in_country(
                        reg_allowed, reg_blocked, settings.user_country_code
                    ),
                    region_status=summarize_region_status(
                        reg_allowed, reg_blocked, settings.user_country_code
                    ),
                    watch_url=f"https://www.youtube.com/watch?v={vid}",
                    embed_url=f"https://www.youtube-nocookie.com/embed/{vid}",
                    indexed_at=u["indexed_at"],
                    last_checked_at=u["last_checked_at"],
                )
            )
        return out
    finally:
        conn.close()


@router.patch("/uploads/{video_id}/match")
def override_upload_match(video_id: str, payload: MatchOverrideIn) -> dict[str, Any]:
    """Manually link a YouTube upload to a specific IMDb ID or unmatch it."""
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        upload = conn.execute(
            "SELECT video_id, imdb_id FROM youtube_uploads WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        if not upload:
            raise HTTPException(status_code=404, detail=f"Upload '{video_id}' not found.")

        old_imdb_id = upload["imdb_id"]
        new_imdb_id = (payload.imdb_id or "").strip() or None

        if new_imdb_id is not None:
            movie = conn.execute(
                "SELECT imdb_id FROM movies WHERE imdb_id = ?", (new_imdb_id,)
            ).fetchone()
            if not movie:
                ref = conn.execute(
                    "SELECT * FROM imdb_reference WHERE imdb_id = ?", (new_imdb_id,)
                ).fetchone()
                if not ref:
                    raise HTTPException(
                        status_code=404,
                        detail=f"IMDb movie '{new_imdb_id}' does not exist in movies or imdb_reference.",
                    )
                conn.execute(
                    """
                    INSERT INTO movies (
                        imdb_id, title, original_title, year, runtime_minutes,
                        imdb_rating, imdb_votes, genres
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ref["imdb_id"],
                        ref["title"],
                        ref["original_title"],
                        ref["year"],
                        ref["runtime_minutes"],
                        ref["imdb_rating"],
                        ref["imdb_votes"],
                        ref["genres"],
                    ),
                )
            conn.execute(
                """
                UPDATE youtube_uploads
                SET imdb_id = ?, match_confidence = 100.0, match_status = 'manual'
                WHERE video_id = ?
                """,
                (new_imdb_id, video_id),
            )
        else:
            conn.execute(
                """
                UPDATE youtube_uploads
                SET imdb_id = NULL, match_confidence = NULL, match_status = 'unmatched_manual'
                WHERE video_id = ?
                """,
                (video_id,),
            )

        if old_imdb_id:
            sync_movie_fts(conn, old_imdb_id)
        if new_imdb_id:
            sync_movie_fts(conn, new_imdb_id)
        conn.commit()
        return {"video_id": video_id, "imdb_id": new_imdb_id, "match_status": "manual" if new_imdb_id else "unmatched_manual"}
    finally:
        conn.close()


@router.get("/filters", response_model=FiltersOut)
def get_filters() -> FiltersOut:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        genre_rows = conn.execute(
            """
            SELECT DISTINCT j.value AS genre
            FROM movies m, json_each(m.genres) j
            WHERE EXISTS (
                SELECT 1 FROM youtube_uploads u WHERE u.imdb_id = m.imdb_id AND u.is_available = 1
            )
            ORDER BY j.value ASC
            """
        ).fetchall()
        genres = [str(r["genre"]) for r in genre_rows if r["genre"]]

        bounds = conn.execute(
            """
            SELECT MIN(m.year) AS min_year, MAX(m.year) AS max_year
            FROM movies m
            WHERE m.year IS NOT NULL
              AND EXISTS (SELECT 1 FROM youtube_uploads u WHERE u.imdb_id = m.imdb_id AND u.is_available = 1)
            """
        ).fetchone()

        ch_rows = conn.execute(
            """
            SELECT
                c.*,
                COUNT(CASE WHEN u.is_available = 1 THEN 1 END) AS upload_count,
                COUNT(DISTINCT CASE WHEN u.is_available = 1 AND u.imdb_id LIKE 'tt%' THEN u.imdb_id END) AS imdb_matched_count
            FROM channels c
            LEFT JOIN youtube_uploads u ON u.channel_id = c.channel_id
            GROUP BY c.channel_id
            ORDER BY c.name ASC
            """
        ).fetchall()

        channels = [
            ChannelOut(
                channel_id=r["channel_id"],
                name=r["name"],
                handle=r["handle"],
                region=r["region"],
                crawl_mode=r["crawl_mode"],
                fallback_to_uploads=bool(r["fallback_to_uploads"]),
                playlist_keywords=[str(k) for k in _parse_json_list(r["playlist_keywords"])],
                last_crawled_at=r["last_crawled_at"],
                upload_count=int(r["upload_count"] or 0),
                yt_video_count=r["yt_video_count"],
                scanned_video_count=int(r["scanned_video_count"] or 0),
                imdb_matched_count=int(r["imdb_matched_count"] or 0),
            )
            for r in ch_rows
        ]
    finally:
        conn.close()

    default_cc = (settings.user_country_code or "US").upper()
    countries = [CountryOption(code=code, label=label) for code, label in CURATED_COUNTRIES]
    if default_cc not in {c.code for c in countries}:
        countries.insert(1, CountryOption(code=default_cc, label=f"{default_cc}"))

    return FiltersOut(
        genres=genres,
        channels=channels,
        year_min=bounds["min_year"] if bounds else None,
        year_max=bounds["max_year"] if bounds else None,
        default_country=default_cc,
        countries=countries,
    )
