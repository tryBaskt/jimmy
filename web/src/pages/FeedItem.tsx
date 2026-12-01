import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { feedApi, type FeedItemDetail } from '../api'
import { AppHeader } from '../components/AppHeader'
import { relativeTime } from '../time'

function Chips({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return (
    <div>
      <div className="label">{title}</div>
      <div className="chips">
        {items.map((item) => (
          <span key={item} className="chip">
            {item}
          </span>
        ))}
      </div>
    </div>
  )
}

export function FeedItem() {
  const { id = '' } = useParams()
  const [item, setItem] = useState<FeedItemDetail | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    feedApi
      .item(id)
      .then(({ item: loaded }) => setItem(loaded))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : 'Could not load this research.'))
  }, [id])

  const call = item?.call && item.call.direction !== 'none' ? item.call : null

  return (
    <div className="app">
      <AppHeader />
      <main className="page item-page">
        <Link to="/feed" className="small">
          ← Back to feed
        </Link>
        {error && <p className="error">{error}</p>}
        {!item && !error && <div className="muted">Loading…</div>}
        {item && (
          <>
            <div className="page-title">
              <div className="muted small">
                {item.source ?? 'Research'}
                {item.authors.length > 0 && ` · ${item.authors.join(', ')}`} · {relativeTime(item.received_at)}
              </div>
              <h1>{item.title}</h1>
            </div>

            <section className="panel">
              <h2>Summary</h2>
              <p className="summary">{item.summary}</p>
              {item.key_points.length > 0 && (
                <ul className="claims">
                  {item.key_points.map((point) => (
                    <li key={point}>{point}</li>
                  ))}
                </ul>
              )}
              {call && (
                <p className="small">
                  <span className="strong">The call:</span> {call.direction}
                  {call.rating && `, ${call.rating}`}
                  {call.price_target && `, target ${call.price_target}`}
                  {call.changed && ' (changed)'}
                </p>
              )}
            </section>

            {item.reasons && item.reasons.length > 0 && (
              <section className="panel">
                <h2>Why you're seeing this</h2>
                <ul className="claims">
                  {item.reasons.map((reason) => (
                    <li key={reason.text}>{reason.text}</li>
                  ))}
                </ul>
              </section>
            )}

            <section className="panel">
              <div className="grid-4">
                <Chips
                  title="Companies"
                  items={item.companies.map((c) => (c.ticker ? `${c.name} (${c.ticker})` : c.name))}
                />
                <Chips title="Industries" items={item.industries} />
                <Chips title="Regions" items={item.regions} />
                <Chips title="Themes" items={[...item.themes, ...item.macro_topics]} />
              </div>
            </section>

            <a href={item.gmail_url} target="_blank" rel="noreferrer" className="button-link gmail-link">
              Open in Gmail
            </a>
          </>
        )}
      </main>
    </div>
  )
}
