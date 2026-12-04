import { Film, ChevronLeft, ChevronRight } from 'lucide-react'
import type { MovieCardData } from '../api/client'
import { MovieCard } from './MovieCard'

interface MovieGridProps {
  movies: MovieCardData[]
  loading: boolean
  error: string | null
  page: number
  totalPages: number
  onPageChange: (page: number) => void
  onSelectMovie: (imdbId: string) => void
  onResetFilters: () => void
}

export function MovieGrid({
  movies,
  loading,
  error,
  page,
  totalPages,
  onPageChange,
  onSelectMovie,
  onResetFilters,
}: MovieGridProps) {
  if (error) {
    return (
      <div className="rounded-2xl border border-red-500/30 bg-red-950/20 p-8 text-center">
        <p className="text-sm font-medium text-red-300">{error}</p>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5">
        {Array.from({ length: 10 }).map((_, idx) => (
          <div
            key={idx}
            className="overflow-hidden rounded-2xl border border-zinc-800/80 bg-zinc-900/40 animate-pulse"
          >
            <div className="aspect-[2/3] w-full bg-zinc-800/60" />
            <div className="space-y-2 p-3.5">
              <div className="h-4 w-3/4 rounded bg-zinc-800" />
              <div className="h-3 w-1/2 rounded bg-zinc-800/70" />
              <div className="h-3 w-5/6 rounded bg-zinc-800/50" />
            </div>
          </div>
        ))}
      </div>
    )
  }

  if (movies.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center rounded-2xl border border-zinc-800/80 bg-zinc-900/30 py-20 px-6 text-center">
        <Film className="mb-3 h-10 w-10 text-zinc-600" />
        <h3 className="text-base font-semibold text-zinc-200">No matching legal movies found</h3>
        <p className="mt-1 max-w-md text-xs text-zinc-400">
          Try lowering the Minimum IMDb Votes threshold, switching Country Availability to All Regions, or clearing your filters.
        </p>
        <button
          type="button"
          onClick={onResetFilters}
          className="mt-4 rounded-xl bg-amber-400 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-300 transition"
        >
          Reset All Filters
        </button>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div
        data-testid="movie-grid"
        className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5"
      >
        {movies.map((movie) => (
          <MovieCard key={movie.imdb_id} movie={movie} onSelect={onSelectMovie} />
        ))}
      </div>

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-3 pt-2">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            className="inline-flex items-center gap-1 rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 disabled:opacity-40 hover:bg-zinc-800"
          >
            <ChevronLeft className="h-4 w-4" />
            Previous
          </button>
          <span className="text-xs text-zinc-400">
            Page <strong className="text-zinc-100">{page}</strong> of {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
            className="inline-flex items-center gap-1 rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 disabled:opacity-40 hover:bg-zinc-800"
          >
            Next
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  )
}
