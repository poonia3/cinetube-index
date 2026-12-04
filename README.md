# CineTube Index — Legal Full-Length Movies on YouTube

A local full-stack web application that indexes legally uploaded full-length movies (`>= 45 min`) from verified studio, distributor, and national film-archive YouTube channels, enriches them with official IMDb ratings, lead cast, directors, and optional TMDb posters/synopses, and serves a fast dark-mode searchable catalog.

## Features

- **44 Curated Legal Channels (`data/channels.json`):** Pre-populated with verified studio, distributor, and archive channels across US/UK/CA, India, Europe, and World Cinema (including FilmRise Movies, Popcornflix, Shout! Factory TV, Mosfilm, Korean Classic Film, Korean Film Archive, Star Studios Premiere, Rajshri, Shemaroo, Goldmines, Pen Movies, Movie Central, Moviedome, Cult Cinema Classics, Film&Clips, Netzkino, NFB, and more). Add new channels anytime via CLI or the GUI **Catalog Sync** drawer.
- **Quota-Safe YouTube Data API v3 Pipeline:** Strictly forbids `search.list` (100 units/call) and only uses `channels.list`, `playlists.list`, `playlistItems.list`, and 50-ID batched `videos.list` (`1` unit per call), with automatic `yt-dlp --flat-playlist --dump-json` fallback past YouTube's 20,000-item API cap and live quota metering.
- **Streaming IMDb Enrichment & Public Runtime Verification:** Low-RAM line-by-line streaming importer for official IMDb `.tsv.gz` datasets (`datasets.imdbws.com`), multi-candidate bilingual/clickbait title matching (`rapidfuzz`), and duration verification against public IMDb/TMDb theatrical runtimes.
- **Optional TMDb Integration:** Supports TMDb v4 Bearer Read Access Tokens and v3 API keys for high-res posters, synopses, cast/director credits, and native non-Latin title resolution (degrades gracefully to YouTube thumbnails and descriptions when unset).
- **Fast Searchable Dark-Mode UI:** Instant SQLite FTS5 search across titles, actors, directors, genres, and studio channels; sorting by IMDb rating, votes, release year, runtime, or recently indexed; **Minimum IMDb Votes** filter; **Runtime Verified Only** toggle; **Country Availability** dropdown (`region_allowed`/`region_blocked` + All Regions); movie detail modal with full cast/character names, runtime verification badges, direct YouTube links, and an optional inline player; and a **Catalog Sync** drawer with live logs and per-channel scan coverage.

## Tech Stack

- **Backend & Crawler:** Python 3.11+, FastAPI, SQLite (WAL + FTS5), `httpx`, `rapidfuzz`, `yt-dlp`
- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS v4, `lucide-react`

## Quick Start

### 1. Clone & Configure (Optional API Keys)

```bash
git clone https://github.com/poonia3/cinetube-index.git
cd cinetube-index
cp .env.example .env
```

Edit `.env` to add your free `YOUTUBE_API_KEY` (YouTube Data API v3) and optional `TMDB_READ_ACCESS_TOKEN` / `TMDB_API_KEY`, plus your default `USER_COUNTRY_CODE` (e.g., `US`, `IN`, `GB`, `DE`).

> **No API keys yet?** You can skip editing `.env`—on first run, `./start.sh` automatically seeds 25 realistic sample movies so you can explore the full UI immediately.

### 2. Launch with One Command

```bash
./start.sh
```

`start.sh` automatically bootstraps `.venv` and `frontend/node_modules` on first run, starts the FastAPI backend (`http://127.0.0.1:8000`) and Vite frontend (`http://127.0.0.1:5173`), and opens the GUI in your browser. Pass `./start.sh --no-open` to skip opening a browser tab. Press `Ctrl+C` to stop both servers cleanly.

## Indexing Real Movies

You can trigger channel crawling, batch revalidation, TMDb enrichment, and IMDb ratings import either from the **Catalog Sync** drawer in the top-right corner of the web UI, or via the CLI:

```bash
# 1. Stream-import official IMDb movies & ratings (~750K titles, low RAM)
.venv/bin/python -m backend.cli import-imdb --skip-principals

# 2. Crawl allowlisted channels (quota-safe, never calls search.list)
.venv/bin/python -m backend.cli crawl --max-videos 500

# 3. Crawl a single specific studio channel
.venv/bin/python -m backend.cli crawl --channel "@StarStudiosPremiere" --max-videos 500

# 4. Add a new studio channel by UC ID, @handle, or YouTube URL
.venv/bin/python -m backend.cli channel-add "https://www.youtube.com/@MovieCentral" --region US

# 5. Revalidate active videos in batches of 50 (flags removed/geo-blocked without deleting history)
.venv/bin/python -m backend.cli revalidate

# 6. Enrich posters, synopses, cast & directors via TMDb
.venv/bin/python -m backend.cli enrich-tmdb
```

## Running Tests

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```
