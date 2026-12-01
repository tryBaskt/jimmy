import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { feedApi, type FeedEntry, type FeedStatus, type Sync } from '../api'
import { AppHeader } from '../components/AppHeader'
import { relativeTime } from '../time'

const POLL_MS = 2500
const STATUS_TEXT: Record<string, string> = {
  queued: 'Starting',
  listing: 'Checking your inbox',
  screening: 'Finding research',
  reading: 'Reading research',
  extracting: 'Summarising research',
  scoring: 'Ranking for you',
}

function isActive(sync: Sync | null | undefined): boolean {
  return !!sync && sync.status !== 'succeeded' && sync.status !== 'failed'
}

export function Feed() {
  const [params] = useSearchParams()
  const [status, setStatus] = useState<FeedStatus | null>(null)
  const [items, setItems] = useState<FeedEntry[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [sync, setSync] = useState<Sync | null>(null)
  const [error, setError] = useState('')
  const [loadingMore, setLoadingMore] = useState(false)
  const newestBatch = useRef(0)

  useEffect(() => {
    newestBatch.current = items.reduce((max, item) => Math.max(max, item.batch_seq), 0)
  }, [items])

  const loadFirstPage = useCallback(async () => {
    const page = await feedApi.page()
    setItems(page.items)
    setCursor(page.next_cursor)
  }, [])

  useEffect(() => {
    feedApi
      .status()
      .then(async (s) => {
        setStatus(s)
        if (isActive(s.last_sync)) setSync(s.last_sync)
        if (s.connection === 'connected') await loadFirstPage()
        // Just connected: start the first sync straight away.
        if (params.get('connected') === '1' && s.connection === 'connected' && s.has_profile && !isActive(s.last_sync)) {
          const started = await feedApi.refresh()
          setSync(started.sync)
        }
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : 'Could not load your feed.'))
  }, [loadFirstPage, params])

  const syncId = sync?.id
  const syncStatus = sync?.status

  // Poll the running sync; when it succeeds, put the new batch on top (earlier stories keep their order).
  useEffect(() => {
    if (!syncId || syncStatus === 'succeeded' || syncStatus === 'failed') return
    let stopped = false
    let timer = 0
    const tick = async () => {
      try {
        const { sync: latest } = await feedApi.sync(syncId)
        setSync(latest)
        if (latest.status === 'succeeded') {
          const newest = newestBatch.current
          const fresh = newest ? await feedApi.newer(newest) : await feedApi.page()
          if (newest) setItems((previous) => [...fresh.items, ...previous])
          else {
            setItems(fresh.items)
            setCursor(fresh.next_cursor)
          }
          setStatus(await feedApi.status())
          return
        }
        if (latest.status === 'failed') {
          setStatus(await feedApi.status())
          return
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Lost contact with the server.')
      }
      if (!stopped) timer = window.setTimeout(() => void tick(), POLL_MS)
    }
    timer = window.setTimeout(() => void tick(), POLL_MS)
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [syncId, syncStatus])

  const refresh = async () => {
    setError('')
    try {
      const { sync: started } = await feedApi.refresh()
      setSync(started)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not refresh.')
    }
  }

  const connect = async () => {
    try {
      const { url } = await feedApi.connectUrl()
      window.location.assign(url)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start connecting Gmail.')
    }
  }

  const loadOlder = async () => {
    if (!cursor) return
    setLoadingMore(true)
    try {
      const page = await feedApi.page(cursor)
      setItems((previous) => [...previous, ...page.items])
      setCursor(page.next_cursor)
    } finally {
      setLoadingMore(false)
    }
  }

  const running = isActive(sync)
  const lastRefreshed = status?.last_successful_sync?.finished_at

  return (
    <div className="app">
      <AppHeader />
      <main className="page feed-page">
        <div className="feed-title">
          <div className="page-title">
            <h1>Feed</h1>
            {status?.connection === 'connected' && lastRefreshed && (
              <div className="muted small">Last refreshed {relativeTime(lastRefreshed)}</div>
            )}
          </div>
          {status?.connection === 'connected' && status.has_profile && (
            <button type="button" className="refresh-button" disabled={running} onClick={() => void refresh()}>
              {running ? 'Refreshing…' : 'Refresh'}
            </button>
          )}
        </div>

        {error && <p className="error">{error}</p>}
        {!status && !error && <div className="muted">Loading…</div>}

        {status && !status.has_profile && (
          <section className="panel empty-state">
            <h2>Build your profile first</h2>
            <p className="muted">Jimmy ranks research against your investor profile.</p>
            <Link to="/" className="button-link">
              Go to Profile
            </Link>
          </section>
        )}

        {status && status.has_profile && status.connection !== 'connected' && (
          <section className="panel empty-state">
            <h2>{status.connection === 'none' ? 'Connect Gmail' : 'Reconnect Gmail'}</h2>
            <p className="muted">
              Jimmy reads the research in your Gmail (read-only) and ranks it for you.
            </p>
            <button type="button" className="connect-button" onClick={() => void connect()}>
              {status.connection === 'none' ? 'Connect Gmail' : 'Reconnect Gmail'}
            </button>
          </section>
        )}

        {running && sync && (
          <div className="notice sync-notice" aria-live="polite">
            {STATUS_TEXT[sync.status] ?? 'Working'}… {sync.research_found} research email
            {sync.research_found === 1 ? '' : 's'} found
          </div>
        )}
        {sync?.status === 'failed' && <p className="error">The last refresh didn't finish: {sync.error}</p>}

        {status?.connection === 'connected' && status.has_profile && items.length === 0 && !running && (
          <div className="muted">No research yet. Press Refresh to check your email.</div>
        )}

        {items.length > 0 && (
          <ol className="timeline">
            {items.map((entry) => (
              <li key={entry.id}>
                <Link to={`/feed/${entry.id}`} className="feed-card">
                  <div className="feed-card-head">
                    <span className="strong">{entry.source ?? 'Research'}</span>
                    <span className="muted small">· {relativeTime(entry.received_at)}</span>
                  </div>
                  <h2>{entry.title}</h2>
                  <p className="feed-summary">{entry.summary}</p>
                  {entry.reasons.length > 0 && (
                    <div className="why">
                      <div className="label">Why you're seeing this</div>
                      <ul>
                        {entry.reasons.map((reason) => (
                          <li key={reason.text}>{reason.text}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </Link>
              </li>
            ))}
          </ol>
        )}

        {cursor && (
          <button type="button" className="button-secondary load-older" disabled={loadingMore} onClick={() => void loadOlder()}>
            {loadingMore ? 'Loading…' : 'Load older'}
          </button>
        )}
      </main>
    </div>
  )
}
