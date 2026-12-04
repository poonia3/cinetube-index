import { useEffect, useState } from 'react'
import {
  X,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Database,
  Terminal,
  Gauge,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react'
import {
  addChannel,
  fetchAdminStatus,
  triggerCrawlJob,
  triggerImdbImportJob,
  triggerRevalidateJob,
  triggerTmdbJob,
  type AdminStatus,
  type ChannelItem,
} from '../api/client'

interface AdminDrawerProps {
  open: boolean
  channels: ChannelItem[]
  onClose: () => void
  onCatalogUpdated: () => void
}

export function AdminDrawer({ open, channels, onClose, onCatalogUpdated }: AdminDrawerProps) {
  const [status, setStatus] = useState<AdminStatus | null>(null)
  const [identifier, setIdentifier] = useState('')
  const [channelName, setChannelName] = useState('')
  const [channelRegion, setChannelRegion] = useState('US')
  const [crawlMode, setCrawlMode] = useState('playlists')
  const [keywords, setKeywords] = useState('full movie, complete film, feature')
  const [crawlChannelId, setCrawlChannelId] = useState('')
  const [maxVideos, setMaxVideos] = useState(2500)
  const [submitting, setSubmitting] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  const loadStatus = async () => {
    try {
      const data = await fetchAdminStatus()
      setStatus(data)
    } catch {
      // ignore transient polling errors
    }
  }

  useEffect(() => {
    if (!open) return
    void loadStatus()
    const interval = window.setInterval(() => {
      void loadStatus()
    }, 2000)
    return () => window.clearInterval(interval)
  }, [open])

  const wasRunning = Boolean(status?.active_job)
  useEffect(() => {
    if (open && !wasRunning && status?.recent_jobs[0]?.status === 'completed') {
      onCatalogUpdated()
    }
  }, [wasRunning])

  if (!open) return null

  const quota = status?.quota ?? { today_units: 0, total_units: 0, daily_limit: 10000 }
  const quotaPct = Math.min(100, Math.round((quota.today_units / Math.max(1, quota.daily_limit)) * 100))

  const handleAddChannel = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!identifier.trim()) return
    setSubmitting(true)
    setFeedback(null)
    try {
      const created = await addChannel({
        identifier: identifier.trim(),
        name: channelName.trim() || undefined,
        region: channelRegion.trim().toUpperCase() || 'US',
        crawl_mode: crawlMode,
        fallback_to_uploads: true,
        playlist_keywords: keywords
          .split(',')
          .map((k) => k.trim())
          .filter(Boolean),
      })
      setFeedback({ type: 'ok', text: `Added ${created.name} (${created.channel_id}) to registry.` })
      setIdentifier('')
      setChannelName('')
      onCatalogUpdated()
      await loadStatus()
    } catch (err) {
      setFeedback({
        type: 'err',
        text: err instanceof Error ? err.message : 'Failed to add channel.',
      })
    } finally {
      setSubmitting(false)
    }
  }

  const runJob = async (action: () => Promise<unknown>, label: string) => {
    setFeedback(null)
    try {
      await action()
      setFeedback({ type: 'ok', text: `${label} job started.` })
      await loadStatus()
    } catch (err) {
      setFeedback({
        type: 'err',
        text: err instanceof Error ? err.message : `Failed to start ${label}.`,
      })
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      data-testid="admin-drawer"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="flex h-full w-full max-w-lg flex-col border-l border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-zinc-100">Catalog Sync & Studio Registry</h2>
            <p className="text-xs text-zinc-400">
              Quota-safe ingestion (search.list disabled) & revalidation
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto p-5 text-xs">
          {/* Feedback banner */}
          {feedback && (
            <div
              className={`flex items-center gap-2 rounded-xl border px-3.5 py-2.5 ${
                feedback.type === 'ok'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
              }`}
            >
              {feedback.type === 'ok' ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <AlertCircle className="h-4 w-4 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          {/* Quota Meter */}
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 font-semibold text-zinc-200">
                <Gauge className="h-4 w-4 text-amber-400" />
                Estimated YouTube API Quota (Today)
              </span>
              <span className="font-mono font-semibold text-amber-300">
                {quota.today_units.toLocaleString()} / {quota.daily_limit.toLocaleString()} units
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
              <div
                className="h-full rounded-full bg-amber-400 transition-all"
                style={{ width: `${Math.max(quota.today_units > 0 ? 2 : 0, quotaPct)}%` }}
              />
            </div>
            <p className="text-[11px] text-zinc-400">
              Total tracked all-time: <span className="font-mono text-zinc-200">{quota.total_units}</span> units
              (1 unit per playlists.list / playlistItems.list / videos.list call).
            </p>
          </div>

          {/* Background Sync Jobs */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Background Jobs
            </h3>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                value={crawlChannelId}
                onChange={(e) => setCrawlChannelId(e.target.value)}
                aria-label="Channel to crawl"
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-100 focus:border-amber-400/50 focus:outline-none"
              >
                <option value="">All Allowlisted Channels ({channels.length})</option>
                {channels.map((ch) => (
                  <option key={ch.channel_id} value={ch.channel_id}>
                    {ch.name}
                  </option>
                ))}
              </select>

              <label className="flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-400">
                <span>Max/ch:</span>
                <input
                  type="number"
                  min={1}
                  max={20000}
                  value={maxVideos}
                  onChange={(e) => setMaxVideos(Number(e.target.value) || 25)}
                  className="w-full bg-transparent text-zinc-100 focus:outline-none"
                />
              </label>
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={Boolean(status?.active_job)}
                onClick={() =>
                  runJob(
                    () =>
                      triggerCrawlJob({
                        channel_id: crawlChannelId || null,
                        max_videos: maxVideos,
                      }),
                    'Channel crawl',
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-2 font-semibold text-zinc-950 hover:bg-amber-300 disabled:opacity-50 transition"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${status?.active_job ? 'animate-spin' : ''}`} />
                Crawl Channels
              </button>

              <button
                type="button"
                disabled={Boolean(status?.active_job)}
                onClick={() => runJob(() => triggerRevalidateJob(false), 'Revalidation')}
                className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-2 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50 transition"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                Revalidate Active
              </button>

              <button
                type="button"
                disabled={Boolean(status?.active_job)}
                onClick={() => runJob(() => triggerTmdbJob(false), 'TMDb enrichment')}
                className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-2 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50 transition"
              >
                <Sparkles className="h-3.5 w-3.5 text-sky-400" />
                Enrich TMDb
              </button>

              <button
                type="button"
                disabled={Boolean(status?.active_job)}
                onClick={() => runJob(() => triggerImdbImportJob(), 'IMDb dataset import')}
                className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-2 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50 transition"
              >
                <Database className="h-3.5 w-3.5 text-purple-400" />
                Import IMDb Ratings
              </button>
            </div>
            <div className="rounded-lg border border-zinc-800/80 bg-zinc-950/70 overflow-hidden" data-testid="channel-coverage-table">
              <div className="border-b border-zinc-800 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-400 flex justify-between">
                <span>Channel Scan Coverage</span>
                <span>Scanned / Total YT • Movies</span>
              </div>
              <div className="max-h-40 overflow-y-auto divide-y divide-zinc-800/60">
                {channels.map((ch) => {
                  const totalYt = ch.yt_video_count ?? 0
                  const scanned = ch.scanned_video_count ?? 0
                  const pct = totalYt > 0 ? Math.min(100, Math.round((scanned / totalYt) * 100)) : 0
                  return (
                    <div key={ch.channel_id} className="flex items-center justify-between px-3 py-1.5 text-[11px]">
                      <span className="truncate font-medium text-zinc-200 max-w-[170px]" title={ch.name}>
                        {ch.name}
                      </span>
                      <div className="flex items-center gap-2 font-mono text-[10px]">
                        <span className={pct >= 98 ? 'text-emerald-300' : 'text-zinc-400'}>
                          {totalYt > 0 ? `${scanned.toLocaleString()}/${totalYt.toLocaleString()} (${pct}%)` : `${scanned} scanned`}
                        </span>
                        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-amber-300">
                          {ch.upload_count}m ({ch.imdb_matched_count} IMDb)
                        </span>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>

          {/* Add Studio Channel Form */}
          <form
            onSubmit={handleAddChannel}
            className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Add Verified Legal Studio Channel
            </h3>
            <div className="space-y-2.5">
              <input
                type="text"
                required
                placeholder="Channel ID (UC...), @handle, or YouTube URL"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  placeholder="Studio Name (optional)"
                  value={channelName}
                  onChange={(e) => setChannelName(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
                />
                <input
                  type="text"
                  maxLength={2}
                  placeholder="Region (e.g. US)"
                  value={channelRegion}
                  onChange={(e) => setChannelRegion(e.target.value.toUpperCase())}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={crawlMode}
                  onChange={(e) => setCrawlMode(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-100 focus:border-amber-400/50 focus:outline-none"
                >
                  <option value="playlists">Auto Movie Playlists</option>
                  <option value="uploads_fallback">Playlists + Uploads Fallback</option>
                  <option value="uploads_only">Uploads Playlist Only (UU...)</option>
                </select>
                <input
                  type="text"
                  placeholder="Playlist keywords"
                  value={keywords}
                  onChange={(e) => setKeywords(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder-zinc-500 focus:border-amber-400/50 focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex items-center gap-1.5 rounded-xl bg-zinc-100 px-3.5 py-2 font-semibold text-zinc-950 hover:bg-white disabled:opacity-50 transition"
              >
                <Plus className="h-3.5 w-3.5" />
                {submitting ? 'Adding...' : 'Add Studio Channel'}
              </button>
            </div>
          </form>

          {/* Live Job Logs */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                <Terminal className="h-3.5 w-3.5 text-emerald-400" />
                Live Job Logs
              </span>
              {status?.active_job && (
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                  Running: {status.active_job.job_type}
                </span>
              )}
            </div>
            <div className="max-h-52 overflow-y-auto rounded-xl border border-zinc-800 bg-black p-3 font-mono text-[11px] leading-relaxed text-zinc-300">
              {status && status.logs.length > 0 ? (
                status.logs.map((line, i) => (
                  <div key={i} className="whitespace-pre-wrap break-words">
                    {line}
                  </div>
                ))
              ) : (
                <div className="text-zinc-500">
                  No job logs yet. Trigger a crawl, revalidation, or TMDb enrichment above.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
