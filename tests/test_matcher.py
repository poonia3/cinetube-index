"""Unit tests for runtime ±10% filter, rapidfuzz IMDb matching, quota guardrails, and streaming IMDb TSV import."""

from __future__ import annotations

import asyncio
import gzip
from pathlib import Path

import pytest

from backend.db import get_connection, init_db
from backend.services.crawler import _select_movie_playlists, is_probable_non_movie_title
from backend.services.imdb_importer import (
    import_imdb_basics_and_ratings,
    resolve_principals_for_matched_movies,
)
from backend.services.matcher import (
    IMDbCandidate,
    auto_match_uploads,
    compute_runtime_verification,
    extract_title_candidates,
    is_runtime_within_tolerance,
    match_upload_against_candidates,
    promote_unmatched_uploads,
)
from backend.services.youtube_client import YouTubeClient, parse_iso8601_duration


def test_runtime_tolerance_boundaries() -> None:
    # IMDb runtime = 100 minutes (6000 seconds); ±10% window is [5400, 6600]
    assert is_runtime_within_tolerance(6000, 100) is True
    assert is_runtime_within_tolerance(5400, 100) is True  # exact -10%
    assert is_runtime_within_tolerance(6600, 100) is True  # exact +10%
    assert is_runtime_within_tolerance(5399, 100) is False  # -10.02%
    assert is_runtime_within_tolerance(6601, 100) is False  # +10.02%
    assert is_runtime_within_tolerance(4800, 100) is False  # -20%
    assert is_runtime_within_tolerance(7200, 100) is False  # +20%
    assert is_runtime_within_tolerance(6000, None) is False
    assert is_runtime_within_tolerance(0, 100) is False


def test_fuzzy_matcher_respects_runtime_and_year() -> None:
    candidates = [
        IMDbCandidate(
            imdb_id="tt0079944",
            title="Stalker",
            original_title="Сталкер",
            year=1979,
            runtime_minutes=162,
            genres=["Drama", "Sci-Fi"],
            imdb_rating=8.1,
            imdb_votes=152000,
        ),
        IMDbCandidate(
            imdb_id="tt9999999",
            title="Stalker",
            original_title="Stalker",
            year=2020,
            runtime_minutes=85,
            genres=["Thriller"],
            imdb_rating=5.1,
            imdb_votes=400,
        ),
    ]

    # 162 min = 9720s -> matches 1979 Stalker
    res = match_upload_against_candidates("Stalker", 1979, 9732, candidates)
    assert res is not None
    assert res.candidate.imdb_id == "tt0079944"
    assert res.confidence >= 95.0

    # A 60-minute clip (3600s) fails the ±10% runtime check for both candidates
    too_short = match_upload_against_candidates("Stalker", 1979, 3600, candidates)
    assert too_short is None


def test_matcher_supports_original_title() -> None:
    candidates = [
        IMDbCandidate(
            imdb_id="tt0091251",
            title="Come and See",
            original_title="Idi i smotri",
            year=1985,
            runtime_minutes=142,
            genres=["Drama", "War"],
            imdb_rating=8.4,
            imdb_votes=108000,
        )
    ]
    res = match_upload_against_candidates("Idi i smotri", 1985, 8520, candidates)
    assert res is not None
    assert res.candidate.imdb_id == "tt0091251"


def test_youtube_client_forbids_search_endpoint() -> None:
    async def _call_forbidden() -> None:
        async with YouTubeClient("dummy_key") as yt:
            await yt._get("search", {"part": "snippet", "q": "full movie"})

    with pytest.raises(RuntimeError, match="search.list is strictly prohibited"):
        asyncio.run(_call_forbidden())


def test_iso8601_duration_parsing() -> None:
    assert parse_iso8601_duration("PT1H42M15S") == 6135
    assert parse_iso8601_duration("PT95M") == 5700
    assert parse_iso8601_duration("PT2H") == 7200
    assert parse_iso8601_duration("P0D") == 0
    assert parse_iso8601_duration("") == 0


def test_streaming_imdb_importer_and_lazy_principals(tmp_path: Path) -> None:
    basics = tmp_path / "title.basics.tsv.gz"
    ratings = tmp_path / "title.ratings.tsv.gz"
    principals = tmp_path / "title.principals.tsv.gz"
    names = tmp_path / "name.basics.tsv.gz"

    with gzip.open(basics, "wt", encoding="utf-8") as fh:
        fh.write("tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres\n")
        # Include an unescaped quote in title and a non-movie tvEpisode row that must be filtered out
        fh.write('tt0079944\tmovie\tStalker\t"Stalker"\t0\t1979\t\\N\t162\tDrama,Sci-Fi\n')
        fh.write("tt0000002\ttvEpisode\tIgnored Episode\tIgnored Episode\t0\t1999\t\\N\t45\tDrama\n")

    with gzip.open(ratings, "wt", encoding="utf-8") as fh:
        fh.write("tconst\taverageRating\tnumVotes\n")
        fh.write("tt0079944\t8.1\t152400\n")

    with gzip.open(principals, "wt", encoding="utf-8") as fh:
        fh.write("tconst\tordering\tnconst\tcategory\tjob\tcharacters\n")
        fh.write('tt0079944\t1\tnm0443373\tactor\t\\N\t["Stalker"]\n')
        fh.write('tt0079944\t2\tnm0813490\tactor\t\\N\t["Writer"]\n')
        fh.write("tt0079944\t5\tnm0001789\tdirector\t\\N\t\\N\n")
        fh.write('tt9999998\t1\tnm9999999\tactor\t\\N\t["Unmatched"]\n')

    with gzip.open(names, "wt", encoding="utf-8") as fh:
        fh.write("nconst\tprimaryName\tbirthYear\tdeathYear\tprimaryProfession\tknownForTitles\n")
        fh.write("nm0443373\tAleksandr Kaydanovskiy\t1946\t1995\tactor\ttt0079944\n")
        fh.write("nm0813490\tAnatoliy Solonitsyn\t1934\t1982\tactor\ttt0079944\n")
        fh.write("nm0001789\tAndrei Tarkovsky\t1932\t1986\tdirector\ttt0079944\n")

    conn = get_connection(tmp_path / "imdb_test.db")
    try:
        init_db(conn)
        stats = import_imdb_basics_and_ratings(conn, basics, ratings)
        assert stats["movies_imported"] == 1
        ref = conn.execute("SELECT * FROM imdb_reference WHERE imdb_id = 'tt0079944'").fetchone()
        assert ref is not None
        assert ref["imdb_rating"] == 8.1
        assert ref["imdb_votes"] == 152400
        assert conn.execute("SELECT COUNT(*) FROM imdb_reference").fetchone()[0] == 1

        # Seed matched movie row and lazily resolve principals + names
        conn.execute(
            "INSERT INTO movies (imdb_id, title, year, runtime_minutes) VALUES ('tt0079944', 'Stalker', 1979, 162)"
        )
        conn.commit()
        updated = resolve_principals_for_matched_movies(conn, principals, names)
        assert updated == 1
        movie = conn.execute("SELECT director, lead_cast FROM movies WHERE imdb_id = 'tt0079944'").fetchone()
        assert movie["director"] == "Andrei Tarkovsky"
        assert "Aleksandr Kaydanovskiy" in movie["lead_cast"]
        assert "Stalker" in movie["lead_cast"]
    finally:
        conn.close()


def test_select_movie_playlists_matches_localized_and_skips_tiny() -> None:
    playlists = [
        {"playlist_id": "PL1", "title": "Bhaag Milkha Bhaag | Full Hindi Movie", "description": "", "item_count": 1},
        {"playlist_id": "PL2", "title": "Full Hindi Movies Collection", "description": "", "item_count": 40},
        {"playlist_id": "PL3", "title": "Trailers & Promos", "description": "", "item_count": 20},
    ]
    all_matched = _select_movie_playlists(playlists, [], ignore_tiny=False)
    assert [p["playlist_id"] for p in all_matched] == ["PL1", "PL2"]

    multi_only = _select_movie_playlists(playlists, [], ignore_tiny=True)
    assert [p["playlist_id"] for p in multi_only] == ["PL2"]


def test_promote_unmatched_and_upgrade_to_imdb(tmp_path: Path) -> None:
    conn = get_connection(tmp_path / "fallback_test.db")
    try:
        init_db(conn)
        conn.execute(
            "INSERT INTO channels (channel_id, name, region) VALUES ('UCtest12345678', 'Test Studio', 'IN')"
        )
        conn.execute(
            """
            INSERT INTO youtube_uploads (
                video_id, channel_id, raw_title, cleaned_title, extracted_year,
                description, duration_seconds, thumbnail_url, is_available,
                match_status, indexed_at, last_checked_at
            ) VALUES (
                'vid_force_1', 'UCtest12345678',
                'Force Full Movie | John Abraham', 'Force', NULL,
                'Action movie', 7920, 'https://i.ytimg.com/vi/vid_force_1/hqdefault.jpg',
                1, 'unmatched', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
            )
            """
        )
        conn.commit()

        # Before IMDb import, promote_unmatched_uploads makes it visible as yt:vid_force_1
        assert promote_unmatched_uploads(conn) == 1
        row = conn.execute("SELECT imdb_id, match_status FROM youtube_uploads WHERE video_id = 'vid_force_1'").fetchone()
        assert row["imdb_id"] == "yt:vid_force_1"
        assert row["match_status"] == "fallback"

        # Once imdb_reference has Force (2011, 137m), auto_match_uploads upgrades it & cleans up yt:vid_force_1
        conn.execute(
            """
            INSERT INTO imdb_reference (
                imdb_id, title, original_title, norm_title, year, runtime_minutes, genres, imdb_rating, imdb_votes
            ) VALUES ('tt1992138', 'Force', 'Force', 'force', 2011, 137, '["Action"]', 6.4, 14500)
            """
        )
        conn.execute("INSERT INTO imdb_reference_fts (imdb_id, title, original_title) VALUES ('tt1992138', 'Force', 'Force')")
        conn.commit()

        stats = auto_match_uploads(conn)
        assert stats["matched"] == 1
        upgraded = conn.execute("SELECT imdb_id, match_status FROM youtube_uploads WHERE video_id = 'vid_force_1'").fetchone()
        assert upgraded["imdb_id"] == "tt1992138"
        assert upgraded["match_status"] == "auto"
        assert conn.execute("SELECT 1 FROM movies WHERE imdb_id = 'yt:vid_force_1'").fetchone() is None
    finally:
        conn.close()


def test_extract_title_candidates_bilingual_and_clickbait() -> None:
    cands_kr, year_kr = extract_title_candidates("만다라(1981) / Mandara (Mandala)")
    assert year_kr == 1981
    assert "Mandara" in cands_kr
    assert "Mandala" in cands_kr

    cands_hi, _ = extract_title_candidates(
        "कॉलेज से करियर तक का सफर! 🎓✨ | Wake Up Sid | Ranbir Kapoor | Konkona Sen Sharma"
    )
    assert "Wake Up Sid" in cands_hi

    cands_dub, _ = extract_title_candidates(
        "Raj Mahal 4 (HD) (Yaamirukka Bayamey) - South Superhit Horror Comedy Movie"
    )
    assert "Yaamirukka Bayamey" in cands_dub

    cands_dash, _ = extract_title_candidates(
        "SHOCKING Truth About The Mumbai Bomb Blasts - BLACK FRIDAY (Full Movie 4K)"
    )
    assert "BLACK FRIDAY" in cands_dash

    # Generic words like "Picture" or bare years must never leak as secondary candidates
    cands_pic, _ = extract_title_candidates(
        "आवारा पागल दीवाना | अक्षय, सुनील, परेश,जॉनी की ठहाकेदार कॉमेडी फिल्म | Best Comedy Picture - HD"
    )
    assert all(c.lower() != "picture" for c in cands_pic)
    assert "आवारा पागल दीवाना" in cands_pic

    cands_raghu, _ = extract_title_candidates(
        "RAGHUVEER Full Movie - Suneil Shetty, Shilpa Shirodkar | Best Action Picture"
    )
    assert cands_raghu[0] == "RAGHUVEER"
    assert all(c.lower() != "picture" for c in cands_raghu)


def test_non_movie_title_filter_and_runtime_verification() -> None:
    assert is_probable_non_movie_title("90s Evergreen Hit Songs Audio Jukebox | 2 Hours Non Stop") is True
    assert is_probable_non_movie_title("Best Comedy Scenes Compilation | Johnny Lever") is True
    assert is_probable_non_movie_title("CID Season 1 Episode 42 Full Episode") is True
    assert is_probable_non_movie_title("Drishyam Full Hindi Movie | Ajay Devgn") is False

    diff, verified = compute_runtime_verification(9360, 163, "tt4430212")  # 156m vs 163m (-4.3%)
    assert verified is True
    assert diff is not None and abs(diff) < 5.0

    diff_split, verified_split = compute_runtime_verification(9660, 321, "tt1954470")  # 161m vs 321m (-49.8%)
    assert verified_split is False
    assert diff_split is not None and diff_split < -40.0


def test_multi_candidate_secondary_and_two_part_split_matching(tmp_path: Path) -> None:
    conn = get_connection(tmp_path / "multi_cand_test.db")
    try:
        init_db(conn)
        conn.execute("INSERT INTO channels (channel_id, name, region) VALUES ('UCstar12345678', 'Star Studios', 'IN')")
        # Seed IMDb references: Wake Up Sid (138m) and Gangs of Wasseypur (321m combined)
        conn.executemany(
            """
            INSERT INTO imdb_reference (
                imdb_id, title, original_title, norm_title, year, runtime_minutes, genres, imdb_rating, imdb_votes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("tt1324059", "Wake Up Sid", "Wake Up Sid", "wake up sid", 2009, 138, '["Drama"]', 7.6, 39000),
                ("tt1954470", "Gangs of Wasseypur", "Gangs of Wasseypur", "gangs of wasseypur", 2012, 321, '["Crime"]', 8.2, 105000),
            ],
        )
        conn.executemany(
            "INSERT INTO imdb_reference_fts (imdb_id, title, original_title) VALUES (?, ?, ?)",
            [
                ("tt1324059", "Wake Up Sid", "Wake Up Sid"),
                ("tt1954470", "Gangs of Wasseypur", "Gangs of Wasseypur"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO youtube_uploads (
                video_id, channel_id, raw_title, cleaned_title, extracted_year,
                description, duration_seconds, is_available, match_status, indexed_at, last_checked_at
            ) VALUES (?, 'UCstar12345678', ?, '', NULL, '', ?, 1, 'unmatched', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            [
                ("vid_wus", "कॉलेज से करियर तक का सफर! 🎓✨ | Wake Up Sid | Ranbir Kapoor", 7920),  # 132m vs 138m
                ("vid_gow", "Gangs of Wasseypur (2012) Full Hindi Movie | Manoj Bajpayee", 9667),  # 161m vs 321m
            ],
        )
        conn.commit()

        stats = auto_match_uploads(conn)
        assert stats["matched"] == 2
        m_wus = conn.execute("SELECT imdb_id FROM youtube_uploads WHERE video_id = 'vid_wus'").fetchone()["imdb_id"]
        m_gow = conn.execute("SELECT imdb_id FROM youtube_uploads WHERE video_id = 'vid_gow'").fetchone()["imdb_id"]
        assert m_wus == "tt1324059"
        assert m_gow == "tt1954470"
    finally:
        conn.close()

