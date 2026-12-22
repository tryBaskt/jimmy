import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, createPortfolio, listPortfolios, type PortfolioSummary } from '../api'
import { monthAndYear } from './months'

export function Portfolios() {
  const [portfolios, setPortfolios] = useState<PortfolioSummary[]>([])
  const [failed, setFailed] = useState(false)
  const [creating, setCreating] = useState(false)
  const navigate = useNavigate()

  const load = () => {
    setFailed(false)
    listPortfolios().then(setPortfolios, () => setFailed(true))
  }
  useEffect(load, [])

  return (
    <>
      <div className="page-header">
        <h1>Portfolios</h1>
        <button onClick={() => setCreating(true)}>New portfolio</button>
      </div>
      {failed && (
        <div className="status" role="alert">
          <p>Your portfolios didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      <ul className="papers">
        {portfolios.map((portfolio) => (
          <li key={portfolio.id}>
            <button className="paper" onClick={() => navigate(`/portfolios/${portfolio.id}`)}>
              <span className="paper-name">{portfolio.name}</span>
              <span className="paper-date">
                {portfolio.latest_month ? monthAndYear(portfolio.latest_month) : 'No statements yet'}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {creating && (
        <NewPortfolio
          onClosed={() => setCreating(false)}
          onCreated={(portfolio) => setPortfolios((current) => [...current, portfolio])}
        />
      )}
    </>
  )
}

function NewPortfolio({
  onClosed,
  onCreated,
}: {
  onClosed: () => void
  onCreated: (portfolio: PortfolioSummary) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState('')

  useEffect(() => dialog.current?.showModal(), [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setProblem('')
    try {
      onCreated(await createPortfolio(name))
      dialog.current?.close()
    } catch (e) {
      const isTaken = e instanceof ApiError && e.status === 409
      setProblem(isTaken ? 'You already have a portfolio with this name.' : "This wasn't created. Try again.")
      setSaving(false)
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby="new-portfolio-title" onClose={onClosed}>
      <form onSubmit={create}>
        <h2 id="new-portfolio-title">New portfolio</h2>
        <label htmlFor="portfolio-name">Name</label>
        <input
          id="portfolio-name"
          value={name}
          maxLength={60}
          required
          pattern=".*\S.*"
          autoComplete="off"
          aria-invalid={!!problem}
          onChange={(e) => setName(e.target.value)}
        />
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
        <div className="dialog-actions">
          <button disabled={saving}>{saving ? 'Creating…' : 'Create'}</button>
          <button type="button" className="secondary" onClick={() => dialog.current?.close()}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
