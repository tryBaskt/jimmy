import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Claim, type ProfileResponse, type UploadedDocument } from '../api'
import { AppHeader } from '../components/AppHeader'

const DOCUMENTS_PER_PAGE = 10

const PARSER_LABELS: Record<string, string> = {
  robinhood_csv: 'Robinhood activity (CSV)',
  robinhood_pdf: 'Robinhood statement (PDF)',
}

function formatDate(value: string | null): string {
  if (!value) return ''
  const date = new Date(value.length === 10 ? `${value}T00:00:00` : value)
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

function covers(doc: UploadedDocument): string {
  if (!doc.period_start || !doc.period_end) return '—'
  return `${formatDate(doc.period_start)} – ${formatDate(doc.period_end)}`
}

function ClaimCard({ title, claims }: { title: string; claims: Claim[] }) {
  return (
    <section className="panel">
      <h2>{title}</h2>
      <ul className="claims">
        {claims.map((claim) => (
          <li key={claim.text}>{claim.text}</li>
        ))}
      </ul>
    </section>
  )
}

export function Profile() {
  const [data, setData] = useState<ProfileResponse | null>(null)
  const [error, setError] = useState('')
  const [page, setPage] = useState(0)

  useEffect(() => {
    api
      .profile()
      .then(setData)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : 'Could not load your profile.'))
  }, [])

  const documents = data?.documents ?? []
  const pageCount = Math.max(1, Math.ceil(documents.length / DOCUMENTS_PER_PAGE))
  const currentPage = Math.min(page, pageCount - 1)
  const pageDocuments = documents.slice(currentPage * DOCUMENTS_PER_PAGE, (currentPage + 1) * DOCUMENTS_PER_PAGE)

  const profile = data?.profile
  const interests = profile
    ? [
        { title: 'Themes', items: profile.research_interests.themes },
        { title: 'Macro', items: profile.research_interests.macro },
        { title: 'Industries', items: profile.research_interests.industries },
        { title: 'Regions', items: profile.research_interests.regions },
      ]
    : []

  return (
    <div className="app">
      <AppHeader />
      <main className="page">
        <div className="page-title">
          <h1>Profile</h1>
          {profile && data?.updated_at && <div className="muted">Updated {formatDate(data.updated_at)}</div>}
        </div>

        {error && <p className="error">{error}</p>}
        {!data && !error && <div className="muted">Loading…</div>}

        {data && !profile && data.documents.length === 0 && (
          <section className="panel empty-state">
            <h2>No documents yet</h2>
            <p className="muted">
              Upload account statements or activity exports and Jimmy will build your profile from them.
            </p>
            <Link to="/upload" className="button-link">
              Upload documents
            </Link>
          </section>
        )}

        {data && !profile && data.documents.length > 0 && (
          <section className="panel empty-state">
            <h2>Your profile isn't ready yet</h2>
            <p className="muted">Jimmy is still working on your documents, or the last attempt didn't finish.</p>
            <Link to="/upload" className="button-link">
              View progress
            </Link>
          </section>
        )}

        {profile && (
          <>
            <section className="panel">
              <h2>Summary</h2>
              <p className="summary">{profile.summary}</p>
            </section>

            <div className="grid-3">
              <ClaimCard title="Style" claims={profile.style} />
              <ClaimCard title="Risk" claims={profile.risk} />
              <ClaimCard title="Behavior" claims={profile.behavior} />
            </div>

            <section className="panel">
              <h2>Research interests</h2>
              <p className="muted small">Topics this investor is likely to care about.</p>
              <div className="grid-4 interests">
                {interests.map((group) => (
                  <div key={group.title}>
                    <div className="label">{group.title}</div>
                    <div className="chips">
                      {group.items.map((item) => (
                        <span key={item} className="chip">
                          {item}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </>
        )}

        {data && data.documents.length > 0 && (
          <section className="panel table-panel">
            <div className="panel-header">
              <h2>Documents</h2>
              <Link to="/upload" className="button-secondary">
                Upload documents
              </Link>
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Type</th>
                    <th>Covers</th>
                    <th>Uploaded</th>
                    <th>
                      <span className="sr-only">Download</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {pageDocuments.map((doc) => (
                    <tr key={doc.id}>
                      <td className="strong">{doc.filename}</td>
                      <td className="muted">{(doc.parser && PARSER_LABELS[doc.parser]) ?? '—'}</td>
                      <td>{covers(doc)}</td>
                      <td className="muted">{formatDate(doc.uploaded_at)}</td>
                      <td className="right">
                        <a href={doc.download_url}>Download</a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {pageCount > 1 && (
              <nav className="pagination" aria-label="Documents pages">
                <button
                  type="button"
                  className="button-secondary"
                  disabled={currentPage === 0}
                  onClick={() => setPage(currentPage - 1)}
                >
                  Previous
                </button>
                <span className="muted small">
                  {currentPage * DOCUMENTS_PER_PAGE + 1}–{currentPage * DOCUMENTS_PER_PAGE + pageDocuments.length} of{' '}
                  {documents.length}
                </span>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={currentPage >= pageCount - 1}
                  onClick={() => setPage(currentPage + 1)}
                >
                  Next
                </button>
              </nav>
            )}
          </section>
        )}
      </main>
    </div>
  )
}
