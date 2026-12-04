"""Pydantic v2 request and response schemas for the FastAPI backend."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CastMember(BaseModel):
    name: str
    character: str = ""


class YouTubeUploadOut(BaseModel):
    video_id: str
    imdb_id: str | None = None
    channel_id: str
    channel_name: str
    raw_title: str
    duration_seconds: int
    thumbnail_url: str | None = None
    has_captions: bool
    region_allowed: list[str] | None = None
    region_blocked: list[str] | None = None
    embeddable: bool
    is_available: bool
    match_confidence: float | None = None
    match_status: str = "unmatched"
    available_in_country: bool = True
    region_status: str = "Worldwide"
    official_runtime_minutes: int | None = None
    runtime_diff_pct: float | None = None
    runtime_verified: bool = False
    watch_url: str
    embed_url: str
    indexed_at: str
    last_checked_at: str


class MovieCardOut(BaseModel):
    imdb_id: str
    title: str
    original_title: str | None = None
    year: int | None = None
    runtime_minutes: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int = 0
    genres: list[str] = Field(default_factory=list)
    director: str | None = None
    lead_cast: list[CastMember] = Field(default_factory=list)
    poster_url: str | None = None
    fallback_thumbnail_url: str | None = None
    primary_channel_name: str | None = None
    upload_count: int = 0
    has_captions: bool = False
    has_embeddable: bool = True
    runtime_verified: bool = False
    yt_duration_minutes: int | None = None
    latest_indexed_at: str | None = None


class MovieDetailOut(BaseModel):
    imdb_id: str
    title: str
    original_title: str | None = None
    year: int | None = None
    runtime_minutes: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int = 0
    genres: list[str] = Field(default_factory=list)
    director: str | None = None
    lead_cast: list[CastMember] = Field(default_factory=list)
    synopsis: str | None = None
    poster_url: str | None = None
    fallback_thumbnail_url: str | None = None
    original_language: str | None = None
    tmdb_id: int | None = None
    uploads: list[YouTubeUploadOut] = Field(default_factory=list)


class MoviesPageOut(BaseModel):
    items: list[MovieCardOut]
    total: int
    total_all_votes: int = 0
    page: int
    page_size: int
    total_pages: int


class ChannelOut(BaseModel):
    channel_id: str
    name: str
    handle: str | None = None
    region: str | None = None
    crawl_mode: str = "playlists"
    fallback_to_uploads: bool = True
    playlist_keywords: list[str] = Field(default_factory=list)
    last_crawled_at: str | None = None
    upload_count: int = 0
    yt_video_count: int | None = None
    scanned_video_count: int = 0
    imdb_matched_count: int = 0


class ChannelCreateIn(BaseModel):
    identifier: str = Field(..., min_length=2, description="YouTube channel ID (UC...), @handle, or URL")
    name: str | None = None
    region: str = "US"
    crawl_mode: str = "playlists"
    fallback_to_uploads: bool = True
    playlist_keywords: list[str] = Field(default_factory=list)


class MatchOverrideIn(BaseModel):
    imdb_id: str | None = Field(default=None, description="IMDb ID (tt...) to link, or null to unmatch")


class CountryOption(BaseModel):
    code: str
    label: str


class FiltersOut(BaseModel):
    genres: list[str]
    channels: list[ChannelOut]
    year_min: int | None
    year_max: int | None
    default_country: str
    countries: list[CountryOption]


class CrawlJobTriggerIn(BaseModel):
    channel_id: str | None = None
    max_videos: int | None = Field(default=2500, ge=1, le=20000)
    force_refresh: bool = False


class RevalidateJobTriggerIn(BaseModel):
    include_unavailable: bool = False


class TmdbJobTriggerIn(BaseModel):
    force: bool = False


class JobInfoOut(BaseModel):
    job_id: str
    job_type: str
    status: str
    started_at: str
    finished_at: str | None = None
    quota_spent: int = 0
    summary: str | None = None


class QuotaSummaryOut(BaseModel):
    today_units: int
    total_units: int
    daily_limit: int = 10000


class AdminStatusOut(BaseModel):
    active_job: JobInfoOut | None = None
    recent_jobs: list[JobInfoOut] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    quota: QuotaSummaryOut
