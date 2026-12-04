"""Application configuration loaded from .env and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    youtube_api_key: str = ""
    tmdb_api_key: str = ""
    tmdb_read_access_token: str = ""
    user_country_code: str = "US"
    min_duration_minutes: int = 45
    database_path: Path = PROJECT_ROOT / "data" / "youtube_movies.db"
    channels_json_path: Path = PROJECT_ROOT / "data" / "channels.json"
    imdb_cache_dir: Path = PROJECT_ROOT / "data" / "imdb_cache"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        target_env = env_file or (PROJECT_ROOT / ".env")
        if target_env.exists():
            load_dotenv(target_env, override=False)

        def _resolve_path(var_name: str, default_rel: str) -> Path:
            raw = os.getenv(var_name, default_rel).strip() or default_rel
            p = Path(raw)
            return p if p.is_absolute() else (PROJECT_ROOT / p)

        min_dur_raw = os.getenv("MIN_DURATION_MINUTES", "45").strip()
        try:
            min_dur = max(1, int(min_dur_raw))
        except ValueError:
            min_dur = 45

        country = os.getenv("USER_COUNTRY_CODE", "US").strip().upper() or "US"

        return cls(
            youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
            tmdb_api_key=os.getenv("TMDB_API_KEY", "").strip(),
            tmdb_read_access_token=os.getenv("TMDB_READ_ACCESS_TOKEN", "").strip(),
            user_country_code=country,
            min_duration_minutes=min_dur,
            database_path=_resolve_path("DATABASE_PATH", "data/youtube_movies.db"),
            channels_json_path=_resolve_path("CHANNELS_JSON_PATH", "data/channels.json"),
            imdb_cache_dir=_resolve_path("IMDB_CACHE_DIR", "data/imdb_cache"),
        )


_default_settings: Settings | None = None


def get_settings() -> Settings:
    global _default_settings
    if _default_settings is None:
        _default_settings = Settings.from_env()
    return _default_settings


def set_settings(settings: Settings) -> None:
    """Override module-level settings (useful for isolated tests)."""
    global _default_settings
    _default_settings = settings
