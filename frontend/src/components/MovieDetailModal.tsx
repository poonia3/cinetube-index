import { useEffect, useState } from 'react'
import {
  X,
  Star,
  Clock,
  Calendar,
  ExternalLink,
  Play,
  Square,
  Subtitles,
  Globe2,
  Film,
  User,
  Users,
  CheckCircle2,
  AlertTriangle,
  BadgeCheck,
} from 'lucide-react'
import {
  fetchMovieDetail,
  formatDurationSeconds,
  formatRuntime,
  formatVotes,
  type MovieDetailData,
} from '../api/client'

interface MovieDetailModalProps {
  imdbId: string | null
  country: string
  onClose: () => void
}

export function MovieDetailModal({ imdbId, country, onClose }: MovieDetailModalProps) {
  const [detail, setDetail] = useState<MovieDetailData | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeEmbedVideoId, setActiveEmbedVideoId] = useState<string | null>(null)
  const [posterFailed, setPosterFailed] = useState(false)

  useEffect(() => {
    if (!imdbId) {
      setDetail(null)
      setActiveEmbedVideoId(null)
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    setActiveEmbedVideoId(null)
    setPosterFailed(false)

    fetchMovieDetail(imdbId, country)
      .then((data) => {
        if (!cancelled) setDetail(data)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load movie details.')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [imdbId, country])

  useEffect(() => {
    if (!imdbId) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [imdbId, onClose])

  if (!imdbId) return null

  const posterSrc = !posterFailed
    ? (detail?.poster_url || detail?.fallback_thumbnail_url || null)
    : null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-3 sm:p-6 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      data-testid="movie-detail-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="relative flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Close button */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close modal"
          data-testid="modal-close-btn"
          className="absolute right-4 top-4 z-10 rounded-full border border-zinc-800 bg-zinc-900/90 p-2 text-zinc-400 transition hover:bg-zinc-800 hover:text-zinc-100"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="overflow-y-auto p-5 sm:p-7">
          {loading && (
            <div className="flex flex-col gap-5 sm:flex-row animate-pulse">
              <div className="aspect-[2/3] w-48 shrink-0 rounded-xl bg-zinc-800/70" />
              <div className="flex-1 space-y-3 pt-2">
                <div className="h-7 w-2/3 rounded bg-zinc-800" />
                <div className="h-4 w-1/3 rounded bg-zinc-800/70" />
                <div className="h-20 w-full rounded bg-zinc-800/50" />
              </div>
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-red-500/30 bg-red-950/20 p-6 text-sm text-red-300">
              {error}
            </div>
          )}

          {!loading && !error && detail && (
            <div className="space-y-6">
              {/* Top Section: Poster + Core Metadata */}
              <div className="flex flex-col gap-6 sm:flex-row">
                <div className="mx-auto w-44 sm:mx-0 sm:w-52 shrink-0">
                  <div className="aspect-[2/3] overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900 shadow-lg">
                    {posterSrc ? (
                      <img
                        src={posterSrc}
                        alt={detail.title}
                        onError={() => setPosterFailed(true)}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full w-full flex-col items-center justify-center bg-gradient-to-br from-zinc-800 via-zinc-900 to-zinc-950 p-4 text-center">
                        <Film className="mb-2 h-10 w-10 text-amber-400/40" />
                        <span className="text-sm font-semibold text-zinc-200">{detail.title}</span>
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex-1 space-y-4 pr-6">
                  <div>
                    <h2
                      data-testid="modal-movie-title"
                      className="text-2xl font-bold tracking-tight text-zinc-50"
                    >
                      {detail.title}
                    </h2>
                    {detail.original_title && detail.original_title !== detail.title && (
                      <p className="mt-0.5 text-sm italic text-zinc-400">{detail.original_title}</p>
                    )}
                  </div>

                  {/* Rating + Year + Runtime */}
                  <div className="flex flex-wrap items-center gap-2.5 text-xs">
                    {detail.imdb_rating != null && (
                      detail.imdb_id.startsWith('tt') ? (
                        <a
                          href={`https://www.imdb.com/title/${detail.imdb_id}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400/15 px-2.5 py-1.5 font-bold text-amber-300 ring-1 ring-amber-400/35 hover:bg-amber-400/25 transition"
                        >
                          <Star className="h-3.5 w-3.5 fill-amber-300" />
                          <span>{detail.imdb_rating.toFixed(1)}</span>
                          <span className="font-normal text-amber-200/80">
                            ({formatVotes(detail.imdb_votes)} votes)
                          </span>
                        </a>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400/15 px-2.5 py-1.5 font-bold text-amber-300 ring-1 ring-amber-400/35">
                          <Star className="h-3.5 w-3.5 fill-amber-300" />
                          <span>{detail.imdb_rating.toFixed(1)}</span>
                        </span>
                      )
                    )}
                    {detail.year && (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-zinc-900 px-2.5 py-1.5 text-zinc-300 ring-1 ring-zinc-800">
                        <Calendar className="h-3.5 w-3.5 text-zinc-400" />
                        {detail.year}
                      </span>
                    )}
                    {detail.runtime_minutes && (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-zinc-900 px-2.5 py-1.5 text-zinc-300 ring-1 ring-zinc-800">
                        <Clock className="h-3.5 w-3.5 text-zinc-400" />
                        {formatRuntime(detail.runtime_minutes)}
                      </span>
                    )}
                    {detail.imdb_id.startsWith('tt') && (
                      <span className="rounded-lg bg-zinc-900 px-2.5 py-1.5 font-mono text-[11px] text-zinc-400 ring-1 ring-zinc-800">
                        {detail.imdb_id}
                      </span>
                    )}
                  </div>

                  {/* Genres */}
                  {detail.genres.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {detail.genres.map((g) => (
                        <span
                          key={g}
                          className="rounded-full bg-zinc-900 px-2.5 py-0.5 text-[11px] font-medium text-zinc-300 ring-1 ring-zinc-800"
                        >
                          {g}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Director */}
                  {detail.director && (
                    <div className="flex items-center gap-2 text-sm" data-testid="modal-director">
                      <User className="h-4 w-4 text-zinc-400 shrink-0" />
                      <span className="text-zinc-400">Director:</span>
                      <span className="font-medium text-zinc-100">{detail.director}</span>
                    </div>
                  )}

                  {/* Synopsis */}
                  {detail.synopsis && (
                    <p
                      data-testid="modal-synopsis"
                      className="text-sm leading-relaxed text-zinc-300"
                    >
                      {detail.synopsis}
                    </p>
                  )}
                </div>
              </div>

              {/* Lead Cast List with Character Names */}
              {detail.lead_cast.length > 0 && (
                <div className="space-y-2.5 border-t border-zinc-800/80 pt-5" data-testid="modal-cast">
                  <h3 className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                    <Users className="h-4 w-4 text-amber-400" />
                    Lead Cast
                  </h3>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3">
                    {detail.lead_cast.map((member, idx) => (
                      <div
                        key={`${member.name}-${idx}`}
                        className="rounded-xl border border-zinc-800/80 bg-zinc-900/60 px-3 py-2"
                      >
                        <div className="text-xs font-semibold text-zinc-100">{member.name}</div>
                        {member.character && (
                          <div className="mt-0.5 text-[11px] text-zinc-400">
                            as {member.character}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Legal YouTube Uploads */}
              <div className="space-y-3 border-t border-zinc-800/80 pt-5" data-testid="modal-uploads">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  Legal YouTube Uploads ({detail.uploads.length})
                </h3>

                <div className="space-y-3">
                  {detail.uploads.map((up) => {
                    const isEmbedded = activeEmbedVideoId === up.video_id
                    return (
                      <div
                        key={up.video_id}
                        className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50"
                      >
                        <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                          <div className="space-y-1.5 min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="rounded-md bg-zinc-800 px-2 py-0.5 text-xs font-semibold text-zinc-100">
                                {up.channel_name}
                              </span>
                              <span className="text-xs text-zinc-400">
                                {formatDurationSeconds(up.duration_seconds)}
                              </span>
                              {up.official_runtime_minutes && (
                                <span
                                  data-testid="upload-runtime-badge"
                                  className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ${
                                    up.runtime_verified
                                      ? 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30'
                                      : 'bg-amber-500/15 text-amber-300 ring-amber-500/30'
                                  }`}
                                >
                                  <BadgeCheck className="h-3 w-3" />
                                  {up.runtime_verified
                                    ? `Length Verified (${formatDurationSeconds(up.duration_seconds)} / ${formatRuntime(up.official_runtime_minutes)} Official)`
                                    : `Part/Cut (${formatDurationSeconds(up.duration_seconds)} / ${formatRuntime(up.official_runtime_minutes)} Official)`}
                                </span>
                              )}
                              {up.has_captions && (
                                <span className="inline-flex items-center gap-1 rounded-md bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300 ring-1 ring-sky-500/30">
                                  <Subtitles className="h-3 w-3" />
                                  CC / Subtitles
                                </span>
                              )}
                              <span
                                className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ${
                                  up.available_in_country
                                    ? 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30'
                                    : 'bg-rose-500/15 text-rose-300 ring-rose-500/30'
                                }`}
                              >
                                {up.available_in_country ? (
                                  <CheckCircle2 className="h-3 w-3" />
                                ) : (
                                  <AlertTriangle className="h-3 w-3" />
                                )}
                                <Globe2 className="h-3 w-3" />
                                {up.region_status}
                              </span>
                            </div>
                            <p className="truncate text-xs text-zinc-400" title={up.raw_title}>
                              {up.raw_title}
                            </p>
                          </div>

                          <div className="flex shrink-0 flex-wrap items-center gap-2">
                            {up.embeddable && (
                              <button
                                type="button"
                                onClick={() =>
                                  setActiveEmbedVideoId(isEmbedded ? null : up.video_id)
                                }
                                data-testid={`embed-toggle-${up.video_id}`}
                                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition ${
                                  isEmbedded
                                    ? 'bg-zinc-800 text-zinc-100 ring-1 ring-zinc-700'
                                    : 'bg-zinc-800/80 text-zinc-200 ring-1 ring-zinc-700 hover:bg-zinc-700'
                                }`}
                              >
                                {isEmbedded ? (
                                  <>
                                    <Square className="h-3.5 w-3.5" />
                                    Hide Player
                                  </>
                                ) : (
                                  <>
                                    <Play className="h-3.5 w-3.5 fill-current" />
                                    Play Inline
                                  </>
                                )}
                              </button>
                            )}

                            <a
                              href={up.watch_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-testid="watch-on-youtube-link"
                              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-2 text-xs font-bold text-zinc-950 transition hover:bg-amber-300"
                            >
                              Watch on YouTube
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          </div>
                        </div>

                        {isEmbedded && up.embeddable && (
                          <div className="border-t border-zinc-800 bg-black p-3">
                            <div className="aspect-video w-full overflow-hidden rounded-lg">
                              <iframe
                                src={up.embed_url}
                                title={up.raw_title}
                                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                                allowFullScreen
                                className="h-full w-full border-0"
                              />
                            </div>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
