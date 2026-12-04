"""Curated legal YouTube channel registry management (data/channels.json <-> SQLite)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{10,}$")
HANDLE_RE = re.compile(r"^@[A-Za-z0-9._-]+$")


def parse_channel_input(raw: str) -> dict[str, str | None]:
    """Parse a YouTube channel ID, @handle, or channel URL."""
    text = raw.strip()
    if not text:
        raise ValueError("Channel identifier cannot be empty.")

    if CHANNEL_ID_RE.match(text):
        return {"channel_id": text, "handle": None}
    if HANDLE_RE.match(text):
        return {"channel_id": None, "handle": text}

    if "youtube.com" in text or "youtu.be" in text or text.startswith("http"):
        parsed = urlparse(text if "://" in text else f"https://{text}")
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0].lower() == "channel" and CHANNEL_ID_RE.match(parts[1]):
            return {"channel_id": parts[1], "handle": None}
        if parts and parts[0].startswith("@"):
            return {"channel_id": None, "handle": parts[0]}
        if len(parts) >= 2 and parts[0].lower() in {"c", "user"}:
            return {"channel_id": None, "handle": f"@{parts[1]}"}

    # Treat bare handle without leading @ as a handle
    if re.match(r"^[A-Za-z0-9._-]+$", text):
        return {"channel_id": None, "handle": f"@{text}"}

    raise ValueError(f"Unrecognized YouTube channel identifier or URL: {raw}")


def load_channels_json(json_path: Path) -> list[dict[str, Any]]:
    if not json_path.exists():
        return []
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []
    return data


def save_channels_json(json_path: Path, channels: list[dict[str, Any]]) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(channels, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def sync_channels_from_json(conn: sqlite3.Connection, json_path: Path) -> int:
    """Upsert channels from data/channels.json into the SQLite channels table."""
    entries = load_channels_json(json_path)
    count = 0
    for item in entries:
        channel_id = str(item.get("channel_id") or "").strip()
        name = str(item.get("name") or channel_id).strip()
        if not channel_id:
            continue
        handle = item.get("handle")
        region = (item.get("region") or "").upper() or None
        crawl_mode = item.get("crawl_mode") or "playlists"
        fallback_to_uploads = 1 if item.get("fallback_to_uploads", True) else 0
        keywords = json.dumps(item.get("playlist_keywords") or [], ensure_ascii=False)
        conn.execute(
            """
            INSERT INTO channels (
                channel_id, name, handle, region, crawl_mode, fallback_to_uploads, playlist_keywords
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                name = excluded.name,
                handle = COALESCE(excluded.handle, channels.handle),
                region = COALESCE(excluded.region, channels.region),
                crawl_mode = excluded.crawl_mode,
                fallback_to_uploads = excluded.fallback_to_uploads,
                playlist_keywords = excluded.playlist_keywords
            """,
            (channel_id, name, handle, region, crawl_mode, fallback_to_uploads, keywords),
        )
        count += 1
    conn.commit()
    return count


def add_channel_to_registry(
    conn: sqlite3.Connection,
    json_path: Path,
    channel_data: dict[str, Any],
) -> dict[str, Any]:
    """Persist a new or updated studio channel to both SQLite and data/channels.json."""
    channel_id = str(channel_data["channel_id"]).strip()
    name = str(channel_data.get("name") or channel_id).strip()
    handle = channel_data.get("handle")
    region = (channel_data.get("region") or "US").strip().upper()
    crawl_mode = channel_data.get("crawl_mode") or "playlists"
    if crawl_mode not in {"playlists", "uploads_fallback", "uploads_only"}:
        crawl_mode = "playlists"
    fallback_to_uploads = bool(channel_data.get("fallback_to_uploads", True))
    playlist_keywords = [
        str(k).strip() for k in (channel_data.get("playlist_keywords") or []) if str(k).strip()
    ]
    if not playlist_keywords:
        playlist_keywords = ["full movie", "complete film", "feature", "watch free"]

    normalized = {
        "channel_id": channel_id,
        "handle": handle,
        "name": name,
        "region": region,
        "crawl_mode": crawl_mode,
        "fallback_to_uploads": fallback_to_uploads,
        "playlist_keywords": playlist_keywords,
    }

    conn.execute(
        """
        INSERT INTO channels (
            channel_id, name, handle, region, crawl_mode, fallback_to_uploads, playlist_keywords
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            name = excluded.name,
            handle = COALESCE(excluded.handle, channels.handle),
            region = excluded.region,
            crawl_mode = excluded.crawl_mode,
            fallback_to_uploads = excluded.fallback_to_uploads,
            playlist_keywords = excluded.playlist_keywords
        """,
        (
            channel_id,
            name,
            handle,
            region,
            crawl_mode,
            1 if fallback_to_uploads else 0,
            json.dumps(playlist_keywords, ensure_ascii=False),
        ),
    )
    conn.commit()

    existing = load_channels_json(json_path)
    updated = False
    for idx, entry in enumerate(existing):
        if entry.get("channel_id") == channel_id or (
            handle and entry.get("handle") and entry.get("handle").lower() == handle.lower()
        ):
            existing[idx] = normalized
            updated = True
            break
    if not updated:
        existing.append(normalized)
    save_channels_json(json_path, existing)

    return normalized


def update_channel_id_in_db_and_json(
    conn: sqlite3.Connection,
    json_path: Path,
    old_channel_id: str,
    new_channel_id: str,
    handle: str | None = None,
) -> None:
    """Update a placeholder channel_id to a verified UC... ID in both DB and JSON."""
    if old_channel_id == new_channel_id:
        return

    existing_new = conn.execute(
        "SELECT 1 FROM channels WHERE channel_id = ?", (new_channel_id,)
    ).fetchone()
    if not existing_new:
        old_row = conn.execute(
            "SELECT * FROM channels WHERE channel_id = ?", (old_channel_id,)
        ).fetchone()
        if old_row:
            conn.execute(
                """
                INSERT INTO channels (
                    channel_id, name, handle, region, crawl_mode, fallback_to_uploads, playlist_keywords, last_crawled_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_channel_id,
                    old_row["name"],
                    handle or old_row["handle"],
                    old_row["region"],
                    old_row["crawl_mode"],
                    old_row["fallback_to_uploads"],
                    old_row["playlist_keywords"],
                    old_row["last_crawled_at"],
                ),
            )
            conn.execute(
                "UPDATE youtube_uploads SET channel_id = ? WHERE channel_id = ?",
                (new_channel_id, old_channel_id),
            )
            conn.execute("DELETE FROM channels WHERE channel_id = ?", (old_channel_id,))
            conn.commit()

    entries = load_channels_json(json_path)
    changed = False
    for entry in entries:
        if entry.get("channel_id") == old_channel_id:
            entry["channel_id"] = new_channel_id
            if handle:
                entry["handle"] = handle
            changed = True
    if changed:
        save_channels_json(json_path, entries)
