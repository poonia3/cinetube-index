"""Command-line interface for Legal YouTube Movie Indexer (python -m backend.cli)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from backend.config import get_settings
from backend.db import get_connection, get_quota_summary, init_db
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
    resolve_principals_for_matched_movies,
)
from backend.services.matcher import auto_match_uploads, promote_unmatched_uploads
from backend.services.registry import (
    add_channel_to_registry,
    parse_channel_input,
    sync_channels_from_json,
)
from backend.services.seed_demo import seed_demo_data
from backend.services.tmdb_client import (
    enrich_movies_with_tmdb,
    match_unmatched_uploads_via_tmdb,
)
from backend.services.youtube_client import YouTubeClient


def _log(msg: str) -> None:
    print(msg, flush=True)


def cmd_init_db(_args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        count = sync_channels_from_json(conn, settings.channels_json_path)
        _log(f"Initialized database at {settings.database_path} and synced {count} studio channels.")
    finally:
        conn.close()
    return 0


def cmd_seed_demo(_args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        stats = seed_demo_data(conn, settings.channels_json_path)
        _log(
            f"Seeded demo catalog at {settings.database_path}: "
            f"{stats['channels']} channels, {stats['movies']} movies, "
            f"{stats['uploads']} legal uploads, {stats['fts_indexed']} FTS5 records."
        )
    finally:
        conn.close()
    return 0


async def _add_channel_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        parsed = parse_channel_input(args.identifier)
        channel_id = parsed["channel_id"]
        handle = parsed["handle"]
        name = args.name
        region = args.region

        if settings.youtube_api_key and (not channel_id or not name):
            async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
                resolved = await yt.resolve_channel(channel_id=channel_id, handle=handle)
                if resolved:
                    channel_id = resolved["channel_id"]
                    name = name or resolved["name"]
                    handle = handle or resolved.get("handle")
                    region = region or resolved.get("region") or "US"

        if not channel_id:
            _log(
                "Error: Could not resolve handle to a UC... channel ID "
                "(provide a UC... ID directly or set YOUTUBE_API_KEY in .env)."
            )
            return 1

        keywords = [k.strip() for k in (args.keywords or "").split(",") if k.strip()]
        entry = add_channel_to_registry(
            conn,
            settings.channels_json_path,
            {
                "channel_id": channel_id,
                "handle": handle,
                "name": name or channel_id,
                "region": region or "US",
                "crawl_mode": args.crawl_mode,
                "fallback_to_uploads": not args.no_uploads_fallback,
                "playlist_keywords": keywords,
            },
        )
        _log(f"Added channel to registry & DB: {entry['name']} ({entry['channel_id']})")
    finally:
        conn.close()
    return 0


async def _crawl_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        sync_channels_from_json(conn, settings.channels_json_path)

        if args.channel:
            rows = conn.execute(
                "SELECT * FROM channels WHERE channel_id = ? OR LOWER(name) = LOWER(?) OR LOWER(handle) = LOWER(?)",
                (args.channel, args.channel, args.channel),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM channels ORDER BY name").fetchall()

        if not rows:
            _log("No matching channels found in registry.")
            return 1

        async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
            await sync_channel_video_counts(conn, yt, [str(r["channel_id"]) for r in rows])
            for row in rows:
                try:
                    await crawl_channel(
                        conn=conn,
                        yt=yt,
                        channel_row=row,
                        settings=settings,
                        max_videos=args.max_videos,
                        force_refresh=args.force,
                        log_cb=_log,
                    )
                except Exception as exc:
                    _log(f"Error crawling {row['name']}: {exc}")
            _log(f"Crawl session YouTube API quota spent: {yt.quota_spent} unit(s).")

        purge_non_movie_uploads(conn, log_cb=_log)
        match_stats = auto_match_uploads(conn, log_cb=_log)
        _log(f"Auto-match summary: checked={match_stats['checked']}, matched={match_stats['matched']}.")

        if not args.skip_tmdb:
            tmdb_match = await match_unmatched_uploads_via_tmdb(conn, settings, max_lookups=250, log_cb=_log)
            _log(f"TMDb smart match summary: {tmdb_match}")
            tmdb_stats = await enrich_movies_with_tmdb(conn, settings, log_cb=_log)
            _log(f"TMDb enrichment summary: {tmdb_stats}")

        promoted = promote_unmatched_uploads(conn, log_cb=_log)
        if promoted:
            _log(f"Promoted {promoted} remaining legal uploads into fallback catalog entries.")

        quota = get_quota_summary(conn)
        _log(f"Daily estimated quota usage: {quota['today_units']} / {quota['daily_limit']} units.")
    finally:
        conn.close()
    return 0


async def _revalidate_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        async with YouTubeClient(settings.youtube_api_key, conn=conn) as yt:
            stats = await revalidate_uploads(
                conn=conn,
                yt=yt,
                include_unavailable=args.all,
                log_cb=_log,
            )
            _log(f"Revalidation stats: {stats} | Quota spent: {yt.quota_spent} unit(s).")
    finally:
        conn.close()
    return 0


def cmd_import_imdb(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        cache_dir = settings.imdb_cache_dir

        basics = Path(args.basics) if args.basics else download_imdb_dataset(cache_dir, DATASET_FILES["basics"], log_cb=_log)
        ratings = Path(args.ratings) if args.ratings else download_imdb_dataset(cache_dir, DATASET_FILES["ratings"], log_cb=_log)

        import_imdb_basics_and_ratings(conn, basics, ratings, log_cb=_log)
        match_stats = auto_match_uploads(conn, log_cb=_log)
        _log(f"Auto-matched uploads: {match_stats}")
        promoted = promote_unmatched_uploads(conn, log_cb=_log)
        if promoted:
            _log(f"Promoted {promoted} unmatched legal uploads.")

        if not args.skip_principals:
            principals = (
                Path(args.principals)
                if args.principals
                else download_imdb_dataset(cache_dir, DATASET_FILES["principals"], log_cb=_log)
            )
            names = (
                Path(args.names)
                if args.names
                else download_imdb_dataset(cache_dir, DATASET_FILES["names"], log_cb=_log)
            )
            resolve_principals_for_matched_movies(conn, principals, names, log_cb=_log)
    finally:
        conn.close()
    return 0


async def _enrich_tmdb_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        stats = await enrich_movies_with_tmdb(conn, settings, force=args.force, log_cb=_log)
        _log(f"TMDb enrichment complete: {stats}")
    finally:
        conn.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli",
        description="Legal YouTube Movie Indexer CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialize SQLite schema and sync data/channels.json")
    sub.add_parser("seed-demo", help="Populate 25 realistic demo movies for immediate testing")

    p_add = sub.add_parser("channel-add", help="Add a legal studio YouTube channel")
    p_add.add_argument("identifier", help="YouTube channel ID (UC...), @handle, or URL")
    p_add.add_argument("--name", default="", help="Display name for the studio channel")
    p_add.add_argument("--region", default="US", help="ISO-2 region code (e.g. US, IN, DE)")
    p_add.add_argument(
        "--crawl-mode",
        choices=["playlists", "uploads_fallback", "uploads_only"],
        default="playlists",
    )
    p_add.add_argument("--keywords", default="", help="Comma-separated playlist keyword hints")
    p_add.add_argument("--no-uploads-fallback", action="store_true")

    p_crawl = sub.add_parser("crawl", help="Run quota-safe YouTube channel crawl")
    p_crawl.add_argument("--channel", default="", help="Optional single channel ID, handle, or name")
    p_crawl.add_argument("--max-videos", type=int, default=None, help="Optional cap on video IDs per channel")
    p_crawl.add_argument("--force", action="store_true", help="Re-fetch metadata for already indexed videos")
    p_crawl.add_argument("--skip-tmdb", action="store_true", help="Skip TMDb enrichment pass")

    p_rev = sub.add_parser("revalidate", help="Re-check active video IDs in batches of 50")
    p_rev.add_argument("--all", action="store_true", help="Include previously unavailable uploads")

    p_imdb = sub.add_parser("import-imdb", help="Stream-import official IMDb .tsv.gz datasets")
    p_imdb.add_argument("--basics", default="", help="Local path to title.basics.tsv.gz")
    p_imdb.add_argument("--ratings", default="", help="Local path to title.ratings.tsv.gz")
    p_imdb.add_argument("--principals", default="", help="Local path to title.principals.tsv.gz")
    p_imdb.add_argument("--names", default="", help="Local path to name.basics.tsv.gz")
    p_imdb.add_argument("--skip-principals", action="store_true")

    p_tmdb = sub.add_parser("enrich-tmdb", help="Enrich matched movies via TMDb /find/{imdb_id}")
    p_tmdb.add_argument("--force", action="store_true", help="Re-fetch TMDb metadata for all movies")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-db":
        return cmd_init_db(args)
    if args.command == "seed-demo":
        return cmd_seed_demo(args)
    if args.command == "channel-add":
        return asyncio.run(_add_channel_async(args))
    if args.command == "crawl":
        return asyncio.run(_crawl_async(args))
    if args.command == "revalidate":
        return asyncio.run(_revalidate_async(args))
    if args.command == "import-imdb":
        return cmd_import_imdb(args)
    if args.command == "enrich-tmdb":
        return asyncio.run(_enrich_tmdb_async(args))

    return 1


if __name__ == "__main__":
    sys.exit(main())
