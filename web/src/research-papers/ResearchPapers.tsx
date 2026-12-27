import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { listPapers, type Paper } from '../api'
import { HIGH_SCORE } from './Checks'
import { ResearchPaperDetail } from './ResearchPaperDetail'
import { ScanEmail } from './ScanEmail'
import { Upload } from './Upload'

// The longest name a tile shows. ResearchPaperDetail shows all of it.
const MAX_NAME = 50
// How often to look for new results while papers are being checked
const REFRESH_MS = 3_000

export function ResearchPapers() {
  const [papers, setPapers] = useState<Paper[]>([])
  const [failed, setFailed] = useState(false)
  // Jimmy's sources link to a paper with ?open=
  const [params, setParams] = useSearchParams()
  const [openId, setOpenId] = useState(params.get('open'))
  // Why a paper wasn't added, or email wasn't scanned
  const [problem, setProblem] = useState('')

  const load = () => {
    setFailed(false)
    listPapers().then(setPapers, () => setFailed(true))
  }
  useEffect(load, [])

  useEffect(() => {
    if (!papers.some((paper) => paper.checks.pending)) return
    const timer = setTimeout(load, REFRESH_MS)
    return () => clearTimeout(timer)
  }, [papers])

  const open = papers.find((paper) => paper.id === openId)

  const close = () => {
    setOpenId(null)
    if (params.has('open')) setParams({}, { replace: true })
  }

  return (
    <>
      <div className="page-header">
        <h1>Research papers</h1>
        <div className="page-actions">
          <ScanEmail onProblem={setProblem} onProgress={load} />
          <Upload
            onProblem={setProblem}
            onAdded={(paper) => {
              setPapers((current) => [paper, ...current])
              load()
            }}
          />
        </div>
      </div>
      {problem && (
        <p className="error page-problem" role="alert">
          {problem}
        </p>
      )}
      {failed && (
        <div className="status" role="alert">
          <p>Your research papers didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      <ul className="papers">
        {papers.map((paper) => (
          <li key={paper.id}>
            <button className="paper" aria-haspopup="dialog" onClick={() => setOpenId(paper.id)}>
              <span className="paper-name">{shorten(paper.file_name)}</span>
              {paper.portfolios.length > 0 && (
                <span className="paper-portfolios">
                  {paper.portfolios.map((name) => (
                    <span key={name}>Fits {name}</span>
                  ))}
                </span>
              )}
              <span className="paper-margin">
                <span className="paper-date">
                  {new Date(paper.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
                </span>
                {paper.matches.map((match) => (
                  <span key={match.idea_name} className="paper-match">
                    <span>{match.idea_name}</span>{' '}
                    <b className={match.match_pct >= HIGH_SCORE ? 'circled' : undefined}>{match.match_pct}%</b>
                  </span>
                ))}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {open && <ResearchPaperDetail paper={open} onClosed={close} />}
    </>
  )
}

/** Cuts a long name after a whole word, or mid-word if it's one very long word. */
function shorten(name: string) {
  if (name.length <= MAX_NAME) return name
  const cut = name.slice(0, MAX_NAME)
  return `${cut.replace(/[\s,_-]+[^\s,_-]*$/, '') || cut}…`
}
