import { useEffect, useRef } from 'react'
import { Film, Globe2, Search, SlidersHorizontal, X, RefreshCw, ArrowUpDown, Users } from 'lucide-react'
import type { CountryOption } from '../api/client'

interface HeaderBarProps {
  query: string
  onQueryChange: (val: string) => void
  country: string
  countries: CountryOption[]
  onCountryChange: (code: string) => void
  sort: string
  onSortChange: (sort: string) => void
  minVotes: number
  onMinVotesChange: (votes: number) => void
  totalResults: number
  totalAllVotes: number
  isJobRunning: boolean
  onOpenAdmin: () => void
  onToggleMobileFilters: () => void
  activeFilterCount: number
}

const SORT_OPTIONS = [
  { value: 'imdb_rating_desc', label: 'IMDb Rating: High → Low' },
  { value: 'imdb_rating_asc', label: 'IMDb Rating: Low → High' },
  { value: 'imdb_votes_desc', label: 'Most IMDb Votes' },
  { value: 'year_desc', label: 'Release Year: Newest' },
  { value: 'year_asc', label: 'Release Year: Oldest' },
  { value: 'runtime_desc', label: 'Runtime: Longest' },
  { value: 'recently_indexed', label: 'Recently Indexed' },
]

const VOTE_PRESETS = [
  { value: 0, label: '0+ (All)' },
  { value: 100, label: '100+ votes' },
  { value: 500, label: '500+ votes' },
  { value: 5000, label: '5K+ votes' },
  { value: 25000, label: '25K+ votes' },
  { value: 50000, label: '50K+ votes' },
]

export function HeaderBar({
  query,
  onQueryChange,
  country,
  countries,
  onCountryChange,
  sort,
  onSortChange,
  minVotes,
  onMinVotesChange,
  totalResults,
  totalAllVotes,
  isJobRunning,
  onOpenAdmin,
  onToggleMobileFilters,
  activeFilterCount,
}: HeaderBarProps) {
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.key === '/' &&
        document.activeElement?.tagName !== 'INPUT' &&
        document.activeElement?.tagName !== 'TEXTAREA' &&
        document.activeElement?.tagName !== 'SELECT'
      ) {
        e.preventDefault()
        inputRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  return (
    <header className="sticky top-0 z-30 border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-3.5 sm:px-6">
        {/* Top Row: Brand, Search, Admin */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2.5 mr-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-400/15 ring-1 ring-amber-400/30 text-amber-300">
              <Film className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-zinc-100 leading-tight">
                CineTube Index
              </h1>
              <p className="text-[11px] text-zinc-400 leading-tight">
                Verified Legal YouTube Movies
              </p>
            </div>
          </div>

          {/* Search Input */}
          <div className="relative flex-1 min-w-[240px]">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="Search title, actor, director, genre, or studio...  (press /)"
              aria-label="Search movies"
              data-testid="search-input"
              className="w-full rounded-xl border border-zinc-800 bg-zinc-900/90 py-2.5 pl-10 pr-9 text-sm text-zinc-100 placeholder-zinc-500 transition focus:border-amber-400/60 focus:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-amber-400/20"
            />
            {query && (
              <button
                type="button"
                onClick={() => onQueryChange('')}
                aria-label="Clear search"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onToggleMobileFilters}
              className="inline-flex lg:hidden items-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:border-zinc-700 hover:bg-zinc-800"
            >
              <SlidersHorizontal className="h-4 w-4" />
              Filters
              {activeFilterCount > 0 && (
                <span className="rounded-full bg-amber-400 px-1.5 py-0.5 text-[10px] font-bold text-zinc-950">
                  {activeFilterCount}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={onOpenAdmin}
              data-testid="admin-drawer-btn"
              className="inline-flex items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-xs font-medium text-zinc-200 transition hover:border-amber-400/40 hover:bg-zinc-800/80"
            >
              <RefreshCw className={`h-3.5 w-3.5 text-amber-400 ${isJobRunning ? 'animate-spin' : ''}`} />
              <span>Catalog Sync</span>
              {isJobRunning && (
                <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
              )}
            </button>
          </div>
        </div>

        {/* Bottom Controls Row: Country, Sort, Min IMDb Votes, Result Count */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2.5">
            {/* Country Availability */}
            <label className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 text-zinc-300">
              <Globe2 className="h-3.5 w-3.5 text-sky-400 shrink-0" />
              <span className="text-zinc-400 hidden sm:inline">Region:</span>
              <select
                value={country}
                onChange={(e) => onCountryChange(e.target.value)}
                aria-label="Country availability"
                data-testid="country-select"
                className="bg-transparent font-medium text-zinc-100 focus:outline-none cursor-pointer"
              >
                {countries.map((c) => (
                  <option key={c.code} value={c.code} className="bg-zinc-900 text-zinc-100">
                    {c.label}
                  </option>
                ))}
              </select>
            </label>

            {/* Sort Selector */}
            <label className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 text-zinc-300">
              <ArrowUpDown className="h-3.5 w-3.5 text-amber-400 shrink-0" />
              <span className="text-zinc-400 hidden sm:inline">Sort:</span>
              <select
                value={sort}
                onChange={(e) => onSortChange(e.target.value)}
                aria-label="Sort movies"
                data-testid="sort-select"
                className="bg-transparent font-medium text-zinc-100 focus:outline-none cursor-pointer"
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} className="bg-zinc-900 text-zinc-100">
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            {/* Min IMDb Votes */}
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 text-zinc-300">
              <Users className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
              <span className="text-zinc-400 hidden sm:inline">Min Votes:</span>
              <select
                value={minVotes}
                onChange={(e) => onMinVotesChange(Number(e.target.value))}
                aria-label="Minimum IMDb votes"
                data-testid="min-votes-select"
                className="bg-transparent font-medium text-zinc-100 focus:outline-none cursor-pointer"
              >
                {VOTE_PRESETS.map((preset) => (
                  <option key={preset.value} value={preset.value} className="bg-zinc-900 text-zinc-100">
                    {preset.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => onMinVotesChange(minVotes > 0 ? 0 : 500)}
                data-testid="min-votes-toggle"
                title={minVotes > 0 ? 'Include obscure low-vote titles (0+)' : 'Restore 500+ vote filter'}
                className={`ml-1 rounded px-1.5 py-0.5 text-[10px] font-semibold transition ${
                  minVotes === 0
                    ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                    : 'bg-zinc-800 text-zinc-400 hover:text-zinc-200'
                }`}
              >
                {minVotes === 0 ? 'All Votes' : 'Show 0+'}
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 text-zinc-400 font-medium" data-testid="results-count">
            <span>
              {totalResults} {totalResults === 1 ? 'movie' : 'movies'} indexed
            </span>
            {minVotes > 0 && totalAllVotes > totalResults && (
              <button
                type="button"
                onClick={() => onMinVotesChange(0)}
                className="rounded-md bg-zinc-900 px-2 py-0.5 text-[11px] font-medium text-amber-300 ring-1 ring-amber-400/30 hover:bg-zinc-800 transition"
              >
                +{(totalAllVotes - totalResults).toLocaleString()} under {minVotes} votes (Show All)
              </button>
            )}
          </div>
        </div>
      </div>
    </header>
  )
}
