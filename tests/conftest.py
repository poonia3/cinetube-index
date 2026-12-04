"""Shared pytest fixtures providing isolated SQLite databases and FastAPI TestClient."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from backend.config import PROJECT_ROOT, Settings, set_settings
from backend.db import get_connection
from backend.main import app
from backend.services.seed_demo import seed_demo_data


@pytest.fixture()
def seeded_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test_movies.db"
    channels_path = tmp_path / "channels.json"
    channels_path.write_text(
        (PROJECT_ROOT / "data" / "channels.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    settings = Settings(
        youtube_api_key="",
        tmdb_api_key="",
        tmdb_read_access_token="",
        user_country_code="US",
        min_duration_minutes=45,
        database_path=db_path,
        channels_json_path=channels_path,
        imdb_cache_dir=tmp_path / "imdb_cache",
    )
    set_settings(settings)
    conn = get_connection(db_path)
    try:
        seed_demo_data(conn, channels_path)
    finally:
        conn.close()
    return settings


@pytest.fixture()
def api_client(seeded_settings: Settings) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client
