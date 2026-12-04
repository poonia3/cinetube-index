Build a full-stack local web application that indexes legally uploaded full-length movies from verified studio/distributor YouTube channels, enriches them with IMDb ratings, lead cast, and film metadata, and serves a fast, searchable GUI.

Start by creating an implementation plan covering the folder structure, SQLite schema, ingestion pipeline, and frontend views. Wait for my approval before writing code.

## Tech Stack
- **Backend & Crawler:** Python 3.11+, FastAPI, SQLite (with FTS5 full-text search), `rapidfuzz`, `httpx`, `google-api-python-client` (or direct REST calls to YouTube Data API v3), `yt-dlp` (fallback only).
- **Frontend:** React + Vite + Tailwind CSS.
- **Configuration:** `.env` + `.env.example` (`YOUTUBE_API_KEY`, optional `TMDB_API_KEY`, default `USER_COUNTRY_CODE=US`).

## 1. Curated Legal Channel Registry (`data/channels.json`)
- Maintain a seed allowlist of verified official studio/distributor channels that upload full legal movies (include starter entries such as Mosfilm, FilmRise Movies, Popcornflix, Shout! Factory TV, Rajshri, Shemaroo Movies, Goldmines, Korean Classic Film, DEFA Filmwelt, and Maverick Movies, with placeholder/verified channel IDs and playlist keyword hints).
- Support adding new channels via CLI and via a settings drawer in the GUI.

## 2. Quota-Safe YouTube Ingestion Pipeline
- **Strict constraint:** NEVER use the YouTube `search.list` endpoint (it burns quota fast).
- For each allowlisted channel:
  1. Call `playlists.list` (`1` unit) and auto-select playlists matching movie keywords (`full movie`, `complete film`, `feature`, `watch free`, or localized equivalents). Also support an optional per-channel flag to fall back to the channel's uploads playlist (`UC...` -> `UU...`).
  2. Paginate video IDs with `playlistItems.list` (`1` unit per 50 items), respecting the 20,000-item cap. Include an optional `yt-dlp --flat-playlist --dump-json` fallback for channels exceeding the API cap.
  3. Batch-fetch video metadata with `videos.list` (`part=snippet,contentDetails,status`, 50 IDs per request = `1` unit).
- Filter out videos shorter than 45 minutes (configurable).
- Parse and store `contentDetails.duration`, `contentDetails.regionRestriction` (`allowed` and `blocked` ISO-2 country lists), `contentDetails.caption`, `status.privacyStatus`, and `status.embeddable`.
- Build a revalidation command (`python -m backend.cli revalidate`) that re-checks active video IDs in batches of 50 to flag private, deleted, or newly geo-blocked uploads without deleting historical records.

## 3. Metadata Enrichment (IMDb Ratings, Lead Cast & Details)
- **Primary source (free, zero rate limits):** Build an importer for official IMDb non-commercial datasets (`https://datasets.imdbws.com/`):
  - `title.basics.tsv.gz` (canonical title, original title, year, runtime, genres; filter strictly to `titleType == 'movie'`).
  - `title.ratings.tsv.gz` (`averageRating`, `numVotes`).
  - `title.principals.tsv.gz` + `name.basics.tsv.gz` (top 5 billed `actor`/`actress` entries for **lead cast** with character names, plus `director`).
  - **Memory constraint:** Stream-decompress the `.tsv.gz` files line-by-line into SQLite. Only import principals and names linked to movies (or lazily resolve principals for matched IMDb IDs) so RAM usage stays low.
- **Title & Runtime Matching:**
  - Normalize noisy YouTube titles (strip pipes, brackets, `[4K]`, `(Full Movie)`, `Official`, language/dub tags, and extract 4-digit release years).
  - Fuzzy-match against local IMDb titles using `rapidfuzz`, scoring year alignment and validating that YouTube duration falls within ±10% of IMDb `runtimeMinutes`. Store match confidence and allow manual override/unmatching in the DB.
- **Optional TMDB Enrichment:** If `TMDB_API_KEY` is provided in `.env`, query TMDB by `imdb_id` (`/find/{imdb_id}?external_source=imdb_id`) to cache high-res poster URLs, full plot synopses, and original language. If no TMDB key is set, degrade gracefully using YouTube thumbnails and video descriptions.

## 4. Database Schema (SQLite)
Separate canonical movies from YouTube uploads (one-to-many, since one movie can have multiple regional uploads, restorations, or dubs):
- `channels`: `channel_id`, `name`, `region`, `crawl_mode`, `last_crawled_at`
- `movies`: `imdb_id` (PK), `title`, `original_title`, `year`, `runtime_minutes`, `imdb_rating`, `imdb_votes`, `genres` (JSON), `director`, `lead_cast` (JSON list of `{name, character}`), `synopsis`, `poster_url`, `tmdb_id`
- `youtube_uploads`: `video_id` (PK), `imdb_id` (FK nullable), `channel_id` (FK), `raw_title`, `duration_seconds`, `thumbnail_url`, `has_captions`, `region_allowed` (JSON), `region_blocked` (JSON), `embeddable`, `is_available`, `match_confidence`, `last_checked_at`
- `movies_fts`: SQLite FTS5 virtual table indexing movie title, original title, lead cast names, director, genres, and studio channel name.

## 5. Searchable Web GUI
Design a clean, dark-mode streaming-catalog UI:
- **Search bar:** Instant debounced search across movie title, lead cast, director, and studio channel.
- **Sorting:** IMDb rating (high to low / low to high), IMDb vote count, release year, runtime, recently indexed. Include a **"Minimum IMDb Votes"** filter (default e.g. 500 or toggleable to 0) so obscure 5-vote 9.8/10 films don't bury classics when sorting by rating.
- **Filters:** Genre (multi-select), year/decade range, minimum IMDb rating slider, studio channel, captions/subtitles available, and **Country Availability** dropdown (filters uploads using `region_allowed`/`region_blocked` for the selected ISO country code, plus an "All Regions" option).
- **Movie Grid Cards:** Poster (or YouTube thumbnail fallback), IMDb rating badge (`★ 8.2`), vote count, year, runtime, top 2–3 lead cast names, and studio badge.
- **Movie Detail Modal:** Full poster, IMDb rating & votes, director, **full lead cast list with character names**, genres, synopsis, list of all available legal YouTube uploads (showing channel, duration, captions, region status), direct "Watch on YouTube" link, and an inline embedded YouTube player toggle (when `embeddable` is true).
- **Catalog Sync / Admin Drawer:** Add a studio channel ID/URL, trigger a background crawl or revalidation job with live status logs, and show estimated YouTube API quota units spent.

## 6. Seed Mode & Verification (Definition of Done)
- Include a `python -m backend.cli seed-demo` command that populates 25 realistic sample movies (with IMDb ratings, lead cast, directors, and region restrictions) so the UI can be launched and tested immediately without API keys.
- Write `pytest` unit tests covering:
  1. YouTube title normalization and year extraction.
  2. Runtime ±10% matching filter.
  3. Region restriction availability logic (`allowed` whitelist vs `blocked` blacklist vs unrestricted).
  4. FastAPI search, IMDb rating sorting, and minimum-votes filtering.
- Run `pytest` and ensure all tests pass.
- Start the backend and frontend dev servers with demo data seeded, open the app in the browser, and verify: searching by an actor's name returns the right movie, sorting by IMDb rating reorders cards accurately, country filtering works, and opening a movie modal displays lead cast, director, synopsis, and YouTube watch link with zero console errors.
