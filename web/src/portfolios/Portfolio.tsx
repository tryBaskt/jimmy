import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getPortfolio, saveOpened, type PortfolioDetails } from '../api'
import { Decisions } from './Decisions'
import { Profile } from './Profile'
import { Statements } from './Statements'
import { UploadStatements } from './UploadStatements'

// How often to look for results while statements are being read, or a profile is being written
const REFRESH_MS = 3_000

const TABS = ['Profile', 'Decisions', 'Statements'] as const

export function Portfolio() {
  const id = useParams().id!
  const [portfolio, setPortfolio] = useState<PortfolioDetails | null>(null)
  const [failed, setFailed] = useState<'missing' | 'not loaded' | null>(null)
  // null until the user picks one
  const [picked, setPicked] = useState<(typeof TABS)[number] | null>(null)

  const load = () => {
    setFailed(null)
    getPortfolio(id).then(setPortfolio, (e) =>
      setFailed(e instanceof ApiError && [404, 422].includes(e.status) ? 'missing' : 'not loaded'),
    )
  }
  useEffect(load, [id])

  useEffect(() => {
    if (!portfolio?.reports.some((report) => report.upload_status === 'PENDING')) return
    const timer = setTimeout(load, REFRESH_MS)
    return () => clearTimeout(timer)
  }, [portfolio])

  // Until there's a profile, the statements are all there is to see
  const tab = picked ?? (portfolio?.profile ? 'Profile' : 'Statements')

  const profileShown = tab === 'Profile' && portfolio?.profile ? portfolio.id : null
  useEffect(() => {
    if (profileShown) saveOpened('PROFILE_OPENED', profileShown)
  }, [profileShown])

  return (
    <>
      <Link className="back" to="/portfolios">
        Portfolios
      </Link>
      {portfolio && (
        <>
          <UploadStatements portfolio={portfolio} onAdded={load} />
          {portfolio.reports.length > 0 && (
            <>
              <div className="tabs" role="tablist">
                {TABS.map((name) => (
                  <button key={name} role="tab" aria-selected={name === tab} onClick={() => setPicked(name)}>
                    {name}
                  </button>
                ))}
              </div>
              <div role="tabpanel" aria-label={tab}>
                {tab === 'Profile' && portfolio.profile && <Profile profile={portfolio.profile} />}
                {tab === 'Decisions' && <Decisions months={portfolio.decisions} />}
                {tab === 'Statements' && <Statements statements={portfolio.reports} />}
              </div>
            </>
          )}
        </>
      )}
      {failed && (
        <div className="status" role="alert">
          <p>{failed === 'missing' ? "This portfolio doesn't exist." : "This portfolio didn't load."}</p>
          {failed === 'not loaded' && <button onClick={load}>Try again</button>}
        </div>
      )}
    </>
  )
}
