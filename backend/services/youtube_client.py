"""Quota-safe YouTube Data API v3 REST client (NEVER calls search.list) + yt-dlp fallback."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from typing import Any, Callable

import httpx

from backend.db import log_quota


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
ALLOWED_ENDPOINTS = frozenset({"channels", "playlists", "playlistItems", "videos"})
PLAYLIST_API_ITEM_CAP = 20000

_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


def parse_iso8601_duration(iso_str: str | None) -> int:
    """Convert YouTube ISO-8601 duration strings (e.g. PT1H42M15S, P0D) into integer seconds."""
    if not iso_str:
        return 0
    match = _ISO_DURATION_RE.match(iso_str.strip().upper())
    if not match:
        return 0
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def derive_uploads_playlist_id(channel_id: str) -> str | None:
    """Convert a UC... channel ID to its UU... uploads playlist ID."""
    cid = channel_id.strip()
    if cid.startswith("UC") and len(cid) >= 12:
        return "UU" + cid[2:]
    return None


def pick_best_thumbnail(thumbnails: dict[str, Any] | None) -> str | None:
    if not thumbnails:
        return None
    for key in ("maxres", "standard", "high", "medium", "default"):
        entry = thumbnails.get(key)
        if isinstance(entry, dict) and entry.get("url"):
            return str(entry["url"])
    return None


async def yt_dlp_playlist_video_ids(
    playlist_id: str,
    limit: int | None = None,
) -> list[str]:
    """Stream video IDs from a YouTube playlist using yt-dlp --flat-playlist --dump-json."""
    url = f"https://www.youtube.com/playlist?list={playlist_id}"
    cmd = ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", url]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    video_ids: list[str] = []
    seen: set[str] = set()
    assert proc.stdout is not None
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        try:
            payload = json.loads(line.decode("utf-8", errors="ignore"))
        except json.JSONDecodeError:
            continue
        vid = payload.get("id")
        if vid and vid not in seen:
            seen.add(vid)
            video_ids.append(str(vid))
            if limit is not None and len(video_ids) >= limit:
                proc.terminate()
                break
    await proc.wait()
    return video_ids


class YouTubeClient:
    """Direct httpx client for YouTube Data API v3 with strict quota tracking.

    NEVER implements or allows the search.list endpoint (100 units/call).
    """

    def __init__(
        self,
        api_key: str,
        conn: sqlite3.Connection | None = None,
        on_quota_spent: Callable[[int, str], None] | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.conn = conn
        self.on_quota_spent = on_quota_spent
        self.quota_spent = 0
        self._client = httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "YouTubeClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, endpoint: str, params: dict[str, Any], context: str = "") -> dict[str, Any]:
        ep = endpoint.strip().lstrip("/")
        if "search" in ep.lower():
            raise RuntimeError("Forbidden YouTube endpoint: search.list is strictly prohibited.")
        if ep not in ALLOWED_ENDPOINTS:
            raise RuntimeError(f"Disallowed YouTube endpoint '{ep}'. Allowed: {sorted(ALLOWED_ENDPOINTS)}")
        if not self.api_key:
            raise RuntimeError("YOUTUBE_API_KEY is not configured in .env.")

        query = {**params, "key": self.api_key}
        resp = await self._client.get(f"{YOUTUBE_API_BASE}/{ep}", params=query)
        # Count 1 quota unit per YouTube Data API v3 list request
        self.quota_spent += 1
        if self.conn is not None:
            log_quota(self.conn, f"{ep}.list", 1, context)
        if self.on_quota_spent is not None:
            self.on_quota_spent(1, f"{ep}.list")

        if resp.status_code >= 400:
            try:
                err_msg = resp.json().get("error", {}).get("message", resp.text)
            except Exception:
                err_msg = resp.text
            raise httpx.HTTPStatusError(
                f"YouTube API {ep}.list failed ({resp.status_code}): {err_msg}",
                request=resp.request,
                response=resp,
            )
        return resp.json()

    async def resolve_channel(
        self,
        channel_id: str | None = None,
        handle: str | None = None,
    ) -> dict[str, Any] | None:
        """Resolve a UC... channel ID or @handle using channels.list (1 unit)."""
        params: dict[str, Any] = {"part": "snippet,contentDetails"}
        if channel_id:
            params["id"] = channel_id
        elif handle:
            params["forHandle"] = handle if handle.startswith("@") else f"@{handle}"
        else:
            return None

        data = await self._get("channels", params, context=channel_id or handle or "")
        items = data.get("items") or []
        if not items:
            return None
        item = items[0]
        snippet = item.get("snippet") or {}
        related = (item.get("contentDetails") or {}).get("relatedPlaylists") or {}
        return {
            "channel_id": item["id"],
            "name": snippet.get("title") or item["id"],
            "handle": snippet.get("customUrl") or handle,
            "region": snippet.get("country"),
            "uploads_playlist_id": related.get("uploads") or derive_uploads_playlist_id(item["id"]),
        }

    async def get_channels_statistics(self, channel_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Batch-fetch official public videoCount & uploads playlist IDs (1 unit per 50 channels)."""
        stats: dict[str, dict[str, Any]] = {}
        for idx in range(0, len(channel_ids), 50):
            chunk = [c for c in channel_ids[idx : idx + 50] if c]
            if not chunk:
                continue
            data = await self._get(
                "channels",
                {"part": "snippet,statistics,contentDetails", "id": ",".join(chunk)},
                context=f"channel_stats:{len(chunk)}",
            )
            for item in data.get("items") or []:
                cid = item["id"]
                s_obj = item.get("statistics") or {}
                related = (item.get("contentDetails") or {}).get("relatedPlaylists") or {}
                stats[cid] = {
                    "channel_id": cid,
                    "yt_video_count": int(s_obj.get("videoCount") or 0),
                    "uploads_playlist_id": related.get("uploads") or derive_uploads_playlist_id(cid),
                }
        return stats

    async def list_channel_playlists(
        self,
        channel_id: str,
        max_pages: int = 10,
    ) -> list[dict[str, Any]]:
        """List playlists for a channel via playlists.list (1 unit per 50 playlists)."""
        playlists: list[dict[str, Any]] = []
        page_token: str | None = None
        for _ in range(max_pages):
            params: dict[str, Any] = {
                "part": "snippet,contentDetails",
                "channelId": channel_id,
                "maxResults": 50,
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get("playlists", params, context=channel_id)
            for item in data.get("items") or []:
                snippet = item.get("snippet") or {}
                cd = item.get("contentDetails") or {}
                playlists.append(
                    {
                        "playlist_id": item["id"],
                        "title": snippet.get("title") or "",
                        "description": snippet.get("description") or "",
                        "item_count": int(cd.get("itemCount") or 0),
                    }
                )
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return playlists

    async def list_playlist_video_ids(
        self,
        playlist_id: str,
        max_items: int | None = None,
        use_yt_dlp_fallback: bool = True,
    ) -> list[str]:
        """Paginate playlistItems.list (1 unit per 50 items), respecting the 20,000-item API cap."""
        cap = PLAYLIST_API_ITEM_CAP if max_items is None else min(max_items, PLAYLIST_API_ITEM_CAP)
        video_ids: list[str] = []
        seen: set[str] = set()
        page_token: str | None = None
        hit_api_cap = False

        while len(video_ids) < cap:
            batch_size = min(50, cap - len(video_ids))
            params: dict[str, Any] = {
                "part": "contentDetails",
                "playlistId": playlist_id,
                "maxResults": batch_size,
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get("playlistItems", params, context=playlist_id)
            for item in data.get("items") or []:
                vid = (item.get("contentDetails") or {}).get("videoId")
                if vid and vid not in seen:
                    seen.add(vid)
                    video_ids.append(str(vid))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
            if len(video_ids) >= PLAYLIST_API_ITEM_CAP:
                hit_api_cap = True
                break

        if hit_api_cap and use_yt_dlp_fallback and (max_items is None or max_items > PLAYLIST_API_ITEM_CAP):
            fallback_ids = await yt_dlp_playlist_video_ids(playlist_id, limit=max_items)
            for vid in fallback_ids:
                if vid not in seen:
                    seen.add(vid)
                    video_ids.append(vid)

        return video_ids

    async def get_videos_batch(
        self,
        video_ids: list[str],
        part: str = "snippet,contentDetails,status",
    ) -> list[dict[str, Any]]:
        """Batch-fetch metadata for up to 50 video IDs per request (1 unit per 50 IDs)."""
        results: list[dict[str, Any]] = []
        for idx in range(0, len(video_ids), 50):
            chunk = video_ids[idx : idx + 50]
            if not chunk:
                continue
            data = await self._get(
                "videos",
                {"part": part, "id": ",".join(chunk)},
                context=f"batch:{len(chunk)}",
            )
            results.extend(data.get("items") or [])
        return results
