"""Curated studio/distributor channel listing and creation endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from backend.config import get_settings
from backend.db import get_connection
from backend.schemas import ChannelCreateIn, ChannelOut
from backend.services.registry import add_channel_to_registry, parse_channel_input
from backend.services.youtube_client import YouTubeClient


router = APIRouter(prefix="/api/channels", tags=["channels"])


@router.get("", response_model=list[ChannelOut])
def list_channels() -> list[ChannelOut]:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        rows = conn.execute(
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
        result: list[ChannelOut] = []
        for r in rows:
            try:
                kws = json.loads(r["playlist_keywords"] or "[]")
            except json.JSONDecodeError:
                kws = []
            result.append(
                ChannelOut(
                    channel_id=r["channel_id"],
                    name=r["name"],
                    handle=r["handle"],
                    region=r["region"],
                    crawl_mode=r["crawl_mode"],
                    fallback_to_uploads=bool(r["fallback_to_uploads"]),
                    playlist_keywords=[str(k) for k in kws],
                    last_crawled_at=r["last_crawled_at"],
                    upload_count=int(r["upload_count"] or 0),
                    yt_video_count=r["yt_video_count"],
                    scanned_video_count=int(r["scanned_video_count"] or 0),
                    imdb_matched_count=int(r["imdb_matched_count"] or 0),
                )
            )
        return result
    finally:
        conn.close()


@router.post("", response_model=ChannelOut, status_code=201)
async def create_channel(payload: ChannelCreateIn) -> ChannelOut:
    settings = get_settings()
    try:
        parsed = parse_channel_input(payload.identifier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    channel_id = parsed["channel_id"]
    handle = parsed["handle"]
    name = (payload.name or "").strip() or None
    region = (payload.region or "US").strip().upper()

    conn = get_connection(settings.database_path)
    try:
        if settings.youtube_api_key and (not channel_id or not name):
            try:
                async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
                    resolved = await yt.resolve_channel(channel_id=channel_id, handle=handle)
                    if resolved:
                        channel_id = resolved["channel_id"]
                        name = name or resolved["name"]
                        handle = handle or resolved.get("handle")
                        region = region or resolved.get("region") or "US"
            except Exception as exc:
                if not channel_id:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Failed to resolve YouTube channel '{payload.identifier}': {exc}",
                    ) from exc

        if not channel_id:
            raise HTTPException(
                status_code=400,
                detail="Please enter a YouTube UC... channel ID or configure YOUTUBE_API_KEY to resolve @handles.",
            )

        saved = add_channel_to_registry(
            conn,
            settings.channels_json_path,
            {
                "channel_id": channel_id,
                "handle": handle,
                "name": name or channel_id,
                "region": region,
                "crawl_mode": payload.crawl_mode,
                "fallback_to_uploads": payload.fallback_to_uploads,
                "playlist_keywords": payload.playlist_keywords,
            },
        )
        return ChannelOut(
            channel_id=saved["channel_id"],
            name=saved["name"],
            handle=saved.get("handle"),
            region=saved.get("region"),
            crawl_mode=saved["crawl_mode"],
            fallback_to_uploads=saved["fallback_to_uploads"],
            playlist_keywords=saved["playlist_keywords"],
            last_crawled_at=None,
            upload_count=0,
        )
    finally:
        conn.close()
