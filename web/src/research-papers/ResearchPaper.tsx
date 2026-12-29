import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { getPaperSource, listPapers, nameOf, saveOpened, type Paper, type PaperSource } from '../api'
import { Checks } from './Checks'

// How often to look for new results while the paper is being checked
const REFRESH_MS = 3_000

/** A paper's matches on the left, and the paper itself on the right. */
export function ResearchPaper() {
  const id = useParams().id!
  // undefined if the user has no such paper, and null until that's known
  const [paper, setPaper] = useState<Paper | null | undefined>(null)
  const [failed, setFailed] = useState(false)
  const [source, setSource] = useState<PaperSource | null>(null)
  const [sourceFailed, setSourceFailed] = useState(false)

  const load = () => {
    setFailed(false)
    listPapers().then(
      (papers) => setPaper(papers.find((paper) => paper.id === id)),
      () => setFailed(true),
    )
  }
  useEffect(load, [id])

  useEffect(() => {
    if (!paper?.checks.pending) return
    const timer = setTimeout(load, REFRESH_MS)
    return () => clearTimeout(timer)
  }, [paper])

  const loadSource = () => {
    setSourceFailed(false)
    getPaperSource(id).then(setSource, () => setSourceFailed(true))
  }

  const found = !!paper
  useEffect(() => {
    if (!found) return
    saveOpened('PAPER_OPENED', id)
    loadSource()
  }, [found, id])

  const openedSource = () => saveOpened('PAPER_SOURCE_OPENED', id)

  return (
    <div className="research-paper">
      <Link className="back" to="/research-papers">
        Research papers
      </Link>
      {paper && (
        <>
          <div className="page-header">
            <h1>{nameOf(paper)}</h1>
            {source?.type === 'EMAIL' && (
              <a href={source.url} target="_blank" rel="noreferrer" onClick={openedSource}>
                Open email
              </a>
            )}
            {source?.type === 'UPLOAD' && (
              <a href={source.url} onClick={openedSource}>
                Download PDF
              </a>
            )}
          </div>
          <div className="research-paper-sides">
            <div className="research-paper-matches">
              <Checks key={id} paper={paper} />
            </div>
            <div className="research-paper-pdf">
              {/* The browser's own PDF viewer, as wide as it fits, without the list of pages at its side */}
              {source && <iframe src={`${source.pdf_url}#view=FitH&navpanes=0`} title={nameOf(paper)} />}
              {sourceFailed && (
                <div className="paper-failed" role="alert">
                  <p>The paper didn't load.</p>
                  <button onClick={loadSource}>Try again</button>
                </div>
              )}
            </div>
          </div>
        </>
      )}
      {paper === undefined && !failed && (
        <p className="status" role="alert">
          This research paper doesn't exist.
        </p>
      )}
      {failed && (
        <div className="status" role="alert">
          <p>This research paper didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
    </div>
  )
}
