"""Optional TMDb API client for high-res posters, synopses, credits, and smart title matching."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any, Callable

import httpx
from rapidfuzz import fuzz

from backend.config import Settings
from backend.db import sync_movie_fts, utc_now_iso
from backend.services.matcher import (
    canonicalize_for_match,
    cleanup_orphaned_fallback_movie,
    extract_description_hints,
    extract_title_candidates,
    is_runtime_within_tolerance,
)


TMDB_API_BASE = "https://api.themoviedb.org/3"
TMDB_POSTER_BASE = "https://image.tmdb.org/t/p/w500"


class TMDbClient:
    """Async TMDb v3/v4 client supporting Bearer Read Access Token and v3 api_key with retries."""

    def __init__(
        self,
        api_key: str = "",
        read_access_token: str = "",
        timeout: float = 15.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.read_access_token = read_access_token.strip()
        headers = {"Accept": "application/json"}
        if self.read_access_token:
            headers["Authorization"] = f"Bearer {self.read_access_token}"
        self._client = httpx.AsyncClient(headers=headers, timeout=timeout)

    @property
    def is_configured(self) -> bool:
        return bool(self.read_access_token or self.api_key)

    async def __aenter__(self) -> "TMDbClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        q = dict(params or {})
        if not self.read_access_token and self.api_key:
            q["api_key"] = self.api_key

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._client.get(f"{TMDB_API_BASE}{path}", params=q)
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", "1.0"))
                    await asyncio.sleep(min(retry_after, 3.0))
                    continue
                if resp.status_code >= 500 and attempt < 2:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise
        if last_exc:
            raise last_exc
        return {}

    async def find_by_imdb_id(self, imdb_id: str) -> dict[str, Any] | None:
        """Query /find/{imdb_id}?external_source=imdb_id and return parsed movie fields."""
        if not self.is_configured:
            return None
        data = await self._get_json(f"/find/{imdb_id}", {"external_source": "imdb_id"})
        movie_results = data.get("movie_results") or []
        if not movie_results:
            return None
        hit = movie_results[0]
        poster_path = hit.get("poster_path")
        return {
            "tmdb_id": hit.get("id"),
            "poster_url": f"{TMDB_POSTER_BASE}{poster_path}" if poster_path else None,
            "synopsis": (hit.get("overview") or "").strip() or None,
            "original_language": hit.get("original_language"),
        }

    async def get_movie_details(self, tmdb_id: int) -> dict[str, Any] | None:
        """Fetch /movie/{tmdb_id}?append_to_response=credits,external_ids."""
        if not self.is_configured:
            return None
        data = await self._get_json(
            f"/movie/{tmdb_id}",
            {"append_to_response": "credits,external_ids"},
        )
        if not data or not data.get("id"):
            return None
        poster_path = data.get("poster_path")
        credits = data.get("credits") or {}
        cast_raw = credits.get("cast") or []
        lead_cast = [
            {
                "name": str(c.get("name") or "").strip(),
                "character": str(c.get("character") or "").strip(),
            }
            for c in cast_raw[:5]
            if c.get("name")
        ]
        crew_raw = credits.get("crew") or []
        directors = [
            str(c.get("name") or "").strip()
            for c in crew_raw
            if c.get("job") == "Director" and c.get("name")
        ]
        director = ", ".join(dict.fromkeys(directors)) if directors else None
        genres = [str(g.get("name") or "").strip() for g in (data.get("genres") or []) if g.get("name")]
        ext_ids = data.get("external_ids") or {}
        imdb_id = (ext_ids.get("imdb_id") or data.get("imdb_id") or "").strip() or None
        release_date = str(data.get("release_date") or "")
        year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else None

        return {
            "tmdb_id": int(data["id"]),
            "imdb_id": imdb_id,
            "title": str(data.get("title") or "").strip(),
            "original_title": str(data.get("original_title") or "").strip() or None,
            "year": year,
            "runtime_minutes": int(data["runtime"]) if data.get("runtime") else None,
            "genres": genres,
            "director": director,
            "lead_cast": lead_cast,
            "poster_url": f"{TMDB_POSTER_BASE}{poster_path}" if poster_path else None,
            "synopsis": (data.get("overview") or "").strip() or None,
            "original_language": data.get("original_language"),
            "vote_average": float(data["vote_average"]) if data.get("vote_average") else None,
            "vote_count": int(data.get("vote_count") or 0),
        }

    async def search_movie(self, query: str, year: int | None = None) -> list[dict[str, Any]]:
        if not self.is_configured or not query.strip():
            return []
        params: dict[str, Any] = {"query": query.strip(), "include_adult": "false"}
        if year is not None:
            params["year"] = year
        data = await self._get_json("/search/movie", params)
        return data.get("results") or []


async def enrich_movies_with_tmdb(
    conn: sqlite3.Connection,
    settings: Settings,
    force: bool = False,
    limit: int | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Enrich canonical tt... movies with TMDb posters, synopses, lead cast, and directors."""
    client = TMDbClient(
        api_key=settings.tmdb_api_key,
        read_access_token=settings.tmdb_read_access_token,
    )
    if not client.is_configured:
        if log_cb:
            log_cb("TMDb key/token not configured; skipping TMDb enrichment (using YouTube thumbnails/descriptions).")
        await client.close()
        return {"checked": 0, "enriched": 0, "skipped": 0}

    if force:
        where = "WHERE imdb_id LIKE 'tt%'"
    else:
        where = (
            "WHERE imdb_id LIKE 'tt%' AND ("
            "poster_url IS NULL OR poster_url = '' OR tmdb_id IS NULL "
            "OR director IS NULL OR director = '' "
            "OR lead_cast IS NULL OR lead_cast = '[]'"
            ")"
        )
    limit_sql = f"LIMIT {int(limit)}" if limit is not None else ""
    rows = conn.execute(
        f"SELECT imdb_id, title, tmdb_id, poster_url, director, lead_cast FROM movies {where} "
        f"ORDER BY imdb_votes DESC {limit_sql}"
    ).fetchall()

    if not rows:
        await client.close()
        return {"checked": 0, "enriched": 0, "skipped": 0}

    sem = asyncio.Semaphore(6)
    results: list[tuple[str, str, dict[str, Any] | None, str | None]] = []

    async def _fetch_one(row: sqlite3.Row) -> tuple[str, str, dict[str, Any] | None, str | None]:
        imdb_id = str(row["imdb_id"])
        title = str(row["title"])
        needs_credits = not row["director"] or not row["lead_cast"] or row["lead_cast"] == "[]"
        existing_tmdb_id = row["tmdb_id"]

        async with sem:
            try:
                tmdb_id = existing_tmdb_id
                found: dict[str, Any] | None = None
                if not tmdb_id:
                    found = await client.find_by_imdb_id(imdb_id)
                    if not found:
                        return imdb_id, title, None, None
                    tmdb_id = found.get("tmdb_id")

                if tmdb_id and (needs_credits or not row["poster_url"]):
                    details = await client.get_movie_details(int(tmdb_id))
                    if details:
                        return imdb_id, title, details, None
                return imdb_id, title, found, None
            except Exception as exc:
                return imdb_id, title, None, f"{type(exc).__name__}: {exc}"

    async with client:
        results = await asyncio.gather(*(_fetch_one(r) for r in rows))

    checked = len(results)
    enriched = 0
    skipped = 0
    now = utc_now_iso()

    for imdb_id, title, info, err in results:
        if err:
            if log_cb and skipped < 10:
                log_cb(f"TMDb lookup failed for {imdb_id} ({title}): {err}")
            skipped += 1
            continue
        if not info:
            skipped += 1
            continue

        lead_cast_json = json.dumps(info.get("lead_cast") or [], ensure_ascii=False)
        genres_json = json.dumps(info.get("genres") or [], ensure_ascii=False)
        synopsis = info.get("synopsis")

        conn.execute(
            """
            UPDATE movies
            SET poster_url = COALESCE(?, poster_url),
                synopsis = CASE
                    WHEN ? IS NOT NULL AND length(?) > 20 THEN ?
                    ELSE synopsis
                END,
                original_language = COALESCE(?, original_language),
                tmdb_id = COALESCE(?, tmdb_id),
                director = COALESCE(?, director),
                lead_cast = CASE
                    WHEN (lead_cast IS NULL OR lead_cast = '[]') AND ? != '[]' THEN ?
                    ELSE lead_cast
                END,
                genres = CASE
                    WHEN (genres IS NULL OR genres = '[]') AND ? != '[]' THEN ?
                    ELSE genres
                END,
                updated_at = ?
            WHERE imdb_id = ?
            """,
            (
                info.get("poster_url"),
                synopsis,
                synopsis,
                synopsis,
                info.get("original_language"),
                info.get("tmdb_id"),
                info.get("director"),
                lead_cast_json,
                lead_cast_json,
                genres_json,
                genres_json,
                now,
                imdb_id,
            ),
        )
        sync_movie_fts(conn, imdb_id)
        enriched += 1

    conn.commit()
    if log_cb:
        log_cb(f"TMDb enriched {enriched}/{checked} movies (posters, synopses, cast & directors).")
    return {"checked": checked, "enriched": enriched, "skipped": skipped}


async def match_unmatched_uploads_via_tmdb(
    conn: sqlite3.Connection,
    settings: Settings,
    max_lookups: int = 250,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Use TMDb /search/movie + /movie/{id}?append_to_response=external_ids,credits to match uploads IMDb missed."""
    client = TMDbClient(
        api_key=settings.tmdb_api_key,
        read_access_token=settings.tmdb_read_access_token,
    )
    if not client.is_configured:
        await client.close()
        return {"checked": 0, "matched": 0}

    uploads = conn.execute(
        """
        SELECT video_id, imdb_id, raw_title, cleaned_title, extracted_year,
               duration_seconds, description, thumbnail_url
        FROM youtube_uploads
        WHERE match_status IN ('unmatched', 'fallback')
          AND (imdb_id IS NULL OR imdb_id LIKE 'yt:%')
          AND is_available = 1
        ORDER BY CASE WHEN match_status = 'unmatched' THEN 0 ELSE 1 END, indexed_at DESC
        LIMIT ?
        """,
        (max_lookups,),
    ).fetchall()

    if not uploads:
        await client.close()
        return {"checked": 0, "matched": 0}

    if log_cb:
        log_cb(f"Running TMDb smart matching on {len(uploads)} unmatched uploads...")

    sem = asyncio.Semaphore(5)

    def _is_non_latin(text: str) -> bool:
        letters = [ch for ch in text if ch.isalpha()]
        if not letters:
            return False
        ascii_letters = sum(1 for ch in letters if ch.isascii())
        return (ascii_letters / len(letters)) < 0.3

    async def _resolve_upload(up: sqlite3.Row) -> tuple[sqlite3.Row, dict[str, Any] | None, float]:
        cand_titles, year = extract_title_candidates(up["raw_title"])
        desc_tags, desc_year = extract_description_hints(up["description"])
        if not cand_titles and up["cleaned_title"]:
            cand_titles = [str(up["cleaned_title"])]
        if year is None:
            year = up["extracted_year"] or desc_year
        if not cand_titles:
            return up, None, 0.0

        compact_tags = {t.lower() for t in desc_tags}
        queries = [q for q in cand_titles[:4] if len(canonicalize_for_match(q)) >= 3][:3]

        async with sem:
            for query in queries:
                q_norm = canonicalize_for_match(query)
                non_latin = _is_non_latin(query)
                try:
                    hits = await client.search_movie(query, year=year)
                    if not hits and year is not None:
                        hits = await client.search_movie(query, year=None)
                    if not hits:
                        continue

                    scored_hits: list[tuple[float, dict[str, Any]]] = []
                    for rank_idx, hit in enumerate(hits[:5]):
                        t1 = canonicalize_for_match(str(hit.get("title") or ""))
                        t2 = canonicalize_for_match(str(hit.get("original_title") or ""))
                        t1_compact = t1.replace(" ", "")
                        hashtag_boost = 0.0
                        if t1_compact and len(t1_compact) >= 5:
                            for ct in compact_tags:
                                if float(fuzz.ratio(ct, t1_compact)) >= 88.0:
                                    hashtag_boost = 15.0
                                    break

                        sim = max(
                            float(fuzz.ratio(q_norm, t1)) if t1 else 0.0,
                            float(fuzz.token_sort_ratio(q_norm, t1)) if t1 else 0.0,
                            float(fuzz.ratio(q_norm, t2)) if t2 else 0.0,
                            float(fuzz.token_sort_ratio(q_norm, t2)) if t2 else 0.0,
                        )
                        if non_latin and rank_idx < 3:
                            # TMDb matches Devanagari/Cyrillic/Hangul natively to Latin titles;
                            # require runtime verification below (and reward hashtag corroboration)
                            eff_score = max(sim, 90.0 - rank_idx * 2.0) + hashtag_boost
                            scored_hits.append((eff_score, hit))
                        elif sim + hashtag_boost >= 86.0:
                            scored_hits.append(
                                (sim + hashtag_boost + min(5.0, float(hit.get("vote_count") or 0) / 1000.0), hit)
                            )
                    scored_hits.sort(key=lambda x: x[0], reverse=True)

                    for sim_score, hit in scored_hits[:2]:
                        details = await client.get_movie_details(int(hit["id"]))
                        if not details or not details.get("imdb_id"):
                            continue
                        rt = details.get("runtime_minutes")
                        tol = 0.15 if non_latin else 0.18
                        if not rt:
                            if non_latin:
                                continue
                        elif not is_runtime_within_tolerance(int(up["duration_seconds"]), rt, tolerance=tol):
                            continue
                        return up, details, min(99.0, round(sim_score, 2))
                except Exception:
                    continue
        return up, None, 0.0

    async with client:
        resolved = await asyncio.gather(*(_resolve_upload(u) for u in uploads))

    matched = 0
    now = utc_now_iso()

    for up, details, confidence in resolved:
        if not details or not details.get("imdb_id"):
            continue
        imdb_id = str(details["imdb_id"])
        old_imdb_id = up["imdb_id"]

        # Pull authentic IMDb rating & vote count from local imdb_reference if available
        ref = conn.execute(
            "SELECT imdb_rating, imdb_votes, genres, runtime_minutes, year FROM imdb_reference WHERE imdb_id = ?",
            (imdb_id,),
        ).fetchone()
        imdb_rating = ref["imdb_rating"] if ref and ref["imdb_rating"] is not None else details.get("vote_average")
        imdb_votes = int(ref["imdb_votes"]) if ref and ref["imdb_votes"] else int(details.get("vote_count") or 0)

        genres_list = details.get("genres") or []
        if not genres_list and ref and ref["genres"]:
            try:
                genres_list = json.loads(ref["genres"])
            except json.JSONDecodeError:
                genres_list = []

        conn.execute(
            """
            INSERT INTO movies (
                imdb_id, title, original_title, year, runtime_minutes,
                imdb_rating, imdb_votes, genres, director, lead_cast,
                synopsis, poster_url, original_language, tmdb_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(imdb_id) DO UPDATE SET
                poster_url = COALESCE(excluded.poster_url, movies.poster_url),
                synopsis = COALESCE(excluded.synopsis, movies.synopsis),
                director = COALESCE(excluded.director, movies.director),
                lead_cast = CASE
                    WHEN (movies.lead_cast IS NULL OR movies.lead_cast = '[]') THEN excluded.lead_cast
                    ELSE movies.lead_cast
                END,
                imdb_rating = COALESCE(movies.imdb_rating, excluded.imdb_rating),
                imdb_votes = CASE
                    WHEN excluded.imdb_votes > movies.imdb_votes THEN excluded.imdb_votes
                    ELSE movies.imdb_votes
                END,
                tmdb_id = COALESCE(excluded.tmdb_id, movies.tmdb_id),
                updated_at = excluded.updated_at
            """,
            (
                imdb_id,
                details["title"],
                details.get("original_title"),
                details.get("year") or (ref["year"] if ref else None),
                details.get("runtime_minutes") or (ref["runtime_minutes"] if ref else None),
                imdb_rating,
                imdb_votes,
                json.dumps(genres_list, ensure_ascii=False),
                details.get("director"),
                json.dumps(details.get("lead_cast") or [], ensure_ascii=False),
                details.get("synopsis") or (up["description"] or "")[:1200] or None,
                details.get("poster_url") or up["thumbnail_url"],
                details.get("original_language"),
                details.get("tmdb_id"),
                now,
            ),
        )
        conn.execute(
            """
            UPDATE youtube_uploads
            SET imdb_id = ?, match_confidence = ?, match_status = 'auto'
            WHERE video_id = ?
            """,
            (imdb_id, confidence, up["video_id"]),
        )
        cleanup_orphaned_fallback_movie(conn, old_imdb_id)
        sync_movie_fts(conn, imdb_id)
        matched += 1

    conn.commit()
    if log_cb:
        log_cb(f"TMDb smart matcher resolved {matched}/{len(uploads)} uploads to canonical IMDb movies.")
    return {"checked": len(uploads), "matched": matched}
