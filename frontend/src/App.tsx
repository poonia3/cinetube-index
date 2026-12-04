import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  fetchAdminStatus,
  fetchFilters,
  fetchMovies,
  type FiltersMetadata,
  type MovieCardData,
} from './api/client'
import { useDebounce } from './hooks/useDebounce'
import { HeaderBar } from './components/HeaderBar'
import { FilterSidebar } from './components/FilterSidebar'
import { MovieGrid } from './components/MovieGrid'
import { MovieDetailModal } from './components/MovieDetailModal'
import { AdminDrawer } from './components/AdminDrawer'

export default function App() {
  const [filtersMeta, setFiltersMeta] = useState<FiltersMetadata>({
    genres: [],
    channels: [],
    year_min: null,
    year_max: null,
    default_country: 'US',
    countries: [
      { code: 'ALL', label: 'All Regions (Global)' },
      { code: 'US', label: 'United States (US)' },
    ],
  })

  // Query / Filter State
  const [query, setQuery] = useState('')
  const debouncedQuery = useDebounce(query, 250)
  const [country, setCountry] = useState('US')
  const [countryInitialized, setCountryInitialized] = useState(false)
  const [sort, setSort] = useState('imdb_rating_desc')
  const [minVotes, setMinVotes] = useState(500)
  const [minRating, setMinRating] = useState(0)
  const [selectedGenres, setSelectedGenres] = useState<string[]>([])
  const [selectedChannel, setSelectedChannel] = useState('')
  const [yearMin, setYearMin] = useState('')
  const [yearMax, setYearMax] = useState('')
  const [captionsOnly, setCaptionsOnly] = useState(false)
  const [runtimeVerifiedOnly, setRuntimeVerifiedOnly] = useState(false)
  const [page, setPage] = useState(1)

  // Results & UI state
  const [movies, setMovies] = useState<MovieCardData[]>([])
  const [total, setTotal] = useState(0)
  const [totalAllVotes, setTotalAllVotes] = useState(0)
  const [totalPages, setTotalPages] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedMovieId, setSelectedMovieId] = useState<string | null>(null)
  const [adminOpen, setAdminOpen] = useState(false)
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false)
  const [isJobRunning, setIsJobRunning] = useState(false)
  const [refreshTick, setRefreshTick] = useState(0)

  const loadFiltersMeta = useCallback(async () => {
    try {
      const meta = await fetchFilters()
      setFiltersMeta(meta)
      if (!countryInitialized && meta.default_country) {
        setCountry(meta.default_country)
        setCountryInitialized(true)
      }
    } catch {
      // keep fallback metadata
    }
  }, [countryInitialized])

  useEffect(() => {
    void loadFiltersMeta()
  }, [loadFiltersMeta, refreshTick])

  useEffect(() => {
    fetchAdminStatus()
      .then((s) => setIsJobRunning(Boolean(s.active_job)))
      .catch(() => {})
  }, [adminOpen, refreshTick])

  // Reset pagination whenever filters/search/sort change
  useEffect(() => {
    setPage(1)
  }, [
    debouncedQuery,
    country,
    sort,
    minVotes,
    minRating,
    selectedGenres,
    selectedChannel,
    yearMin,
    yearMax,
    captionsOnly,
    runtimeVerifiedOnly,
  ])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)

    const parsedYearMin = yearMin.trim() ? Number(yearMin) : null
    const parsedYearMax = yearMax.trim() ? Number(yearMax) : null

    fetchMovies({
      q: debouncedQuery,
      sort,
      min_votes: minVotes,
      min_rating: minRating,
      genres: selectedGenres,
      year_min: Number.isFinite(parsedYearMin) ? parsedYearMin : null,
      year_max: Number.isFinite(parsedYearMax) ? parsedYearMax : null,
      channel_id: selectedChannel || undefined,
      captions_only: captionsOnly,
      runtime_verified_only: runtimeVerifiedOnly,
      country,
      page,
      page_size: 24,
    })
      .then((res) => {
        if (!cancelled) {
          setMovies(res.items)
          setTotal(res.total)
          setTotalAllVotes(res.total_all_votes ?? res.total)
          setTotalPages(res.total_pages)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load movies.')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [
    debouncedQuery,
    country,
    sort,
    minVotes,
    minRating,
    selectedGenres,
    selectedChannel,
    yearMin,
    yearMax,
    captionsOnly,
    runtimeVerifiedOnly,
    page,
    refreshTick,
  ])

  const toggleGenre = (genre: string) => {
    setSelectedGenres((prev) =>
      prev.includes(genre) ? prev.filter((g) => g !== genre) : [...prev, genre],
    )
  }

  const activeFilterCount = useMemo(() => {
    let n = 0
    if (selectedGenres.length > 0) n += selectedGenres.length
    if (selectedChannel) n += 1
    if (minRating > 0) n += 1
    if (yearMin || yearMax) n += 1
    if (captionsOnly) n += 1
    if (runtimeVerifiedOnly) n += 1
    return n
  }, [selectedGenres, selectedChannel, minRating, yearMin, yearMax, captionsOnly, runtimeVerifiedOnly])

  const resetAllFilters = () => {
    setQuery('')
    setSelectedGenres([])
    setSelectedChannel('')
    setMinRating(0)
    setYearMin('')
    setYearMax('')
    setCaptionsOnly(false)
    setRuntimeVerifiedOnly(false)
    setMinVotes(500)
    setSort('imdb_rating_desc')
    setCountry(filtersMeta.default_country || 'US')
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 flex flex-col">
      <HeaderBar
        query={query}
        onQueryChange={setQuery}
        country={country}
        countries={filtersMeta.countries}
        onCountryChange={setCountry}
        sort={sort}
        onSortChange={setSort}
        minVotes={minVotes}
        onMinVotesChange={setMinVotes}
        totalResults={total}
        totalAllVotes={totalAllVotes}
        isJobRunning={isJobRunning}
        onOpenAdmin={() => setAdminOpen(true)}
        onToggleMobileFilters={() => setMobileFiltersOpen((v) => !v)}
        activeFilterCount={activeFilterCount}
      />

      <main className="mx-auto flex w-full max-w-[1600px] flex-1 gap-6 px-4 py-6 sm:px-6">
        {/* Desktop Filter Sidebar */}
        <div className="hidden w-64 shrink-0 lg:block">
          <div className="sticky top-32 max-h-[calc(100vh-9rem)] overflow-y-auto pr-2">
            <FilterSidebar
              genres={filtersMeta.genres}
              selectedGenres={selectedGenres}
              onToggleGenre={toggleGenre}
              channels={filtersMeta.channels}
              selectedChannel={selectedChannel}
              onChannelChange={setSelectedChannel}
              minRating={minRating}
              onMinRatingChange={setMinRating}
              yearMin={yearMin}
              yearMax={yearMax}
              onYearMinChange={setYearMin}
              onYearMaxChange={setYearMax}
              captionsOnly={captionsOnly}
              onCaptionsOnlyChange={setCaptionsOnly}
              runtimeVerifiedOnly={runtimeVerifiedOnly}
              onRuntimeVerifiedOnlyChange={setRuntimeVerifiedOnly}
              onReset={resetAllFilters}
              hasActiveFilters={activeFilterCount > 0 || Boolean(query)}
            />
          </div>
        </div>

        {/* Mobile Collapsible Filters */}
        {mobileFiltersOpen && (
          <div className="fixed inset-0 z-40 flex lg:hidden bg-black/70 backdrop-blur-xs">
            <div className="h-full w-72 overflow-y-auto border-r border-zinc-800 bg-zinc-950 p-5">
              <div className="mb-4 flex justify-end">
                <button
                  type="button"
                  onClick={() => setMobileFiltersOpen(false)}
                  className="rounded-lg border border-zinc-800 px-3 py-1 text-xs text-zinc-300"
                >
                  Done
                </button>
              </div>
              <FilterSidebar
                genres={filtersMeta.genres}
                selectedGenres={selectedGenres}
                onToggleGenre={toggleGenre}
                channels={filtersMeta.channels}
                selectedChannel={selectedChannel}
                onChannelChange={setSelectedChannel}
                minRating={minRating}
                onMinRatingChange={setMinRating}
                yearMin={yearMin}
                yearMax={yearMax}
                onYearMinChange={setYearMin}
                onYearMaxChange={setYearMax}
                captionsOnly={captionsOnly}
                onCaptionsOnlyChange={setCaptionsOnly}
                runtimeVerifiedOnly={runtimeVerifiedOnly}
                onRuntimeVerifiedOnlyChange={setRuntimeVerifiedOnly}
                onReset={resetAllFilters}
                hasActiveFilters={activeFilterCount > 0 || Boolean(query)}
              />
            </div>
            <div className="flex-1" onClick={() => setMobileFiltersOpen(false)} />
          </div>
        )}

        {/* Movie Catalog Grid */}
        <section className="min-w-0 flex-1">
          <MovieGrid
            movies={movies}
            loading={loading}
            error={error}
            page={page}
            totalPages={totalPages}
            onPageChange={setPage}
            onSelectMovie={setSelectedMovieId}
            onResetFilters={resetAllFilters}
          />
        </section>
      </main>

      <MovieDetailModal
        imdbId={selectedMovieId}
        country={country}
        onClose={() => setSelectedMovieId(null)}
      />

      <AdminDrawer
        open={adminOpen}
        channels={filtersMeta.channels}
        onClose={() => setAdminOpen(false)}
        onCatalogUpdated={() => setRefreshTick((t) => t + 1)}
      />
    </div>
  )
}
