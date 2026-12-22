import { useEffect, useRef, useState } from 'react'
import {
  addPaper,
  ApiError,
  listChecks,
  listEmailAccounts,
  listPapers,
  scanEmail,
  uploadPaper,
  type Check,
  type CheckResults,
  type Direction,
  type EmailAccount,
  type Paper,
} from './api'
import { TRAIT_NAMES } from './portfolios/traits'

const MAX_BYTES = 25 * 1024 * 1024
// The longest name a tile shows. The results window shows all of it.
const MAX_NAME = 50
// How often to look for new results while papers are being checked, or email is being scanned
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
              {paper.portfolios.map((name) => (
                <span key={name} className="paper-portfolio">
                  Fits {name}
                </span>
              ))}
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

/** Scans the user's email now, instead of waiting for its schedule. Hidden until they connect an account in Plug-ins. */
function ScanEmail({ onProblem, onProgress }: { onProblem: (problem: string) => void; onProgress: () => void }) {
  const [accounts, setAccounts] = useState<EmailAccount[]>([])
  const [starting, setStarting] = useState(false)
  const scanning = accounts.some((account) => account.scan_status === 'RUNNING')

  useEffect(() => {
    listEmailAccounts().then(setAccounts, () => {})
  }, [])

  useEffect(() => {
    if (!scanning) return
    const timer = setInterval(async () => {
      const current = await listEmailAccounts().catch(() => null)
      if (!current) return
      setAccounts(current)
      onProgress()
      const isDone = !current.some((account) => account.scan_status === 'RUNNING')
      const failed = current.filter((account) => account.scan_status === 'FAILED').map((account) => account.email)
      if (isDone && failed.length) onProblem(`We couldn't finish scanning ${failed.join(', ')}. Try again.`)
    }, REFRESH_MS)
    return () => clearInterval(timer)
  }, [scanning])

  const scan = async () => {
    onProblem('')
    setStarting(true)
    try {
      await scanEmail()
      setAccounts(await listEmailAccounts())
    } catch (e) {
      onProblem(e instanceof ApiError && e.status === 409 ? String(e.detail) : "The scan didn't start. Try again.")
    }
    setStarting(false)
  }

  if (!accounts.length) return null
  return (
    <button className="secondary" disabled={starting || scanning} onClick={scan}>
      {starting || scanning ? 'Scanning email…' : 'Scan email'}
    </button>
  )
}

interface UploadProps {
  onProblem: (problem: string) => void
  onAdded: (paper: Paper) => void
}

/** Picking a file uploads it straight away. */
function Upload({ onProblem, onAdded }: UploadProps) {
  const input = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState<'Uploading…' | 'Checking paper…' | null>(null)

  const upload = async (file: File) => {
    onProblem('')
    if (file.type !== 'application/pdf') return onProblem(`${file.name} isn't a PDF.`)
    if (file.size > MAX_BYTES) return onProblem(`${file.name} is larger than 25 MB.`)

    setStep('Uploading…')
    let uploadId
    try {
      uploadId = await uploadPaper(file)
    } catch {
      onProblem(`${file.name} didn't upload. Try again.`)
      setStep(null)
      return
    }

    setStep('Checking paper…')
    try {
      onAdded(await addPaper(uploadId, file.name))
    } catch (e) {
      const status = e instanceof ApiError ? e.status : undefined
      if (e instanceof ApiError && status === 400) onProblem(`${file.name} wasn't added. ${e.detail}`)
      else if (status === 409) onProblem(`You already added ${file.name}.`)
      else if (status === 502) onProblem(`We couldn't check ${file.name}, so it wasn't added. Try again.`)
      else onProblem(`Something went wrong. Reload the page to see if ${file.name} was added.`)
    }
    setStep(null)
  }

  return (
    <>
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
  const [results, setResults] = useState<CheckResults>({ portfolios: [], ideas: [] })
  const [failed, setFailed] = useState(false)
  const { pending, done, failed: failures } = paper.checks

  const load = () => {
    setFailed(false)
    listChecks(paper.id).then(setResults, () => setFailed(true))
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
}

function Result({ name, percent, label, status, explanation, evidence, error }: ResultProps) {
  return (
    <li>
      <p className="match">{status === 'DONE' ? `${percent}%` : '–'}</p>
      <div>
        <h4>{name}</h4>
        {status === 'PENDING' && <p className="muted">Checking…</p>}
        {status === 'FAILED' && <p className="error">This wasn't checked. {error}</p>}
        {label && <p className="direction">{label}</p>}
        {explanation && <p>{explanation}</p>}
        {evidence?.map(({ quote, page }) => (
          <blockquote key={quote}>
            <p>{quote}</p>
            <footer>Page {page}</footer>
          </blockquote>
        ))}
      </div>
    </li>
  )
}
