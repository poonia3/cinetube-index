export interface CastMember {
  name: string
  character: string
}

export interface YouTubeUpload {
  video_id: string
  imdb_id: string | null
  channel_id: string
  channel_name: string
  raw_title: string
  duration_seconds: number
  thumbnail_url: string | null
  has_captions: boolean
  region_allowed: string[] | null
  region_blocked: string[] | null
  embeddable: boolean
  is_available: boolean
  match_confidence: number | null
  match_status: string
  available_in_country: boolean
  region_status: string
  official_runtime_minutes: number | null
  runtime_diff_pct: number | null
  runtime_verified: boolean
  watch_url: string
  embed_url: string
  indexed_at: string
  last_checked_at: string
}

export interface MovieCardData {
  imdb_id: string
  title: string
  original_title: string | null
  year: number | null
  runtime_minutes: number | null
  imdb_rating: number | null
  imdb_votes: number
  genres: string[]
  director: string | null
  lead_cast: CastMember[]
  poster_url: string | null
  fallback_thumbnail_url: string | null
  primary_channel_name: string | null
  upload_count: number
  has_captions: boolean
  has_embeddable: boolean
  runtime_verified: boolean
  yt_duration_minutes: number | null
  latest_indexed_at: string | null
}

export interface MovieDetailData {
  imdb_id: string
  title: string
  original_title: string | null
  year: number | null
  runtime_minutes: number | null
  imdb_rating: number | null
  imdb_votes: number
  genres: string[]
  director: string | null
  lead_cast: CastMember[]
  synopsis: string | null
  poster_url: string | null
  fallback_thumbnail_url: string | null
  original_language: string | null
  tmdb_id: number | null
  uploads: YouTubeUpload[]
}

export interface MoviesPage {
  items: MovieCardData[]
  total: number
  total_all_votes: number
  page: number
  page_size: number
  total_pages: number
}

export interface ChannelItem {
  channel_id: string
  name: string
  handle: string | null
  region: string | null
  crawl_mode: string
  fallback_to_uploads: boolean
  playlist_keywords: string[]
  last_crawled_at: string | null
  upload_count: number
  yt_video_count: number | null
  scanned_video_count: number
  imdb_matched_count: number
}

export interface CountryOption {
  code: string
  label: string
}

export interface FiltersMetadata {
  genres: string[]
  channels: ChannelItem[]
  year_min: number | null
  year_max: number | null
  default_country: string
  countries: CountryOption[]
}

export interface JobInfo {
  job_id: string
  job_type: string
  status: string
  started_at: string
  finished_at: string | null
  quota_spent: number
  summary: string | null
}

export interface QuotaSummary {
  today_units: number
  total_units: number
  daily_limit: number
}

export interface AdminStatus {
  active_job: JobInfo | null
  recent_jobs: JobInfo[]
  logs: string[]
  quota: QuotaSummary
}

export interface MovieQueryParams {
  q?: string
  sort?: string
  min_votes?: number
  min_rating?: number
  genres?: string[]
  year_min?: number | null
  year_max?: number | null
  channel_id?: string
  captions_only?: boolean
  runtime_verified_only?: boolean
  country?: string
  page?: number
  page_size?: number
}

async function handleJson<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`
    try {
      const data = await resp.json()
      if (data && typeof data.detail === 'string') {
        message = data.detail
      }
    } catch {
      // ignore json parse errors on error responses
    }
    throw new Error(message)
  }
  return resp.json() as Promise<T>
}

export async function fetchFilters(): Promise<FiltersMetadata> {
  const resp = await fetch('/api/filters')
  return handleJson<FiltersMetadata>(resp)
}

export async function fetchMovies(params: MovieQueryParams): Promise<MoviesPage> {
  const search = new URLSearchParams()
  if (params.q && params.q.trim()) search.set('q', params.q.trim())
  if (params.sort) search.set('sort', params.sort)
  if (params.min_votes !== undefined) search.set('min_votes', String(params.min_votes))
  if (params.min_rating !== undefined && params.min_rating > 0) {
    search.set('min_rating', String(params.min_rating))
  }
  if (params.genres && params.genres.length > 0) {
    for (const g of params.genres) {
      search.append('genres', g)
    }
  }
  if (params.year_min != null) search.set('year_min', String(params.year_min))
  if (params.year_max != null) search.set('year_max', String(params.year_max))
  if (params.channel_id) search.set('channel_id', params.channel_id)
  if (params.captions_only) search.set('captions_only', 'true')
  if (params.runtime_verified_only) search.set('runtime_verified_only', 'true')
  if (params.country) search.set('country', params.country)
  if (params.page) search.set('page', String(params.page))
  if (params.page_size) search.set('page_size', String(params.page_size))

  const resp = await fetch(`/api/movies?${search.toString()}`)
  return handleJson<MoviesPage>(resp)
}

export async function fetchMovieDetail(imdbId: string, country: string): Promise<MovieDetailData> {
  const search = new URLSearchParams()
  if (country) search.set('country', country)
  const resp = await fetch(`/api/movies/${encodeURIComponent(imdbId)}?${search.toString()}`)
  return handleJson<MovieDetailData>(resp)
}

export async function fetchChannels(): Promise<ChannelItem[]> {
  const resp = await fetch('/api/channels')
  return handleJson<ChannelItem[]>(resp)
}

export async function addChannel(payload: {
  identifier: string
  name?: string
  region: string
  crawl_mode: string
  fallback_to_uploads: boolean
  playlist_keywords: string[]
}): Promise<ChannelItem> {
  const resp = await fetch('/api/channels', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handleJson<ChannelItem>(resp)
}

export async function fetchAdminStatus(): Promise<AdminStatus> {
  const resp = await fetch('/api/admin/status')
  return handleJson<AdminStatus>(resp)
}

export async function triggerCrawlJob(payload: {
  channel_id?: string | null
  max_videos?: number | null
  force_refresh?: boolean
}): Promise<JobInfo> {
  const resp = await fetch('/api/admin/jobs/crawl', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return handleJson<JobInfo>(resp)
}

export async function triggerRevalidateJob(includeUnavailable = false): Promise<JobInfo> {
  const resp = await fetch('/api/admin/jobs/revalidate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ include_unavailable: includeUnavailable }),
  })
  return handleJson<JobInfo>(resp)
}

export async function triggerTmdbJob(force = false): Promise<JobInfo> {
  const resp = await fetch('/api/admin/jobs/enrich-tmdb', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ force }),
  })
  return handleJson<JobInfo>(resp)
}

export async function triggerImdbImportJob(): Promise<JobInfo> {
  const resp = await fetch('/api/admin/jobs/import-imdb', {
    method: 'POST',
  })
  return handleJson<JobInfo>(resp)
}

export function formatVotes(votes: number): string {
  if (votes >= 1_000_000) return `${(votes / 1_000_000).toFixed(1)}M`
  if (votes >= 1_000) return `${(votes / 1_000).toFixed(votes >= 10_000 ? 0 : 1)}K`
  return String(votes)
}

export function formatRuntime(minutes: number | null): string {
  if (!minutes || minutes <= 0) return '—'
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

export function formatDurationSeconds(seconds: number): string {
  const mins = Math.round(seconds / 60)
  return formatRuntime(mins)
}
