import { useEffect, useRef } from 'react'
import type { Paper } from '../api'
import { Checks } from './Checks'

/** The window that opens when a paper is clicked. */
export function ResearchPaperDetail({ paper, onClosed }: { paper: Paper; onClosed: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => dialog.current?.showModal(), [])

  return (
    <dialog ref={dialog} className="research-paper-detail" aria-labelledby="research-paper-detail-title" onClose={onClosed}>
      <div className="research-paper-detail-header">
        <h2 id="research-paper-detail-title">{paper.file_name}</h2>
        {/* Closing the dialog itself, rather than just removing it, returns keyboard focus to the paper */}
        <button className="secondary" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </div>
      <Checks paper={paper} />
    </dialog>
  )
}
