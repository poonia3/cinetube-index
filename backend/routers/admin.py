"""Background crawl/revalidation/TMDb job endpoints, live logs, and quota counter."""

from __future__ import annotations

import asyncio
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

from fastapi import APIRouter, HTTPException

from backend.config import get_settings
from backend.db import get_connection, get_quota_summary, utc_now_iso
from backend.schemas import (
    AdminStatusOut,
    CrawlJobTriggerIn,
    JobInfoOut,
    QuotaSummaryOut,
    RevalidateJobTriggerIn,
    TmdbJobTriggerIn,
)
from backend.services.crawler import (
    crawl_channel,
    purge_non_movie_uploads,
    revalidate_uploads,
    sync_channel_video_counts,
)
from backend.services.imdb_importer import (
    DATASET_FILES,
    download_imdb_dataset,
    import_imdb_basics_and_ratings,
)
from backend.services.matcher import auto_match_uploads, promote_unmatched_uploads
from backend.services.tmdb_client import (
    enrich_movies_with_tmdb,
    match_unmatched_uploads_via_tmdb,
)
from backend.services.youtube_client import YouTubeClient


router = APIRouter(prefix="/api/admin", tags=["admin"])


class JobManager:
    def __init__(self, max_logs: int = 300) -> None:
        self._logs: deque[str] = deque(maxlen=max_logs)
        self._active_task: asyncio.Task[Any] | None = None
        self._active_job: JobInfoOut | None = None

    def append_log(self, message: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        self._logs.append(f"[{ts}] {message}")

    @property
    def is_running(self) -> bool:
        return self._active_task is not None and not self._active_task.done()

    def get_logs(self) -> list[str]:
        return list(self._logs)

    def get_active_job(self) -> JobInfoOut | None:
        return self._active_job if self.is_running else None

    def start_job(
        self,
        job_type: str,
        coro_factory: Callable[[str, Callable[[str], None]], Coroutine[Any, Any, tuple[int, str]]],
    ) -> JobInfoOut:
        if self.is_running:
            raise HTTPException(status_code=409, detail="Another background job is already running.")

        settings = get_settings()
        job_id = uuid.uuid4().hex[:12]
        started_at = utc_now_iso()
        job_info = JobInfoOut(
            job_id=job_id,
            job_type=job_type,
            status="running",
            started_at=started_at,
        )
        self._active_job = job_info
        self._logs.clear()
        self.append_log(f"Started {job_type} job ({job_id}).")

        conn = get_connection(settings.database_path)
        try:
            conn.execute(
                "INSERT INTO crawl_jobs (job_id, job_type, status, started_at) VALUES (?, ?, 'running', ?)",
                (job_id, job_type, started_at),
            )
            conn.commit()
        finally:
            conn.close()

        async def _runner() -> None:
            status = "completed"
            quota_spent = 0
            summary = ""
            try:
                quota_spent, summary = await coro_factory(job_id, self.append_log)
                self.append_log(f"Job {job_id} completed: {summary}")
            except Exception as exc:
                status = "failed"
                summary = str(exc)
                self.append_log(f"Job {job_id} failed: {exc}")
            finally:
                finished_at = utc_now_iso()
                c2 = get_connection(settings.database_path)
                try:
                    c2.execute(
                        """
                        UPDATE crawl_jobs
                        SET status = ?, finished_at = ?, quota_spent = ?, summary = ?
                        WHERE job_id = ?
                        """,
                        (status, finished_at, quota_spent, summary, job_id),
                    )
                    c2.commit()
                finally:
                    c2.close()
                if self._active_job and self._active_job.job_id == job_id:
                    self._active_job = JobInfoOut(
                        job_id=job_id,
                        job_type=job_type,
                        status=status,
                        started_at=started_at,
                        finished_at=finished_at,
                        quota_spent=quota_spent,
                        summary=summary,
                    )

        self._active_task = asyncio.create_task(_runner())
        return job_info


job_manager = JobManager()


@router.get("/status", response_model=AdminStatusOut)
def get_admin_status() -> AdminStatusOut:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        quota = get_quota_summary(conn)
        rows = conn.execute(
            "SELECT * FROM crawl_jobs ORDER BY started_at DESC LIMIT 10"
        ).fetchall()
        recent_jobs = [
            JobInfoOut(
                job_id=r["job_id"],
                job_type=r["job_type"],
                status=r["status"],
                started_at=r["started_at"],
                finished_at=r["finished_at"],
                quota_spent=int(r["quota_spent"] or 0),
                summary=r["summary"],
            )
            for r in rows
        ]
    finally:
        conn.close()

    return AdminStatusOut(
        active_job=job_manager.get_active_job(),
        recent_jobs=recent_jobs,
        logs=job_manager.get_logs(),
        quota=QuotaSummaryOut(**quota),
    )


@router.post("/jobs/crawl", response_model=JobInfoOut, status_code=202)
async def trigger_crawl_job(payload: CrawlJobTriggerIn) -> JobInfoOut:
    settings = get_settings()

    async def _run(_job_id: str, log_cb: Callable[[str], None]) -> tuple[int, str]:
        conn = get_connection(settings.database_path)
        try:
            if payload.channel_id:
                channels = conn.execute(
                    "SELECT * FROM channels WHERE channel_id = ?", (payload.channel_id,)
                ).fetchall()
            else:
                channels = conn.execute("SELECT * FROM channels ORDER BY name").fetchall()

            if not channels:
                return 0, "No channels found to crawl."

            total_saved = 0
            async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
                await sync_channel_video_counts(conn, yt, [str(ch["channel_id"]) for ch in channels])
                for ch in channels:
                    try:
                        res = await crawl_channel(
                            conn=conn,
                            yt=yt,
                            channel_row=ch,
                            settings=settings,
                            max_videos=payload.max_videos,
                            force_refresh=payload.force_refresh,
                            log_cb=log_cb,
                        )
                        total_saved += res["saved"]
                    except Exception as exc:
                        log_cb(f"Channel {ch['name']} error: {exc}")
                spent = yt.quota_spent

            purge_non_movie_uploads(conn, log_cb=log_cb)
            match_stats = auto_match_uploads(conn, log_cb=log_cb)
            tmdb_match = await match_unmatched_uploads_via_tmdb(conn, settings, max_lookups=250, log_cb=log_cb)
            tmdb_stats = await enrich_movies_with_tmdb(conn, settings, log_cb=log_cb)
            promoted = promote_unmatched_uploads(conn, log_cb=log_cb)
            return (
                spent,
                f"Crawled {len(channels)} channel(s): {total_saved} uploads indexed, "
                f"{match_stats['matched'] + tmdb_match['matched']} IMDb/TMDb matched, "
                f"{tmdb_stats['enriched']} enriched, {promoted} fallback-indexed ({spent} units).",
            )
        finally:
            conn.close()

    return job_manager.start_job("crawl", _run)


@router.post("/jobs/revalidate", response_model=JobInfoOut, status_code=202)
async def trigger_revalidate_job(payload: RevalidateJobTriggerIn) -> JobInfoOut:
    settings = get_settings()

    async def _run(_job_id: str, log_cb: Callable[[str], None]) -> tuple[int, str]:
        conn = get_connection(settings.database_path)
        try:
            async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
                stats = await revalidate_uploads(
                    conn=conn,
                    yt=yt,
                    include_unavailable=payload.include_unavailable,
                    log_cb=log_cb,
                )
                spent = yt.quota_spent
            return (
                spent,
                f"Checked {stats['checked']} uploads: {stats['still_available']} active, "
                f"{stats['flagged_unavailable']} flagged unavailable ({spent} units).",
            )
        finally:
            conn.close()

    return job_manager.start_job("revalidate", _run)


@router.post("/jobs/enrich-tmdb", response_model=JobInfoOut, status_code=202)
async def trigger_tmdb_job(payload: TmdbJobTriggerIn) -> JobInfoOut:
    settings = get_settings()

    async def _run(_job_id: str, log_cb: Callable[[str], None]) -> tuple[int, str]:
        conn = get_connection(settings.database_path)
        try:
            tmdb_match = await match_unmatched_uploads_via_tmdb(conn, settings, max_lookups=300, log_cb=log_cb)
            stats = await enrich_movies_with_tmdb(conn, settings, force=payload.force, log_cb=log_cb)
            promoted = promote_unmatched_uploads(conn, log_cb=log_cb)
            return (
                0,
                f"TMDb matched {tmdb_match['matched']} uploads, enriched {stats['enriched']}/{stats['checked']} movies, "
                f"and promoted {promoted} fallback entries.",
            )
        finally:
            conn.close()

    return job_manager.start_job("enrich-tmdb", _run)


@router.post("/jobs/import-imdb", response_model=JobInfoOut, status_code=202)
async def trigger_imdb_import_job() -> JobInfoOut:
    settings = get_settings()

    async def _run(_job_id: str, log_cb: Callable[[str], None]) -> tuple[int, str]:
        def _sync_import() -> tuple[dict[str, int], dict[str, int]]:
            c = get_connection(settings.database_path)
            try:
                basics = download_imdb_dataset(settings.imdb_cache_dir, DATASET_FILES["basics"], log_cb=log_cb)
                ratings = download_imdb_dataset(settings.imdb_cache_dir, DATASET_FILES["ratings"], log_cb=log_cb)
                imp = import_imdb_basics_and_ratings(c, basics, ratings, log_cb=log_cb)
                matched = auto_match_uploads(c, log_cb=log_cb)
                return imp, matched
            finally:
                c.close()

        imp_stats, match_stats = await asyncio.to_thread(_sync_import)
        conn = get_connection(settings.database_path)
        try:
            tmdb_stats = await enrich_movies_with_tmdb(conn, settings, limit=400, log_cb=log_cb)
            promoted = promote_unmatched_uploads(conn, log_cb=log_cb)
        finally:
            conn.close()

        return (
            0,
            f"Imported {imp_stats['movies_imported']} IMDb movies, matched {match_stats['matched']} uploads, "
            f"enriched {tmdb_stats['enriched']} via TMDb, promoted {promoted} fallback entries.",
        )

    return job_manager.start_job("import-imdb", _run)
