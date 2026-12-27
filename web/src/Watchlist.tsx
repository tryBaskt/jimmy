import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { addIdea, ApiError, listIdeas, listModels, removeIdea, type Idea, type LlmAccess, type Model } from './api'

export function Watchlist() {
  const [ideas, setIdeas] = useState<Idea[]>([])
  // Loads on its own, so the page doesn't wait for the providers. null while checking.
  const [access, setAccess] = useState<LlmAccess | 'failed' | null>(null)
  const [failed, setFailed] = useState(false)
  const [adding, setAdding] = useState(false)
  // The idea just added, whose name writes itself out
  const [newId, setNewId] = useState<string | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [removeFailed, setRemoveFailed] = useState<string | null>(null)

  const load = () => {
    setFailed(false)
    listIdeas().then(setIdeas, () => setFailed(true))
  }
  const loadModels = () => {
    setAccess(null)
    listModels().then(setAccess, () => setAccess('failed'))
  }
  useEffect(() => {
    load()
    loadModels()
  }, [])

  // Jimmy's sources link to an idea with its ID after the #
  const { hash } = useLocation()
  useEffect(() => {
    document.getElementById(hash.slice(1))?.scrollIntoView()
  }, [hash, ideas.length > 0])

  const models = access && access !== 'failed' ? access.models : []

  const remove = async (id: string) => {
    setRemoving(id)
    setRemoveFailed(null)
    try {
      await removeIdea(id)
      setIdeas((current) => current.filter((idea) => idea.id !== id))
    } catch {
      setRemoveFailed(id)
    }
    setRemoving(null)
  }

  return (
    <>
      <div className="page-header">
        <h1>Watchlist</h1>
        <AddButton access={access} onAdd={() => setAdding(true)} onCheckAgain={loadModels} />
      </div>
      {failed && (
        <div className="status" role="alert">
          <p>Your watchlist didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      <ul className="watchlist">
        {ideas.map((idea) => (
          <li key={idea.id} id={idea.id}>
            <div className="idea-header">
              <h2>{idea.id === newId ? <WrittenOut text={idea.name} /> : idea.name}</h2>
              <button
                className="remove"
                aria-label={`Remove ${idea.name}`}
                disabled={removing === idea.id}
                onClick={() => remove(idea.id)}
              >
                Remove
              </button>
            </div>
            <p>{idea.description}</p>
            <dl>
              {idea.counts && <Detail label="Counts" value={idea.counts} />}
              {idea.does_not_count && <Detail label="Doesn't count" value={idea.does_not_count} />}
              <Detail
                label="Model"
                value={access ? (models.find((model) => model.id === idea.llm_model)?.name ?? idea.llm_model) : '…'}
              />
            </dl>
            {removeFailed === idea.id && (
              <p className="error" role="alert">
                This wasn't removed. Try again.
              </p>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <AddDialog
          models={models}
          onAdded={(idea) => {
            setNewId(idea.id)
            setIdeas((current) => [idea, ...current])
          }}
          onClosed={() => setAdding(false)}
        />
      )}
    </>
  )
}

interface AddButtonProps {
  access: LlmAccess | 'failed' | null
  onAdd: () => void
  onCheckAgain: () => void
}

/** Adding needs a working LLM key, so without one this leads to Plug-ins instead. */
function AddButton({ access, onAdd, onCheckAgain }: AddButtonProps) {
  if (!access) return <button disabled>Add</button>
  if (access !== 'failed' && access.models.length) return <button onClick={onAdd}>Add</button>
  if (access === 'failed' || access.unavailable.length) return <button onClick={onCheckAgain}>Check LLM keys again</button>
  return (
    <Link className="button" to="/plug-ins">
      {access.rejected.length ? 'Saved Keys are Invalid' : 'Add LLM keys'}
    </Link>
  )
}

/** Shows text one letter at a time, as if it's being written. */
function WrittenOut({ text }: { text: string }) {
  const [length, setLength] = useState(() => (matchMedia('(prefers-reduced-motion: reduce)').matches ? text.length : 0))

  useEffect(() => {
    if (length >= text.length) return
    const timer = setTimeout(() => setLength(length + 1), 60)
    return () => clearTimeout(timer)
  }, [length, text])

  return (
    <>
      <span className="visually-hidden">{text}</span>
      <span aria-hidden="true" className={length < text.length ? 'writing' : undefined}>
        {text.slice(0, length)}
      </span>
    </>
  )
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

interface DialogProps {
  models: Model[]
  onAdded: (idea: Idea) => void
  onClosed: () => void
}

function AddDialog({ models, onAdded, onClosed }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [description, setDescription] = useState('')
  const [counts, setCounts] = useState('')
  const [doesNotCount, setDoesNotCount] = useState('')
  const [model, setModel] = useState('')
  // Why the idea was refused
  const [refusal, setRefusal] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => dialog.current?.showModal(), [])

  // Closing the dialog itself, rather than just removing it, returns keyboard focus to the Add button
  const close = () => dialog.current?.close()

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setRefusal('')
    setProblem('')
    try {
      onAdded(
        await addIdea({
          description: description.trim(),
          counts: counts.trim() || null,
          does_not_count: doesNotCount.trim() || null,
          llm_model: model,
        }),
      )
      close()
    } catch (e) {
      const status = e instanceof ApiError ? e.status : undefined
      if (e instanceof ApiError && status === 400) setRefusal(String(e.detail))
      else if (status === 409) setProblem("Your keys can't use this model right now. Choose another one.")
      else if (status === 502) setProblem("We couldn't check your idea, so it wasn't added. Try again.")
      else setProblem('Something went wrong. Reload the page to see if your idea was added.')
      setBusy(false)
    }
  }

  const providers = [...new Set(models.map((m) => m.provider))]

  return (
    <dialog ref={dialog} className="wide" aria-labelledby="add-title" onClose={onClosed}>
      <form onSubmit={submit}>
        <h2 id="add-title">Add to your watchlist</h2>
        <label htmlFor="description">Idea</label>
        <textarea
          id="description"
          rows={3}
          maxLength={2000}
          autoFocus
          value={description}
          onChange={(e) => {
            setDescription(e.target.value)
            setRefusal('')
          }}
          aria-invalid={!!refusal}
          aria-describedby={refusal ? 'refusal' : undefined}
        />
        {refusal && (
          <p className="error" id="refusal" role="alert">
            {refusal}
          </p>
        )}
        <label htmlFor="counts">
          What counts <span className="optional">(optional)</span>
        </label>
        <textarea id="counts" rows={2} maxLength={1000} value={counts} onChange={(e) => setCounts(e.target.value)} />
        <label htmlFor="does-not-count">
          What doesn't count <span className="optional">(optional)</span>
        </label>
        <textarea
          id="does-not-count"
          rows={2}
          maxLength={1000}
          value={doesNotCount}
          onChange={(e) => setDoesNotCount(e.target.value)}
        />
        <label htmlFor="model">Model that checks research for this</label>
        <select id="model" value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="" disabled>
            Choose a model
          </option>
          {providers.map((provider) => (
            <optgroup key={provider} label={provider}>
              {models
                .filter((m) => m.provider === provider)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
        <div className="dialog-actions">
          <button disabled={busy || !description.trim() || !model}>{busy ? 'Checking idea…' : 'Add'}</button>
          <button type="button" className="secondary" onClick={close}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
