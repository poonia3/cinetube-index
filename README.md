# CineTube Index — Legal Full-Length Movies on YouTube

A local cross-platform (Linux, macOS, Windows) full-stack web application that indexes legally uploaded full-length movies (`>= 45 min`) from verified studio, distributor, and national film-archive YouTube channels, enriches them with official IMDb ratings, lead cast, directors, and optional TMDb posters/synopses, and serves a fast dark-mode searchable catalog.

## Features

- **44 Curated Legal Channels (`data/channels.json`):** Pre-populated with verified studio, distributor, and archive channels across US/UK/CA, India, Europe, and World Cinema (including FilmRise Movies, Popcornflix, Shout! Factory TV, Mosfilm, Korean Classic Film, Korean Film Archive, Star Studios Premiere, Rajshri, Shemaroo, Goldmines, Pen Movies, Movie Central, Moviedome, Cult Cinema Classics, Film&Clips, Netzkino, NFB, and more). Add new channels anytime via CLI or the GUI **Catalog Sync** drawer.
- **Quota-Safe YouTube Data API v3 Pipeline:** Strictly forbids `search.list` (100 units/call) and only uses `channels.list`, `playlists.list`, `playlistItems.list`, and 50-ID batched `videos.list` (`1` unit per call), with automatic `yt-dlp --flat-playlist --dump-json` fallback past YouTube's 20,000-item API cap and live quota metering.
- **Streaming IMDb Enrichment & Public Runtime Verification:** Low-RAM line-by-line streaming importer for official IMDb `.tsv.gz` datasets (`datasets.imdbws.com`), multi-candidate bilingual/clickbait title matching (`rapidfuzz`), and duration verification against public IMDb/TMDb theatrical runtimes.
- **Optional TMDb Integration:** Supports TMDb v4 Bearer Read Access Tokens and v3 API keys for high-res posters, synopses, cast/director credits, and native non-Latin title resolution (degrades gracefully to YouTube thumbnails and descriptions when unset).
- **Fast Searchable Dark-Mode UI:** Instant SQLite FTS5 search across titles, actors, directors, genres, and studio channels; sorting by IMDb rating, votes, release year, runtime, or recently indexed; **Minimum IMDb Votes** filter; **Runtime Verified Only** toggle; **Country Availability** dropdown (`region_allowed`/`region_blocked` + All Regions); movie detail modal with full cast/character names, runtime verification badges, direct YouTube links, and an optional inline player; and a **Catalog Sync** drawer with live logs and per-channel scan coverage.

## Tech Stack

- **Backend & Crawler:** Python 3.11+, FastAPI, SQLite (WAL + FTS5), `httpx`, `rapidfuzz`, `yt-dlp`
- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS v4, `lucide-react`

---

## Quick Start

### Prerequisites
- **Python 3.11+** (on Windows, check **"Add python.exe to PATH"** during installation from [python.org](https://www.python.org/downloads/)).
- **Node.js 20+ LTS** (optional—both `start.sh` and `start.bat` will automatically install Node.js locally inside `.venv` via `nodeenv` if it is not already on your `PATH`).

### Option A: Linux / macOS

```bash
git clone https://github.com/poonia3/cinetube-index.git
cd cinetube-index
cp .env.example .env    # optional: add YOUTUBE_API_KEY & TMDB_READ_ACCESS_TOKEN
./start.sh
```

`./start.sh` automatically bootstraps `.venv` and `frontend/node_modules` on first run, seeds 25 sample movies if no database exists yet, starts the backend (`http://127.0.0.1:8000`) and frontend (`http://127.0.0.1:5173`), and opens your browser. Pass `./start.sh --no-open` to skip opening a browser tab, and press `Ctrl+C` to stop both servers cleanly.

### Option B: Windows (Command Prompt / PowerShell)

```bat
git clone https://github.com/poonia3/cinetube-index.git
cd cinetube-index
copy .env.example .env
start.bat
```

Or double-click **`start.bat`** in File Explorer after cloning. On first run it creates `.venv`, installs Python & frontend packages, seeds 25 demo movies if `data\youtube_movies.db` does not exist yet, launches both server windows (`:8000` and `:5173`), and opens **`http://127.0.0.1:5173`** in your default browser. Pass `start.bat --no-open` to skip opening a browser tab.

> **Windows Manual Launch (PowerShell, 2 terminals):**
> ```powershell
> # Terminal 1 (Backend)
> .\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000
>
> # Terminal 2 (Frontend)
> cd frontend
> npm run dev
> ```
>
> **No API keys yet?** Skip editing `.env`—both `start.sh` and `start.bat` automatically run `seed-demo` on first launch so you can browse and test the full GUI immediately.

---

## Configuring `.env`

Edit `.env` to enable live YouTube crawling and TMDb enrichment:

```ini
YOUTUBE_API_KEY=your_youtube_data_api_v3_key_here
TMDB_API_KEY=your_tmdb_v3_api_key_here
TMDB_READ_ACCESS_TOKEN=your_tmdb_v4_bearer_token_here
USER_COUNTRY_CODE=US
MIN_DURATION_MINUTES=45
```

---

## Indexing Real Movies

You can run channel crawling, batch revalidation, TMDb enrichment, and IMDb ratings import directly from the **Catalog Sync** drawer (top-right corner of the GUI), or via the CLI:

### Linux / macOS
```bash
# 1. Stream-import official IMDb movies & ratings (~750K titles, low RAM)
.venv/bin/python -m backend.cli import-imdb --skip-principals

# 2. Crawl allowlisted channels (quota-safe, never calls search.list)
.venv/bin/python -m backend.cli crawl --max-videos 500

# 3. Crawl a single studio channel
.venv/bin/python -m backend.cli crawl --channel "@StarStudiosPremiere" --max-videos 500

# 4. Add a new studio channel by UC ID, @handle, or YouTube URL
.venv/bin/python -m backend.cli channel-add "https://www.youtube.com/@MovieCentral" --region US

# 5. Revalidate active videos in batches of 50 (flags removed/geo-blocked without deleting history)
.venv/bin/python -m backend.cli revalidate

# 6. Enrich posters, synopses, cast & directors via TMDb
.venv/bin/python -m backend.cli enrich-tmdb
```

### Windows (PowerShell / CMD)
```powershell
.\.venv\Scripts\python.exe -m backend.cli import-imdb --skip-principals
.\.venv\Scripts\python.exe -m backend.cli crawl --max-videos 500
.\.venv\Scripts\python.exe -m backend.cli crawl --channel "@StarStudiosPremiere" --max-videos 500
.\.venv\Scripts\python.exe -m backend.cli channel-add "https://www.youtube.com/@MovieCentral" --region US
.\.venv\Scripts\python.exe -m backend.cli revalidate
.\.venv\Scripts\python.exe -m backend.cli enrich-tmdb
```

---

## Running Tests

**Linux / macOS:**
```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```

**Windows (PowerShell / CMD):**
```powershell
.\.venv\Scripts\pip.exe install -e ".[dev]"
.\.venv\Scripts\pytest.exe -v
```
