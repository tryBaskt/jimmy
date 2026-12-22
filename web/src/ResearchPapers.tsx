import { useEffect, useRef, useState } from 'react'
import {
  addPaper,
  ApiError,
  listChecks,
  listPapers,
  uploadPaper,
  type Check,
  type Direction,
  type Paper,
} from './api'

const MAX_BYTES = 25 * 1024 * 1024
// The longest name a tile shows. The results window shows all of it.
const MAX_NAME = 50
// How often to look for new results while papers are being checked
const REFRESH_MS = 3_000

const DIRECTIONS: Record<Direction, string> = {
  SUPPORTS: 'Supports',
  CONTRADICTS: 'Contradicts',
  MIXED: 'Mixed',
}

export function ResearchPapers() {
  const [papers, setPapers] = useState<Paper[]>([])
  const [failed, setFailed] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)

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

  return (
    <>
      <Upload
        onAdded={(paper) => {
          setPapers((current) => [paper, ...current])
          load()
        }}
      />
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
              {paper.matches.map((match) => (
                <span key={match.idea_name} className="paper-match">
                  <span>{match.idea_name}</span> <b>{match.match_pct}%</b>
                </span>
              ))}
              <span className="paper-date">
                {new Date(paper.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {open && <ResultsDialog paper={open} onClosed={() => setOpenId(null)} />}
    </>
  )
}

/** Cuts a long name after a whole word, or mid-word if it's one very long word. */
function shorten(name: string) {
  if (name.length <= MAX_NAME) return name
  const cut = name.slice(0, MAX_NAME)
  return `${cut.replace(/[\s,_-]+[^\s,_-]*$/, '') || cut}…`
}

/** The page's title and upload button. Picking a file uploads it straight away. */
function Upload({ onAdded }: { onAdded: (paper: Paper) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState<'Uploading…' | 'Checking paper…' | null>(null)
  const [problem, setProblem] = useState('')

  const upload = async (file: File) => {
    setProblem('')
    if (file.type !== 'application/pdf') return setProblem(`${file.name} isn't a PDF.`)
    if (file.size > MAX_BYTES) return setProblem(`${file.name} is larger than 25 MB.`)

    setStep('Uploading…')
    let uploadId
    try {
      uploadId = await uploadPaper(file)
    } catch {
      setProblem(`${file.name} didn't upload. Try again.`)
      setStep(null)
      return
    }

    setStep('Checking paper…')
    try {
      onAdded(await addPaper(uploadId, file.name))
    } catch (e) {
      const status = e instanceof ApiError ? e.status : undefined
      if (e instanceof ApiError && status === 400) setProblem(`${file.name} wasn't added. ${e.detail}`)
      else if (status === 409) setProblem(`You already added ${file.name}.`)
      else if (status === 502) setProblem(`We couldn't check ${file.name}, so it wasn't added. Try again.`)
      else setProblem(`Something went wrong. Reload the page to see if ${file.name} was added.`)
    }
    setStep(null)
  }

  return (
    <>
      <div className="page-header">
        <h1>Research papers</h1>
        <button disabled={!!step} onClick={() => input.current?.click()}>
          {step ?? 'Upload PDF'}
        </button>
        <input
          ref={input}
          type="file"
          accept="application/pdf"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            // Cleared so that picking the same file again still counts as a change
            e.target.value = ''
            if (file) upload(file)
          }}
        />
      </div>
      {problem && (
        <p className="error upload-problem" role="alert">
          {problem}
        </p>
      )}
    </>
  )
}

function ResultsDialog({ paper, onClosed }: { paper: Paper; onClosed: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => dialog.current?.showModal(), [])

  return (
    <dialog ref={dialog} className="results" aria-labelledby="results-title" onClose={onClosed}>
      <div className="results-header">
        <h2 id="results-title">{paper.file_name}</h2>
        {/* Closing the dialog itself, rather than just removing it, returns keyboard focus to the paper */}
        <button className="secondary" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </div>
      <Checks paper={paper} />
    </dialog>
  )
}

function Checks({ paper }: { paper: Paper }) {
  const [checks, setChecks] = useState<Check[]>([])
  const [failed, setFailed] = useState(false)
  const { pending, done, failed: failures } = paper.checks

  const load = () => {
    setFailed(false)
    listChecks(paper.id).then(setChecks, () => setFailed(true))
  }
  // The page keeps the paper's counts up to date, so new results are fetched only when there are some
  useEffect(load, [paper.id, pending, done, failures])

  if (failed)
    return (
      <div className="paper-failed" role="alert">
        <p>The results didn't load.</p>
        <button onClick={load}>Try again</button>
      </div>
    )

  return (
    <ul className="checks">
      {checks.map((check) => (
        <li key={check.id}>
          <p className="match">{check.status === 'DONE' ? `${check.match_pct}%` : '–'}</p>
          <div>
            <h3>{check.idea_name}</h3>
            {check.status === 'PENDING' && <p className="muted">Checking…</p>}
            {check.status === 'FAILED' && <p className="error">This wasn't checked. {check.error}</p>}
            {check.direction && <p className="direction">{DIRECTIONS[check.direction]}</p>}
            {check.explanation && <p>{check.explanation}</p>}
            {check.evidence?.map(({ quote, page }) => (
              <blockquote key={quote}>
                <p>{quote}</p>
                <footer>Page {page}</footer>
              </blockquote>
            ))}
          </div>
        </li>
      ))}
    </ul>
  )
}
