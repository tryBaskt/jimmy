import { useEffect, useRef, useState } from 'react'
import { getPaperSource, type Paper, type PaperSource } from '../api'
import { Checks } from './Checks'

/** The window that opens when a paper is clicked. */
export function ResearchPaperDetail({ paper, onClosed }: { paper: Paper; onClosed: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [source, setSource] = useState<PaperSource | null>(null)

  useEffect(() => dialog.current?.showModal(), [])

  useEffect(() => {
    // Without the link, the results are still worth showing
    getPaperSource(paper.id).then(setSource, () => {})
  }, [paper.id])

  return (
    <dialog ref={dialog} className="research-paper-detail" aria-labelledby="research-paper-detail-title" onClose={onClosed}>
      <div className="research-paper-detail-header">
        <h2 id="research-paper-detail-title">{paper.file_name}</h2>
        <div className="research-paper-detail-actions">
          {source?.type === 'EMAIL' && (
            <a href={source.url} target="_blank" rel="noreferrer">
              Open email
            </a>
          )}
          {source?.type === 'UPLOAD' && <a href={source.url}>Download PDF</a>}
          {/* Closing the dialog itself, rather than just removing it, returns keyboard focus to the paper */}
          <button className="secondary" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
      </div>
      <Checks paper={paper} />
    </dialog>
  )
}
