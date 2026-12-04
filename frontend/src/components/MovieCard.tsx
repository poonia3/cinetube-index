import { useState } from 'react'
import { Film, Subtitles, Layers, BadgeCheck } from 'lucide-react'
import { formatRuntime, formatVotes, type MovieCardData } from '../api/client'

interface MovieCardProps {
  movie: MovieCardData
  onSelect: (imdbId: string) => void
}

const POSTER_GRADIENTS = [
  'from-zinc-800 via-slate-900 to-zinc-950',
  'from-stone-800 via-zinc-900 to-neutral-950',
  'from-slate-800 via-indigo-950/60 to-zinc-950',
  'from-amber-950/60 via-zinc-900 to-zinc-950',
  'from-emerald-950/50 via-zinc-900 to-zinc-950',
]

function gradientForId(id: string): string {
  let hash = 0
  for (let i = 0; i < id.length; i += 1) {
    hash = (hash * 31 + id.charCodeAt(i)) % POSTER_GRADIENTS.length
  }
  return POSTER_GRADIENTS[Math.abs(hash) % POSTER_GRADIENTS.length]
}

export function MovieCard({ movie, onSelect }: MovieCardProps) {
  const [imgStage, setImgStage] = useState<'poster' | 'thumb' | 'fallback'>(() => {
    if (movie.poster_url) return 'poster'
    if (movie.fallback_thumbnail_url) return 'thumb'
    return 'fallback'
  })

  const imageSrc =
    imgStage === 'poster'
      ? movie.poster_url
      : imgStage === 'thumb'
        ? movie.fallback_thumbnail_url
        : null

  const topCast = movie.lead_cast.slice(0, 3).map((c) => c.name)

  return (
    <button
      type="button"
      onClick={() => onSelect(movie.imdb_id)}
      data-testid="movie-card"
      data-imdb-id={movie.imdb_id}
      data-rating={movie.imdb_rating ?? 0}
      className="group flex flex-col overflow-hidden rounded-2xl border border-zinc-800/80 bg-zinc-900/60 text-left transition duration-200 hover:-translate-y-0.5 hover:border-amber-400/40 hover:bg-zinc-900 hover:shadow-xl hover:shadow-black/40 focus:outline-none focus:ring-2 focus:ring-amber-400/60"
    >
      {/* Poster / Thumbnail Area */}
      <div className="relative aspect-[2/3] w-full overflow-hidden bg-zinc-950">
        {imageSrc ? (
          <img
            src={imageSrc}
            alt={movie.title}
            loading="lazy"
            onError={() => {
              if (imgStage === 'poster' && movie.fallback_thumbnail_url) {
                setImgStage('thumb')
              } else {
                setImgStage('fallback')
              }
            }}
            className={`h-full w-full transition duration-300 group-hover:scale-[1.03] ${
              imgStage === 'thumb' ? 'object-cover' : 'object-cover'
            }`}
          />
        ) : (
          <div
            className={`flex h-full w-full flex-col items-center justify-center bg-gradient-to-br ${gradientForId(
              movie.imdb_id,
            )} p-5 text-center`}
          >
            <Film className="mb-3 h-9 w-9 text-amber-400/40" />
            <span className="line-clamp-3 text-base font-semibold tracking-tight text-zinc-200">
              {movie.title}
            </span>
            {movie.year && (
              <span className="mt-1.5 text-xs font-medium text-zinc-400">{movie.year}</span>
            )}
          </div>
        )}

        {/* Bottom gradient vignette */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-zinc-950 via-zinc-950/60 to-transparent" />

        {/* Top-left IMDb Rating Badge */}
        {movie.imdb_rating != null && (
          <div
            data-testid="movie-card-rating"
            className="absolute left-2.5 top-2.5 flex items-center gap-1 rounded-lg bg-zinc-950/85 px-2 py-1 text-xs font-bold text-amber-300 ring-1 ring-amber-400/35 backdrop-blur-sm"
          >
            <span>★ {movie.imdb_rating.toFixed(1)}</span>
            <span className="text-[10px] font-medium text-zinc-400">
              ({formatVotes(movie.imdb_votes)})
            </span>
          </div>
        )}

        {/* Top-right Verified, CC & multi-upload badges */}
        <div className="absolute right-2.5 top-2.5 flex items-center gap-1">
          {movie.runtime_verified && (
            <span
              title={`Full runtime verified against IMDb (${formatRuntime(movie.yt_duration_minutes)} YT vs ${formatRuntime(movie.runtime_minutes)} Official)`}
              className="inline-flex items-center rounded-md bg-zinc-950/85 px-1.5 py-1 text-[10px] font-semibold text-emerald-300 ring-1 ring-emerald-400/35 backdrop-blur-sm"
            >
              <BadgeCheck className="h-3 w-3" />
            </span>
          )}
          {movie.has_captions && (
            <span
              title="Subtitles / Captions available"
              className="inline-flex items-center rounded-md bg-zinc-950/85 px-1.5 py-1 text-[10px] font-semibold text-sky-300 ring-1 ring-sky-400/30 backdrop-blur-sm"
            >
              <Subtitles className="h-3 w-3" />
            </span>
          )}
          {movie.upload_count > 1 && (
            <span
              title={`${movie.upload_count} legal uploads`}
              className="inline-flex items-center gap-0.5 rounded-md bg-zinc-950/85 px-1.5 py-1 text-[10px] font-semibold text-emerald-300 ring-1 ring-emerald-400/30 backdrop-blur-sm"
            >
              <Layers className="h-3 w-3" />
              {movie.upload_count}
            </span>
          )}
        </div>

        {/* Bottom-left Studio Channel Badge */}
        {movie.primary_channel_name && (
          <div className="absolute bottom-2.5 left-2.5 max-w-[85%] truncate rounded-md bg-zinc-950/85 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-zinc-200 ring-1 ring-zinc-700/80 backdrop-blur-sm">
            {movie.primary_channel_name}
          </div>
        )}
      </div>

      {/* Card Body */}
      <div className="flex flex-1 flex-col justify-between gap-2 p-3.5">
        <div>
          <h3
            data-testid="movie-card-title"
            className="line-clamp-1 text-sm font-semibold text-zinc-100 group-hover:text-amber-300 transition-colors"
          >
            {movie.title}
          </h3>
          <div className="mt-1 flex items-center gap-1.5 text-xs text-zinc-400">
            <span>{movie.year ?? '—'}</span>
            <span>•</span>
            <span>{formatRuntime(movie.runtime_minutes)}</span>
            {movie.genres[0] && (
              <>
                <span>•</span>
                <span className="truncate">{movie.genres[0]}</span>
              </>
            )}
          </div>
        </div>

        {topCast.length > 0 && (
          <p className="line-clamp-2 text-[11px] leading-relaxed text-zinc-400">
            {topCast.join(', ')}
          </p>
        )}
      </div>
    </button>
  )
}
