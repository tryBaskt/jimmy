import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from 'react'
import { listPlugins, removeKey, saveKey, type Plugin } from './api'

// Checks for the providers whose key format we know, to catch a key pasted into the wrong window.
// A plug-in that isn't here works without one.
const KEY_FORMATS: Record<string, { isKey: (key: string) => boolean; hint: string }> = {
  anthropic: { isKey: (key) => key.startsWith('sk-ant-'), hint: 'Anthropic keys start with sk-ant-.' },
  openai: {
    isKey: (key) => key.startsWith('sk-') && !key.startsWith('sk-ant-'),
    hint: 'OpenAI keys start with sk-, but not sk-ant-.',
  },
  bigdata: { isKey: (key) => !key.startsWith('sk-'), hint: 'Copy the whole key from your Bigdata.com account.' },
}

export function PlugIns() {
  const [plugins, setPlugins] = useState<Plugin[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState<Plugin | null>(null)

  const load = () => {
    setFailed(false)
    listPlugins().then(setPlugins, () => setFailed(true))
  }
  useEffect(load, [])

  const setEnding = (id: string, ending: string | null) =>
    setPlugins((current) => current && current.map((p) => (p.id === id ? { ...p, key_last4: ending } : p)))

  return (
    <>
      <h1>Plug-ins</h1>
      {!plugins && !failed && (
        <p className="status" role="status">
          Loading your plug-ins. This can take a minute if Jimmy hasn't been used for a while.
        </p>
      )}
      {failed && (
        <div className="status" role="alert">
          <p>Your plug-ins didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      <ul className="tiles">
        {plugins?.map((plugin) => (
          <li key={plugin.id}>
            <button className="tile" onClick={() => setOpen(plugin)}>
              <Logo plugin={plugin} />
              <span className="tile-text">
                <span className="tile-name">{plugin.name}</span>
                <span className="tile-offers">{plugin.description}</span>
                {plugin.key_last4 ? (
                  <span className="tile-added">
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                      <path d="M3 8.5l3.2 3.2L13 4.8" />
                    </svg>
                    Key added, ends in {plugin.key_last4}
                  </span>
                ) : (
                  <span className="tile-action">Add key</span>
                )}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <KeyDialog plugin={open} onChange={(ending) => setEnding(open.id, ending)} onClosed={() => setOpen(null)} />
      )}
    </>
  )
}

function Logo({ plugin }: { plugin: Plugin }) {
  return (
    <span className="logo" style={{ background: plugin.background_color }}>
      <img src={`/logos/${plugin.logo_file}`} alt="" />
    </span>
  )
}

interface DialogProps {
  plugin: Plugin
  onChange: (ending: string | null) => void
  onClosed: () => void
}

function KeyDialog({ plugin, onChange, onClosed }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [key, setKey] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const ending = plugin.key_last4

  useEffect(() => {
    dialog.current?.showModal()
    input.current?.focus()
  }, [])

  // Closing the dialog itself, rather than just removing it, returns keyboard focus to the tile
  const close = () => dialog.current?.close()

  const save = async (request: Promise<void>, newEnding: string | null, problem: string) => {
    setSaving(true)
    setError('')
    try {
      await request
      onChange(newEnding)
      close()
    } catch {
      setError(problem)
      setSaving(false)
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const trimmed = key.trim()
    const format = KEY_FORMATS[plugin.id]
    if (trimmed.length < 20 || /\s/.test(trimmed) || (format && !format.isKey(trimmed))) {
      setError(`That doesn't look like a full ${plugin.name} key. ${format?.hint ?? ''}`)
      return
    }
    save(saveKey(plugin.id, trimmed), trimmed.slice(-4), "Your key wasn't saved. Try again.")
  }

  const closeOnBackdrop = (event: MouseEvent) => {
    if (event.target === dialog.current) close()
  }

  return (
    <dialog ref={dialog} aria-labelledby="key-title" onClose={onClosed} onMouseDown={closeOnBackdrop}>
      <form onSubmit={submit} noValidate>
        <Logo plugin={plugin} />
        <h2 id="key-title">{ending ? `Your ${plugin.name} key` : `Add your ${plugin.name} key`}</h2>
        <p>
          {ending ? `The current key ends in ${ending}. Paste a new one to replace it.` : 'Paste a key from your account.'}{' '}
          <a href={plugin.key_url} target="_blank" rel="noreferrer">
            Get a key from {plugin.name}
          </a>
        </p>
        <label htmlFor="key-input">{ending ? 'New API key' : 'API key'}</label>
        <input
          ref={input}
          id="key-input"
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={key}
          onChange={(e) => {
            setKey(e.target.value)
            setError('')
          }}
          aria-invalid={!!error}
          aria-describedby={error ? 'key-error' : undefined}
        />
        {error && (
          <p className="error" id="key-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button disabled={saving || !key.trim()}>{saving ? 'Saving…' : ending ? 'Replace key' : 'Add key'}</button>
          <button type="button" className="secondary" onClick={close}>
            Cancel
          </button>
          {ending && (
            <button
              type="button"
              className="remove"
              disabled={saving}
              onClick={() => save(removeKey(plugin.id), null, "The plug-in wasn't removed. Try again.")}
            >
              Remove plug-in
            </button>
          )}
        </div>
      </form>
    </dialog>
  )
}
