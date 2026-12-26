import type { Editor } from '@docx-editor.dev/core'
import '@docx-editor.dev/core/styles/editor.css'
import { packagedFonts } from '@docx-editor.dev/fonts'
import { DocxEditor, useFonts } from '@docx-editor.dev/react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  answerNoteComment,
  getNote,
  openNotesSocket,
  readNote,
  renameNote,
  saveNote,
  type NoteComment,
  type NoteDetails,
} from '../api'
import { apply, listTexts } from './edits'
import { WORD } from './Notes'
import ReadingDot from './ReadingDot'

// How long the user stops typing before the note is saved and the agent reads what's new
const PAUSE_MS = 3_000
const RETRY_MS = 10_000

interface Opened {
  note: NoteDetails
  file: Uint8Array | 'blank'
}

export default function Note() {
  const { id = '' } = useParams()
  const [opened, setOpened] = useState<Opened | null>(null)
  const [failed, setFailed] = useState(false)

  const open = () => {
    let left = false
    setOpened(null)
    setFailed(false)
    load(id).then(
      (found) => !left && setOpened(found),
      () => !left && setFailed(true),
    )
    return () => {
      left = true
    }
  }
  useEffect(open, [id])

  if (failed)
    return (
      <div className="status" role="alert">
        <p>This note didn't load.</p>
        <button onClick={open}>Try again</button>
      </div>
    )
  return opened && <OpenNote key={opened.note.id} {...opened} />
}

async function load(id: string): Promise<Opened> {
  const note = await getNote(id)
  if (!note.url) return { note, file: 'blank' }
  const response = await fetch(note.url)
  if (!response.ok) throw new Error(`S3 answered ${response.status}`)
  return { note, file: new Uint8Array(await response.arrayBuffer()) }
}

function OpenNote({ note, file }: Opened) {
  const fonts = useFonts(packagedFonts())
  const [editor, setEditor] = useState<Editor | null>(null)
  const [texts, setTexts] = useState<string[]>([])
  const [comments, setComments] = useState(note.comments)
  const [saveFailed, setSaveFailed] = useState(false)
  const [problem, setProblem] = useState('')
  const { name, rename } = useName(note, () => setProblem("The new name wasn't saved. Try again."))
  const saving = useSaving(note.id, editor, setSaveFailed)
  const agent = useAgent(note, editor, setComments, setProblem)

  useEffect(() => {
    if (!editor) return
    setTexts(listTexts(editor))
    let pause = 0
    const stop = editor.on('change', () => {
      setTexts(listTexts(editor))
      saving.changed()
      clearTimeout(pause)
      pause = window.setTimeout(() => {
        saving.save()
        agent.read()
      }, PAUSE_MS)
    })
    return () => {
      stop()
      clearTimeout(pause)
    }
  }, [editor])

  // A comment goes away as soon as its paragraph changes
  const shown = comments
    .filter((comment) => [comment.paragraph, ...comment.edits.map((edit) => edit.old_text)].every((t) => texts.includes(t)))
    .sort((a, b) => texts.indexOf(a.paragraph) - texts.indexOf(b.paragraph))

  useEffect(() => {
    if (!editor) return
    const paragraphs = editor.getParagraphs()
    const ranges = shown.map(({ paragraph }) => {
      const { blockId } = paragraphs.find((found) => found.acceptedText === paragraph)!
      return { blockId, start: 0, length: paragraph.length, expectedText: paragraph }
    })
    editor.setHighlights('comments', ranges, { color: 'rgb(29 79 184 / 14%)' })
  }, [editor, shown.map((comment) => comment.id).join(), texts])

  const answer = (comment: NoteComment, status: 'ACCEPTED' | 'DISMISSED') => {
    setProblem('')
    if (status === 'ACCEPTED') {
      agent.skip(comment)
      if (!apply(editor!, comment)) {
        setProblem("This part of the note can't be changed.")
        return
      }
    }
    setComments((current) => current.filter(({ id }) => id !== comment.id))
    answerNoteComment(note.id, comment.id, status).catch(() => {})
  }

  const download = async () => {
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([await editor!.save()], { type: WORD }))
    link.download = `${name.trim() || 'Untitled'}.docx`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
  }

  return (
    <div className="note">
      <div className="note-editor">
        <DocxEditor
          document={file}
          fonts={fonts}
          title={name}
          onTitleChange={rename}
          menu={{
            preset: false,
            // For their keyboard shortcuts, which would otherwise download the note, or open a file over it
            onSave: saving.save,
            onOpen: () => {},
            children: (
              <>
                <DocxEditor.Menu.Format />
                <DocxEditor.Menu.Insert />
              </>
            ),
          }}
          renderTitleBarRight={() => (
            <button className="secondary" disabled={!editor} onClick={download}>
              Download
            </button>
          )}
          // It can't be saved if it didn't open: that would replace the file with an empty one
          onReady={(ready) => !ready.snapshot().openFailure && setEditor(ready)}
        />
        {editor && agent.judging.length > 0 && <ReadingDot editor={editor} reading={agent.judging} />}
      </div>
      <aside className="note-comments" aria-label="Comments">
        {saveFailed && (
          <p className="error" role="alert">
            Your latest changes aren't saved yet.
          </p>
        )}
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
        {!note.agent_available && (
          <p>
            <Link to="/plug-ins">Add your Anthropic key</Link> to get comments as you write.
          </p>
        )}
        <ul>
          {shown.map((comment) => (
            <Comment
              key={comment.id}
              comment={comment}
              onShow={() => {
                const found = editor!.getParagraphs().find((p) => p.acceptedText === comment.paragraph)
                if (found) editor!.scrollToBlock(found.blockId)
              }}
              onAnswer={(status) => answer(comment, status)}
            />
          ))}
        </ul>
      </aside>
    </div>
  )
}

function Comment({
  comment: { comment, edits, passage },
  onShow,
  onAnswer,
}: {
  comment: NoteComment
  onShow: () => void
  onAnswer: (status: 'ACCEPTED' | 'DISMISSED') => void
}) {
  return (
    <li tabIndex={0} onClick={onShow} onKeyDown={(e) => e.key === 'Enter' && e.target === e.currentTarget && onShow()}>
      {comment && <p>{comment}</p>}
      {edits.map((edit) => (
        <blockquote key={edit.old_text}>{edit.new_text || <del>{edit.old_text}</del>}</blockquote>
      ))}
      {passage && <blockquote>{passage}</blockquote>}
      <div className="dialog-actions" onClick={(e) => e.stopPropagation()}>
        {(edits.length > 0 || passage) && <button onClick={() => onAnswer('ACCEPTED')}>Accept</button>}
        <button className="secondary" onClick={() => onAnswer('DISMISSED')}>
          Dismiss
        </button>
      </div>
    </li>
  )
}

/** The name as it's typed. It's saved when the user stops typing or leaves, and an empty one isn't saved. */
function useName(note: NoteDetails, onFail: () => void) {
  const [name, setName] = useState(note.name)
  const unsaved = useRef('')
  const pause = useRef(0)

  const save = () => {
    clearTimeout(pause.current)
    if (unsaved.current) renameNote(note.id, unsaved.current).catch(onFail)
    unsaved.current = ''
  }

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (!unsaved.current) return
      e.preventDefault()
      save()
    }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      save()
    }
  }, [])

  return {
    name,
    rename: (typed: string) => {
      const next = typed.slice(0, 255)
      setName(next)
      unsaved.current = next.trim()
      clearTimeout(pause.current)
      pause.current = window.setTimeout(save, PAUSE_MS)
    },
  }
}

/** Saves one version at a time, so an older one can't replace a newer one, and tries again if it fails. */
function useSaving(id: string, editor: Editor | null, setFailed: (failed: boolean) => void) {
  const unsaved = useRef(false)
  const running = useRef(false)
  // The note as it was when the user left it
  const last = useRef<Promise<ArrayBuffer> | null>(null)

  const save = async () => {
    if (!editor || running.current) return
    running.current = true
    while (unsaved.current) {
      unsaved.current = false
      try {
        await saveNote(id, new Blob([await (last.current ?? editor.save())], { type: WORD }))
        setFailed(false)
      } catch {
        unsaved.current = true
        setFailed(true)
        await wait(RETRY_MS)
      }
    }
    running.current = false
  }

  // Runs before the editor's own cleanup, which closes it
  useLayoutEffect(
    () => () => {
      if (!editor || !(unsaved.current || running.current)) return
      last.current = editor.save()
      save()
    },
    [editor],
  )

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (unsaved.current || running.current) e.preventDefault()
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])

  return {
    save,
    changed: () => {
      unsaved.current = true
    },
  }
}

/** Sends the agent what's new, and gets its comments. */
function useAgent(
  note: NoteDetails,
  editor: Editor | null,
  setComments: (comments: NoteComment[]) => void,
  setProblem: (problem: string) => void,
) {
  // The paragraphs it has judged, or doesn't need to: what was there when the note was opened, and what it wrote itself
  const known = useRef(new Set<string>())
  // The ones it's judging now
  const sent = useRef<string[]>([])
  const [judging, setJudging] = useState<string[]>([])
  const reading = useRef(false)
  const socket = useRef<WebSocket | null>(null)
  const left = useRef(false)

  const setSent = (texts: string[]) => {
    sent.current = texts
    setJudging(texts)
  }

  useEffect(() => {
    if (editor) known.current = new Set(listTexts(editor))
  }, [editor])

  useEffect(() => {
    left.current = false
    return () => {
      left.current = true
      socket.current?.close()
    }
  }, [])

  const refresh = async () => {
    const { comments, agent_reading } = await getNote(note.id)
    if (left.current) return
    setComments(comments)
    reading.current = agent_reading
    if (!agent_reading) setSent([])
  }

  // It only connects when there's something to wait for, so that an open page doesn't keep the backend on
  const connect = async () => {
    if (socket.current) return
    const opened = await openNotesSocket()
    if (left.current) return opened.close()
    socket.current = opened
    opened.onmessage = ({ data }) => {
      const message: { note_id: string; problem: string | null } = JSON.parse(data)
      if (message.note_id !== note.id) return
      setProblem(message.problem ? `The agent couldn't read your changes. ${message.problem}` : '')
      // Sent again with the next change
      if (message.problem) for (const text of sent.current) known.current.delete(text)
      setSent([])
      refresh().catch(() => {})
    }
    opened.onclose = () => {
      socket.current = null
      if (reading.current) catchUp()
    }
  }

  /** The connection was lost while the agent was reading, so its message may have been too. */
  const catchUp = async () => {
    while (reading.current && !socket.current && !left.current) {
      await connect().catch(() => {})
      await refresh().catch(() => {})
      if (!socket.current) await wait(RETRY_MS)
    }
  }

  const read = async () => {
    if (!editor || !note.agent_available) return
    const texts = listTexts(editor)
    const fresh = texts.flatMap((text, i) => (text.trim() && !known.current.has(text) ? [i] : []))
    const added = fresh.map((i) => texts[i])
    for (const text of added) known.current.add(text)
    if (added.length) setSent([...sent.current, ...added])
    try {
      if (added.length) await connect().catch(() => {})
      if (added.length) reading.current = true
      await readNote(note.id, texts, fresh)
      if (!socket.current) catchUp()
    } catch {
      for (const text of added) known.current.delete(text)
      setSent(sent.current.filter((text) => !added.includes(text)))
      setProblem("The agent couldn't read your changes.")
    }
  }

  return {
    read,
    judging,
    /** Don't judge what the agent wrote itself */
    skip: ({ edits, passage }: NoteComment) => {
      for (const { new_text } of edits) known.current.add(new_text)
      for (const text of passage?.split('\n') ?? []) known.current.add(text)
    },
  }
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
