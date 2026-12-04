"""Quota-safe YouTube movie ingestion pipeline and batch availability revalidator."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable

from backend.config import Settings
from backend.db import sync_movie_fts, utc_now_iso
from backend.services.matcher import cleanup_orphaned_fallback_movie, normalize_youtube_title
from backend.services.registry import update_channel_id_in_db_and_json
from backend.services.youtube_client import (
    YouTubeClient,
    derive_uploads_playlist_id,
    parse_iso8601_duration,
    pick_best_thumbnail,
)


GLOBAL_PLAYLIST_KEYWORDS = (
    "full movie",
    "full movies",
    "complete film",
    "complete movie",
    "feature film",
    "feature",
    "watch free",
    "free movie",
    "free movies",
    "ganzer film",
    "spielfilm",
    "película completa",
    "pelicula completa",
    "film complet",
    "полный фильм",
    "전체영화",
)

_MOVIE_PLAYLIST_REGEXES = (
    re.compile(r"\bfull\b.*\b(?:movie|film|moive)s?\b", re.IGNORECASE),
    re.compile(r"\bcomplete\b.*\b(?:movie|film|saga)s?\b", re.IGNORECASE),
    re.compile(
        r"\b(?:4k|hd|free|hindi|english|bollywood|tamil|telugu|marathi|classic|action|comedy|horror|western|sci[- ]?fi)\s+(?:movie|film)s?\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:film\s+complet[io]|film\s+inter[io]|ganze\s+filme?|фильмы|영화)", re.IGNORECASE),
)

_NON_MOVIE_TITLE_RE = re.compile(
    r"\b(?:"
    r"jukebox|audio\s+songs?|video\s+songs?|non[- ]?stop\s+songs?|hit\s+songs?|full\s+album"
    r"|best\s+(?:comedy\s+|action\s+|romantic\s+|fight\s+)?scenes?"
    r"|comedy\s+scenes?|back\s+to\s+back\s+scenes?|scene\s+compilation|movie\s+scenes?"
    r"|scenes?\s+compilation|best\s+moments|funny\s+scenes?"
    r"|24/7|live\s+stream|livestream"
    r"|full\s+episode|all\s+episodes|episodes?\s+\d+\s*[-–to]+\s*\d+|season\s+\d+\s+episode\s+\d+"
    r"|making\s+of\b|behind\s+the\s+scenes|song\s+mashup|songs?\s+collection"
    r")\b",
    re.IGNORECASE,
)


def is_probable_non_movie_title(raw_title: str) -> bool:
    """Return True if a >=45m video title clearly indicates a song jukebox, scene compilation, or TV episode."""
    if not raw_title:
        return False
    return bool(_NON_MOVIE_TITLE_RE.search(raw_title))


def purge_non_movie_uploads(conn: sqlite3.Connection, log_cb: Callable[[str], None] | None = None) -> int:
    """Remove previously indexed non-movie jukeboxes/compilations and any orphaned yt:... rows."""
    rows = conn.execute(
        "SELECT video_id, imdb_id, raw_title FROM youtube_uploads WHERE match_status != 'manual'"
    ).fetchall()
    removed = 0
    for r in rows:
        # Never purge uploads verified against a real canonical IMDb movie
        if r["imdb_id"] and str(r["imdb_id"]).startswith("tt"):
            continue
        if is_probable_non_movie_title(str(r["raw_title"] or "")):
            old_imdb = r["imdb_id"]
            conn.execute("DELETE FROM youtube_uploads WHERE video_id = ?", (r["video_id"],))
            cleanup_orphaned_fallback_movie(conn, old_imdb)
            removed += 1
    if removed:
        conn.commit()
        if log_cb:
            log_cb(f"Filtered out {removed} non-movie compilations/jukeboxes from catalog.")
    return removed


def _select_movie_playlists(
    playlists: list[dict[str, Any]],
    channel_keywords: list[str],
    ignore_tiny: bool = False,
) -> list[dict[str, Any]]:
    keywords = [kw.strip().lower() for kw in (*GLOBAL_PLAYLIST_KEYWORDS, *channel_keywords) if kw.strip()]
    selected: list[dict[str, Any]] = []
    for pl in playlists:
        if ignore_tiny and int(pl.get("item_count") or 0) <= 2:
            continue
        haystack = f"{pl.get('title', '')} {pl.get('description', '')}"
        haystack_low = haystack.lower()
        if any(kw in haystack_low for kw in keywords) or any(rx.search(haystack) for rx in _MOVIE_PLAYLIST_REGEXES):
            selected.append(pl)
    return selected


def _parse_region_restriction(content_details: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (region_allowed_json, region_blocked_json), preserving NULL when absent."""
    rr = content_details.get("regionRestriction")
    if not isinstance(rr, dict):
        return None, None
    allowed_json: str | None = None
    blocked_json: str | None = None
    if "allowed" in rr and isinstance(rr["allowed"], list):
        allowed_json = json.dumps([str(c).upper() for c in rr["allowed"]])
    if "blocked" in rr and isinstance(rr["blocked"], list):
        blocked_json = json.dumps([str(c).upper() for c in rr["blocked"]])
    return allowed_json, blocked_json


async def sync_channel_video_counts(
    conn: sqlite3.Connection,
    yt: YouTubeClient,
    channel_ids: list[str],
) -> dict[str, int]:
    """Fetch official YouTube total videoCount for channels in a single batched channels.list call."""
    if not channel_ids:
        return {}
    stats = await yt.get_channels_statistics(channel_ids)
    counts: dict[str, int] = {}
    for cid, info in stats.items():
        cnt = int(info.get("yt_video_count") or 0)
        counts[cid] = cnt
        conn.execute(
            "UPDATE channels SET yt_video_count = ? WHERE channel_id = ?",
            (cnt, cid),
        )
    conn.commit()
    return counts


async def crawl_channel(
    conn: sqlite3.Connection,
    yt: YouTubeClient,
    channel_row: sqlite3.Row,
    settings: Settings,
    max_videos: int | None = None,
    force_refresh: bool = False,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Crawl a single allowlisted channel using playlists.list + UU... uploads -> playlistItems.list -> videos.list."""
    channel_id = str(channel_row["channel_id"])
    channel_name = str(channel_row["name"])
    handle = channel_row["handle"]
    crawl_mode = str(channel_row["crawl_mode"] or "playlists")
    fallback_to_uploads = bool(channel_row["fallback_to_uploads"])
    try:
        ch_keywords = json.loads(channel_row["playlist_keywords"] or "[]")
    except json.JSONDecodeError:
        ch_keywords = []

    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    _log(f"Starting crawl for {channel_name} ({channel_id}) [mode={crawl_mode}]")

    # Fetch playlists (and resolve placeholder handles if needed)
    resolved_uploads_pl: str | None = None
    playlists: list[dict[str, Any]] = []
    if crawl_mode != "uploads_only":
        try:
            playlists = await yt.list_channel_playlists(channel_id)
        except Exception as exc:
            if handle:
                _log(f"Resolving handle {handle} via channels.list...")
                resolved = await yt.resolve_channel(handle=handle)
                if resolved and resolved.get("channel_id"):
                    new_id = resolved["channel_id"]
                    update_channel_id_in_db_and_json(
                        conn, settings.channels_json_path, channel_id, new_id, handle=handle
                    )
                    channel_id = new_id
                    resolved_uploads_pl = resolved.get("uploads_playlist_id")
                    _log(f"Updated {channel_name} channel ID to {channel_id}")
                    playlists = await yt.list_channel_playlists(channel_id)
                else:
                    raise exc
            else:
                raise exc

    uploads_pl = resolved_uploads_pl or derive_uploads_playlist_id(channel_id)
    target_playlist_ids: list[str] = []

    if crawl_mode == "uploads_only":
        if uploads_pl:
            _log(f"Scanning channel uploads playlist ({uploads_pl}) for {channel_name}.")
            target_playlist_ids.append(uploads_pl)
    elif fallback_to_uploads or crawl_mode == "uploads_fallback":
        # Scan matched multi-video movie playlists FIRST (optimal for mega-channels that mix
        # songs/trailers into recent uploads) and then fall through to UU... uploads playlist.
        matched_multi = _select_movie_playlists(playlists, ch_keywords, ignore_tiny=True)
        for pl in matched_multi:
            if pl["playlist_id"] not in target_playlist_ids:
                target_playlist_ids.append(pl["playlist_id"])
        if uploads_pl and uploads_pl not in target_playlist_ids:
            target_playlist_ids.append(uploads_pl)
        _log(
            f"Scanning {len(matched_multi)} matched movie playlist(s) + uploads ({uploads_pl}) "
            f"(out of {len(playlists)} total playlists) on {channel_name}."
        )
    else:
        matched_all = _select_movie_playlists(playlists, ch_keywords, ignore_tiny=False)
        _log(f"Found {len(playlists)} playlists on {channel_name}; {len(matched_all)} matched.")
        target_playlist_ids = [pl["playlist_id"] for pl in matched_all]

    # When max_videos is None -> full exhaustive scan up to 20,000 items.
    # For small bounded tests (e.g. max_videos=5), keep scan tiny (<=10 items).
    if max_videos is None:
        scan_cap: int | None = None
    elif max_videos < 100:
        scan_cap = max_videos * 2
    else:
        scan_cap = min(20000, max_videos)

    collected_ids: list[str] = []
    seen_ids: set[str] = set()
    for pl_id in target_playlist_ids:
        remaining = None if scan_cap is None else max(0, scan_cap - len(collected_ids))
        if remaining == 0:
            break
        try:
            ids = await yt.list_playlist_video_ids(pl_id, max_items=remaining)
        except Exception as exc:
            _log(f"Warning: failed reading playlist {pl_id}: {exc}")
            continue
        for vid in ids:
            if vid not in seen_ids:
                seen_ids.add(vid)
                collected_ids.append(vid)
                if scan_cap is not None and len(collected_ids) >= scan_cap:
                    break

    if not force_refresh and collected_ids:
        existing_set: set[str] = set()
        for idx in range(0, len(collected_ids), 500):
            chunk = collected_ids[idx : idx + 500]
            rows = conn.execute(
                f"SELECT video_id FROM youtube_uploads WHERE video_id IN ({','.join('?' for _ in chunk)})",
                chunk,
            ).fetchall()
            existing_set.update(r["video_id"] for r in rows)
        to_fetch = [vid for vid in collected_ids if vid not in existing_set]
    else:
        to_fetch = list(collected_ids)

    if max_videos is not None and len(to_fetch) > max_videos:
        to_fetch = to_fetch[:max_videos]

    _log(f"Scanned {len(collected_ids)} video IDs ({len(to_fetch)} new to fetch via videos.list).")

    min_seconds = settings.min_duration_minutes * 60
    saved = 0
    skipped_short = 0
    skipped_non_movie = 0
    now = utc_now_iso()

    if to_fetch:
        items = await yt.get_videos_batch(to_fetch, part="snippet,contentDetails,status")
        for item in items:
            vid = item.get("id")
            if not vid:
                continue
            snippet = item.get("snippet") or {}
            cd = item.get("contentDetails") or {}
            status = item.get("status") or {}

            duration_seconds = parse_iso8601_duration(cd.get("duration"))
            if duration_seconds < min_seconds:
                skipped_short += 1
                continue

            raw_title = str(snippet.get("title") or "").strip()
            if is_probable_non_movie_title(raw_title):
                skipped_non_movie += 1
                continue

            cleaned_title, extracted_year = normalize_youtube_title(raw_title)
            region_allowed, region_blocked = _parse_region_restriction(cd)
            has_captions = 1 if str(cd.get("caption", "")).lower() == "true" else 0
            privacy_status = str(status.get("privacyStatus") or "public")
            embeddable = 1 if status.get("embeddable", True) else 0
            is_available = 1 if privacy_status == "public" else 0
            thumb = pick_best_thumbnail(snippet.get("thumbnails"))

            conn.execute(
                """
                INSERT INTO youtube_uploads (
                    video_id, channel_id, raw_title, cleaned_title, extracted_year,
                    description, published_at, duration_seconds, thumbnail_url,
                    has_captions, region_allowed, region_blocked,
                    privacy_status, embeddable, is_available, indexed_at, last_checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    raw_title = excluded.raw_title,
                    cleaned_title = excluded.cleaned_title,
                    extracted_year = excluded.extracted_year,
                    description = excluded.description,
                    duration_seconds = excluded.duration_seconds,
                    thumbnail_url = COALESCE(excluded.thumbnail_url, youtube_uploads.thumbnail_url),
                    has_captions = excluded.has_captions,
                    region_allowed = excluded.region_allowed,
                    region_blocked = excluded.region_blocked,
                    privacy_status = excluded.privacy_status,
                    embeddable = excluded.embeddable,
                    is_available = excluded.is_available,
                    last_checked_at = excluded.last_checked_at
                """,
                (
                    vid,
                    channel_id,
                    raw_title,
                    cleaned_title,
                    extracted_year,
                    snippet.get("description") or "",
                    snippet.get("publishedAt"),
                    duration_seconds,
                    thumb,
                    has_captions,
                    region_allowed,
                    region_blocked,
                    privacy_status,
                    embeddable,
                    is_available,
                    now,
                    now,
                ),
            )
            saved += 1

    conn.execute(
        """
        UPDATE channels
        SET last_crawled_at = ?,
            scanned_video_count = MAX(COALESCE(scanned_video_count, 0), ?)
        WHERE channel_id = ?
        """,
        (now, len(collected_ids), channel_id),
    )
    conn.commit()
    _log(
        f"Finished {channel_name}: indexed {saved} full-length movies "
        f"(filtered {skipped_short} <{settings.min_duration_minutes}m, {skipped_non_movie} compilations/jukeboxes)."
    )
    return {
        "collected": len(collected_ids),
        "fetched": len(to_fetch),
        "saved": saved,
        "skipped_short": skipped_short,
        "skipped_non_movie": skipped_non_movie,
    }


async def revalidate_uploads(
    conn: sqlite3.Connection,
    yt: YouTubeClient,
    include_unavailable: bool = False,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Re-check video IDs in batches of 50 to flag private/deleted/geo-blocked uploads without deleting rows."""
    where_clause = "" if include_unavailable else "WHERE is_available = 1"
    rows = conn.execute(f"SELECT video_id, imdb_id FROM youtube_uploads {where_clause}").fetchall()
    video_ids = [str(r["video_id"]) for r in rows]
    imdb_by_vid = {str(r["video_id"]): r["imdb_id"] for r in rows}

    if log_cb:
        log_cb(f"Revalidating {len(video_ids)} YouTube uploads in batches of 50...")

    if not video_ids:
        return {"checked": 0, "still_available": 0, "flagged_unavailable": 0}

    returned_items = await yt.get_videos_batch(video_ids, part="contentDetails,status")
    returned_map = {str(item["id"]): item for item in returned_items if item.get("id")}

    now = utc_now_iso()
    still_available = 0
    flagged_unavailable = 0
    touched_imdb_ids: set[str] = set()

    for vid in video_ids:
        item = returned_map.get(vid)
        if item is None:
            conn.execute(
                """
                UPDATE youtube_uploads
                SET is_available = 0, privacy_status = 'unavailable', last_checked_at = ?
                WHERE video_id = ?
                """,
                (now, vid),
            )
            flagged_unavailable += 1
        else:
            cd = item.get("contentDetails") or {}
            status = item.get("status") or {}
            privacy_status = str(status.get("privacyStatus") or "public")
            is_avail = 1 if privacy_status == "public" else 0
            embeddable = 1 if status.get("embeddable", True) else 0
            has_captions = 1 if str(cd.get("caption", "")).lower() == "true" else 0
            region_allowed, region_blocked = _parse_region_restriction(cd)

            conn.execute(
                """
                UPDATE youtube_uploads
                SET is_available = ?, privacy_status = ?, embeddable = ?, has_captions = ?,
                    region_allowed = ?, region_blocked = ?, last_checked_at = ?
                WHERE video_id = ?
                """,
                (
                    is_avail,
                    privacy_status,
                    embeddable,
                    has_captions,
                    region_allowed,
                    region_blocked,
                    now,
                    vid,
                ),
            )
            if is_avail:
                still_available += 1
            else:
                flagged_unavailable += 1

        if imdb_by_vid.get(vid):
            touched_imdb_ids.add(str(imdb_by_vid[vid]))

    for imdb_id in touched_imdb_ids:
        sync_movie_fts(conn, imdb_id)

    conn.commit()
    if log_cb:
        log_cb(
            f"Revalidation complete: {still_available} active, "
            f"{flagged_unavailable} flagged unavailable (historical records preserved)."
        )
    return {
        "checked": len(video_ids),
        "still_available": still_available,
        "flagged_unavailable": flagged_unavailable,
    }
