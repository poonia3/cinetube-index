import { RotateCcw, Star, Subtitles, Tv, Calendar, Tag, BadgeCheck } from 'lucide-react'
import type { ChannelItem } from '../api/client'

interface FilterSidebarProps {
  genres: string[]
  selectedGenres: string[]
  onToggleGenre: (genre: string) => void
  channels: ChannelItem[]
  selectedChannel: string
  onChannelChange: (channelId: string) => void
  minRating: number
  onMinRatingChange: (val: number) => void
  yearMin: string
  yearMax: string
  onYearMinChange: (val: string) => void
  onYearMaxChange: (val: string) => void
  captionsOnly: boolean
  onCaptionsOnlyChange: (val: boolean) => void
  runtimeVerifiedOnly: boolean
  onRuntimeVerifiedOnlyChange: (val: boolean) => void
  onReset: () => void
  hasActiveFilters: boolean
}

const DECADES = [
  { label: 'Pre-1960', min: '1900', max: '1959' },
  { label: '1960s', min: '1960', max: '1969' },
  { label: '1970s', min: '1970', max: '1979' },
  { label: '1980s', min: '1980', max: '1989' },
  { label: '1990s', min: '1990', max: '1999' },
  { label: '2000s+', min: '2000', max: '2030' },
]

export function FilterSidebar({
  genres,
  selectedGenres,
  onToggleGenre,
  channels,
  selectedChannel,
  onChannelChange,
  minRating,
  onMinRatingChange,
  yearMin,
  yearMax,
  onYearMinChange,
  onYearMaxChange,
  captionsOnly,
  onCaptionsOnlyChange,
  runtimeVerifiedOnly,
  onRuntimeVerifiedOnlyChange,
  onReset,
  hasActiveFilters,
}: FilterSidebarProps) {
  return (
    <aside className="space-y-6 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">Filters</h2>
        {hasActiveFilters && (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex items-center gap-1 text-xs font-medium text-amber-400 hover:text-amber-300"
          >
            <RotateCcw className="h-3 w-3" />
            Reset
          </button>
        )}
      </div>

      {/* Minimum IMDb Rating Slider */}
      <div className="space-y-2.5 rounded-xl border border-zinc-800/80 bg-zinc-900/50 p-3.5">
        <div className="flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300">
            <Star className="h-3.5 w-3.5 text-amber-400" />
            Min IMDb Rating
          </span>
          <span className="rounded bg-amber-400/15 px-2 py-0.5 text-xs font-semibold text-amber-300">
            {minRating > 0 ? `★ ${minRating.toFixed(1)}+` : 'Any'}
          </span>
        </div>
        <input
          type="range"
          min={0}
          max={9}
          step={0.5}
          value={minRating}
          onChange={(e) => onMinRatingChange(Number(e.target.value))}
          aria-label="Minimum IMDb rating"
          className="w-full accent-amber-400 cursor-pointer"
        />
        <div className="flex justify-between text-[10px] text-zinc-500">
          <span>0.0</span>
          <span>5.0</span>
          <span>7.0</span>
          <span>9.0</span>
        </div>
      </div>

      {/* Studio Channel Filter */}
      <div className="space-y-2">
        <label className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300">
          <Tv className="h-3.5 w-3.5 text-zinc-400" />
          Studio Channel
        </label>
        <select
          value={selectedChannel}
          onChange={(e) => onChannelChange(e.target.value)}
          aria-label="Studio channel filter"
          data-testid="channel-filter-select"
          className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 focus:border-amber-400/50 focus:outline-none"
        >
          <option value="">All Studio Channels</option>
          {channels.map((ch) => (
            <option key={ch.channel_id} value={ch.channel_id}>
              {ch.name} ({ch.upload_count})
            </option>
          ))}
        </select>
      </div>

      {/* Captions / Subtitles Toggle */}
      <div className="space-y-2">
        <div className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-900/50 px-3.5 py-2.5">
          <span className="inline-flex items-center gap-2 text-xs font-medium text-zinc-200">
            <Subtitles className="h-4 w-4 text-sky-400" />
            Captions / Subtitles
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={captionsOnly}
            onClick={() => onCaptionsOnlyChange(!captionsOnly)}
            data-testid="captions-toggle"
            className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full transition-colors ${
              captionsOnly ? 'bg-amber-400' : 'bg-zinc-700'
            }`}
          >
            <span
              className={`pointer-events-none inline-block h-4 w-4 translate-y-0.5 rounded-full bg-zinc-950 shadow transition-transform ${
                captionsOnly ? 'translate-x-4.5' : 'translate-x-0.5'
              }`}
            />
          </button>
        </div>

        <div className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-900/50 px-3.5 py-2.5">
          <span
            className="inline-flex items-center gap-2 text-xs font-medium text-zinc-200"
            title="Show only uploads whose YouTube duration matches official IMDb/TMDb theatrical runtime within ±15%"
          >
            <BadgeCheck className="h-4 w-4 text-emerald-400" />
            Runtime Verified Only
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={runtimeVerifiedOnly}
            onClick={() => onRuntimeVerifiedOnlyChange(!runtimeVerifiedOnly)}
            data-testid="runtime-verified-toggle"
            className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full transition-colors ${
              runtimeVerifiedOnly ? 'bg-emerald-400' : 'bg-zinc-700'
            }`}
          >
            <span
              className={`pointer-events-none inline-block h-4 w-4 translate-y-0.5 rounded-full bg-zinc-950 shadow transition-transform ${
                runtimeVerifiedOnly ? 'translate-x-4.5' : 'translate-x-0.5'
              }`}
            />
          </button>
        </div>
      </div>

      {/* Release Year / Decade Range */}
      <div className="space-y-2.5">
        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300">
          <Calendar className="h-3.5 w-3.5 text-zinc-400" />
          Release Year / Decade
        </div>
        <div className="grid grid-cols-2 gap-2">
          <input
            type="number"
            min={1895}
            max={2030}
            placeholder="From (e.g. 1960)"
            value={yearMin}
            onChange={(e) => onYearMinChange(e.target.value)}
            aria-label="Minimum release year"
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
          />
          <input
            type="number"
            min={1895}
            max={2030}
            placeholder="To (e.g. 1999)"
            value={yearMax}
            onChange={(e) => onYearMaxChange(e.target.value)}
            aria-label="Maximum release year"
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
          />
        </div>
        <div className="flex flex-wrap gap-1.5">
          {DECADES.map((d) => {
            const active = yearMin === d.min && yearMax === d.max
            return (
              <button
                key={d.label}
                type="button"
                onClick={() => {
                  if (active) {
                    onYearMinChange('')
                    onYearMaxChange('')
                  } else {
                    onYearMinChange(d.min)
                    onYearMaxChange(d.max)
                  }
                }}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  active
                    ? 'bg-amber-400/20 text-amber-300 ring-1 ring-amber-400/50'
                    : 'bg-zinc-900 text-zinc-400 ring-1 ring-zinc-800 hover:text-zinc-200'
                }`}
              >
                {d.label}
              </button>
            )
          })}
        </div>
      </div>

      {/* Genres Multi-Select */}
      <div className="space-y-2.5">
        <div className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-300">
          <Tag className="h-3.5 w-3.5 text-zinc-400" />
          Genres
        </div>
        <div className="flex flex-wrap gap-1.5">
          {genres.map((genre) => {
            const active = selectedGenres.includes(genre)
            return (
              <button
                key={genre}
                type="button"
                onClick={() => onToggleGenre(genre)}
                className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                  active
                    ? 'bg-amber-400 text-zinc-950 font-semibold'
                    : 'bg-zinc-900 text-zinc-300 ring-1 ring-zinc-800 hover:bg-zinc-800 hover:text-zinc-100'
                }`}
              >
                {genre}
              </button>
            )
          })}
        </div>
      </div>
    </aside>
  )
}
