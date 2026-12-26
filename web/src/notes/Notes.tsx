import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { createNote, listNotes, saveNote, type NoteSummary } from '../api'

export const WORD = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

export function Notes() {
  const [notes, setNotes] = useState<NoteSummary[]>([])
  const [failed, setFailed] = useState(false)
  const [creating, setCreating] = useState(false)
  const [problem, setProblem] = useState('')
  const picker = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()

  const load = () => {
    setFailed(false)
    listNotes().then(setNotes, () => setFailed(true))
  }
  useEffect(load, [])

  const create = async (file?: File) => {
    setCreating(true)
    setProblem('')
    try {
      const { id } = await createNote(file?.name.replace(/\.docx$/i, '').trim().slice(0, 255) || 'Untitled')
      if (file) await saveNote(id, new Blob([file], { type: WORD }))
      navigate(`/notes/${id}`)
    } catch {
      setProblem(file ? `${file.name} wasn't imported. Try again.` : "The note wasn't created. Try again.")
      setCreating(false)
    }
  }

  return (
    <>
      <div className="page-header">
        <h1>Notes</h1>
        <div className="page-actions">
          <input
            ref={picker}
            type="file"
            accept=".docx"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) create(file)
            }}
          />
          <button className="secondary" disabled={creating} onClick={() => picker.current?.click()}>
            Import Word file
          </button>
          <button disabled={creating} onClick={() => create()}>
            New note
          </button>
        </div>
      </div>
      {problem && (
        <p className="error page-problem" role="alert">
          {problem}
        </p>
      )}
      {failed && (
        <div className="status" role="alert">
          <p>Your notes didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      <ul className="papers">
        {notes.map((note) => (
          <li key={note.id}>
            <button className="paper" onClick={() => navigate(`/notes/${note.id}`)}>
              <span className="paper-name">{note.name}</span>
              <span className="paper-date">
                {new Date(note.updated_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </>
  )
}
