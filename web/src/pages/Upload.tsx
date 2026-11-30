import { useCallback, useEffect, useRef, useState, type ChangeEvent, type DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type Run, type RunEvent, type RunStatus } from '../api'
import { AppHeader } from '../components/AppHeader'

const POLL_MS = 2500
const STEPS: { status: RunStatus; label: string; hint: string }[] = [
  { status: 'parsing', label: 'Parsing', hint: 'Reading documents' },
  { status: 'classifying', label: 'Classifying', hint: 'Labelling and matching trades' },
  { status: 'enriching', label: 'Enriching', hint: 'Prices, earnings, news' },
  { status: 'writing_profile', label: 'Writing profile', hint: 'Summarising your style' },
]

function stepState(run: Run | null, index: number): 'done' | 'active' | 'pending' {
  if (!run) return 'pending'
  if (run.status === 'succeeded') return 'done'
  const current = STEPS.findIndex((s) => s.status === run.status)
  if (current === -1) return 'pending'
  return index < current ? 'done' : index === current ? 'active' : 'pending'
}

export function Upload() {
  const navigate = useNavigate()
  const [files, setFiles] = useState<File[]>([])
  const [run, setRun] = useState<Run | null>(null)
  const [events, setEvents] = useState<RunEvent[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lastEvent = useRef(0)
  const inputRef = useRef<HTMLInputElement>(null)

  // Resume showing progress if a run is already going.
  useEffect(() => {
    api
      .activeRun()
      .then(({ run: active }) => active && setRun(active))
      .catch(() => undefined)
  }, [])

  const poll = useCallback(
    async (runId: string) => {
      const result = await api.run(runId, lastEvent.current)
      if (result.events.length) {
        lastEvent.current = result.events[result.events.length - 1].id
        setEvents((previous) => [...previous, ...result.events])
      }
      setRun(result.run)
      if (result.run.status === 'succeeded') navigate('/', { replace: true })
    },
    [navigate],
  )

  const runId = run?.id
  const runStatus = run?.status

  useEffect(() => {
    if (!runId || runStatus === 'succeeded' || runStatus === 'failed') return
    let stopped = false
    const tick = async () => {
      try {
        await poll(runId)
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Lost contact with the server.')
      }
      if (!stopped) timer = window.setTimeout(() => void tick(), POLL_MS)
    }
    let timer = window.setTimeout(() => void tick(), 0)
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [runId, runStatus, poll])

  const addFiles = (list: FileList | null) => {
    if (!list) return
    const accepted = Array.from(list).filter((f) => /\.(csv|pdf)$/i.test(f.name))
    setFiles((previous) => [...previous, ...accepted.filter((f) => !previous.some((p) => p.name === f.name))])
  }

  const onDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault()
    addFiles(event.dataTransfer.files)
  }

  const start = async () => {
    setBusy(true)
    setError('')
    try {
      const ids = await Promise.all(files.map((file) => api.uploadDocument(file)))
      const { run: created } = await api.startRun(ids)
      lastEvent.current = 0
      setEvents([])
      setRun(created)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setBusy(false)
    }
  }

  const running = run !== null && run.status !== 'failed'
  const progressFor = (status: RunStatus) => events.filter((e) => e.status === status).length

  return (
    <div className="app">
      <AppHeader />
      <main className="page">
        <div className="page-title">
          <h1>Build your investor profile</h1>
          <p className="muted">
            Upload account statements or activity exports. Jimmy reads every trade, looks at what was happening around
            it, and writes your profile.
          </p>
        </div>

        <div className="upload-layout">
          <section className="panel">
            <h2>Documents</h2>
            {!running && (
              <label
                className="dropzone"
                onDragOver={(e) => e.preventDefault()}
                onDrop={onDrop}
                htmlFor="file-input"
              >
                <span className="strong">Drop PDFs or CSVs here</span>
                <span className="muted small">Robinhood statements and activity exports</span>
                <input
                  id="file-input"
                  ref={inputRef}
                  type="file"
                  accept=".csv,.pdf"
                  multiple
                  hidden
                  onChange={(e: ChangeEvent<HTMLInputElement>) => {
                    addFiles(e.target.files)
                    e.target.value = ''
                  }}
                />
              </label>
            )}
            {files.length > 0 && (
              <ul className="file-list">
                {files.map((file) => (
                  <li key={file.name}>
                    <span className={`file-tag ${file.name.toLowerCase().endsWith('.pdf') ? 'pdf' : 'csv'}`}>
                      {file.name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'CSV'}
                    </span>
                    <span className="grow">{file.name}</span>
                    {running && <span className="ok small">Uploaded</span>}
                  </li>
                ))}
              </ul>
            )}
            <p className="muted small">Account numbers are removed when we read your files.</p>
            {!running && (
              <button type="button" disabled={busy || files.length === 0} onClick={() => void start()}>
                {busy ? 'Uploading…' : 'Upload and build profile'}
              </button>
            )}
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>{running ? 'Generating your profile' : 'Progress'}</h2>
              {run && <span className="mono muted small">status: {run.status}</span>}
            </div>

            <ol className="steps" aria-label="Run status">
              {STEPS.map((step, index) => {
                const state = stepState(run, index)
                const pct = state === 'done' ? 100 : state === 'active' ? Math.min(90, 15 + progressFor(step.status) * 15) : 0
                return (
                  <li key={step.status} className={`step ${state}`}>
                    <div className="bar">
                      <div className="fill" style={{ width: `${pct}%` }} />
                    </div>
                    <div className="step-label">
                      {state === 'done' ? '✓ ' : ''}
                      {step.label}
                    </div>
                    <div className="muted small">{step.hint}</div>
                  </li>
                )
              })}
            </ol>

            <h3 className="label">Live activity</h3>
            <ul className="activity" aria-live="polite">
              {events.length === 0 && <li className="muted">{running ? 'Waiting for a worker…' : 'Waiting for documents…'}</li>}
              {[...events].reverse().map((event) => (
                <li key={event.id}>
                  <span className="muted">{event.status}</span>
                  <span>{event.message}</span>
                </li>
              ))}
            </ul>

            {run?.status === 'failed' && (
              <p className="error">Something went wrong while building your profile. Upload your documents again to retry.</p>
            )}
            {error && <p className="error">{error}</p>}
          </section>
        </div>
      </main>
    </div>
  )
}
