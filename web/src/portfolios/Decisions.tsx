import { Fragment } from 'react'
import type { PortfolioDetails } from '../api'
import { monthAndYear } from './months'

const percent = (weight: number) => `${weight > 0 && weight < 1 ? weight.toFixed(1) : Math.round(weight)}%`

export function Decisions({ months }: { months: PortfolioDetails['decisions'] }) {
  return months.map(({ month, decisions }) => (
    <section key={month} className="decision-month">
      <h2>{monthAndYear(month)}</h2>
      <div>
        {!decisions.length && <p className="muted">No meaningful changes</p>}
        {decisions.map((decision, i) => (
          <div key={i} className="decision">
            <h3>{decision.title}</h3>
            <ul>
              {decision.changes.map((change) => (
                <li key={change.symbol}>
                  <span>{change.name || change.symbol}</span>
                  <span className="muted">{percent(change.before_pct)}</span>
                  <span className="muted">
                    <span aria-hidden="true">→</span>
                    <span className="visually-hidden">to</span>
                  </span>
                  <b>{percent(change.after_pct)}</b>
                </li>
              ))}
            </ul>
            <p>{decision.summary}</p>
            {decision.sources.length > 0 && (
              <p className="sources">
                Sources:{' '}
                {decision.sources.map((source, i) => (
                  <Fragment key={i}>
                    {i > 0 && ', '}
                    {source.url ? (
                      <a href={source.url} target="_blank" rel="noreferrer">
                        {source.headline}
                      </a>
                    ) : (
                      source.headline
                    )}
                  </Fragment>
                ))}
              </p>
            )}
          </div>
        ))}
      </div>
    </section>
  ))
}
