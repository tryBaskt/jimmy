import { useEffect, useState } from 'react'
import { listChecks, type Check, type CheckResults, type Direction, type Paper } from '../api'
import { TRAIT_NAMES } from '../portfolios/traits'

/** Scores from here up are circled */
const HIGH_SCORE = 70

const DIRECTIONS: Record<Direction, string> = {
  SUPPORTS: 'Supports',
  CONTRADICTS: 'Contradicts',
  MIXED: 'Mixed',
}

/** How well a paper fits each portfolio and matches each watchlist idea. One result is open at a time. */
export function Checks({ paper }: { paper: Paper }) {
  const [results, setResults] = useState<CheckResults>({ portfolios: [], ideas: [] })
  const [failed, setFailed] = useState(false)
  // undefined until the user presses one, and null when they've closed it
  const [picked, setPicked] = useState<string | null>()
  const { pending, done, failed: failures } = paper.checks

  const load = () => {
    setFailed(false)
    listChecks(paper.id).then(setResults, () => setFailed(true))
  }
  // The page keeps the paper's counts up to date, so new results are fetched only when there are some
  useEffect(load, [paper.id, pending, done, failures])

  const all = [...results.portfolios, ...results.ideas]
  const openId = picked === undefined ? all.find((check) => check.status === 'DONE')?.id : picked
  const toggle = (id: string) => setPicked(id === openId ? null : id)

  if (failed)
    return (
      <div className="paper-failed" role="alert">
        <p>The results didn't load.</p>
        <button onClick={load}>Try again</button>
      </div>
    )

  return (
    <>
      {results.portfolios.length > 0 && (
        <section className="checks" aria-labelledby="portfolio-checks">
          <h3 id="portfolio-checks">Portfolios</h3>
          <ul>
            {results.portfolios.map((check) => (
              <Result
                key={check.id}
                {...check}
                name={check.portfolio_name}
                percent={check.score}
                label={check.traits?.length ? listTraits(check.traits) : null}
                open={check.id === openId}
                onToggle={() => toggle(check.id)}
              />
            ))}
          </ul>
        </section>
      )}
      {results.ideas.length > 0 && (
        <section className="checks" aria-labelledby="idea-checks">
          <h3 id="idea-checks">Watchlist ideas</h3>
          <ul>
            {results.ideas.map((check) => (
              <Result
                key={check.id}
                {...check}
                name={check.idea_name}
                percent={check.match_pct}
                label={check.direction && DIRECTIONS[check.direction]}
                open={check.id === openId}
                onToggle={() => toggle(check.id)}
              />
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

/** Such as "Key beliefs, themes, and approach" */
function listTraits(traits: string[]) {
  const names = traits.map((id) => TRAIT_NAMES[id] ?? id)
  const text = new Intl.ListFormat('en-US').format(names.map((name) => name.toLowerCase()))
  return text.charAt(0).toUpperCase() + text.slice(1)
}

interface ResultProps extends Pick<Check, 'status' | 'explanation' | 'evidence' | 'error'> {
  name: string
  percent: number | null
  label: string | null
  open: boolean
  onToggle: () => void
}

function Result({ name, percent, label, status, explanation, evidence, error, open, onToggle }: ResultProps) {
  if (status !== 'DONE')
    return (
      <li>
        <div className="check-row">
          <span className="match">–</span>
          <span>{name}</span>
        </div>
        <div className="check-details">
          {status === 'PENDING' && <p className="muted">Checking…</p>}
          {status === 'FAILED' && <p className="error">This wasn't checked. {error}</p>}
        </div>
      </li>
    )
  return (
    <li>
      <h4>
        <button className="check-row" aria-expanded={open} onClick={onToggle}>
          <span className="match">
            <span className={percent! >= HIGH_SCORE ? 'circled' : undefined}>{percent}%</span>
          </span>
          <span>{name}</span>
        </button>
      </h4>
      {open && (
        <div className="check-details">
          {label && <p className="direction">{label}</p>}
          {explanation && <p>{explanation}</p>}
          {evidence?.map(({ quote, page }) => (
            <blockquote key={quote}>
              <p>{quote}</p>
              <footer>Page {page}</footer>
            </blockquote>
          ))}
        </div>
      )}
    </li>
  )
}
