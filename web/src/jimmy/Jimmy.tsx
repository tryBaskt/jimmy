import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Link, NavLink, useNavigate, useParams } from 'react-router-dom'
import {
  ApiError,
  askJimmy,
  deleteChat,
  listChats,
  type ChatQuestion,
  type ChatSummary,
} from '../api'
import { Answer } from './Answer'
import { useChat } from './useChat'

/** Jimmy's page. Without an ID in the address, it's a new chat. */
export function Jimmy() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [chats, setChats] = useState<ChatSummary[]>([])
  const [listFailed, setListFailed] = useState(false)
  const { chat, failed, openId, load, add, liveFor } = useChat(id)
  const [deleting, setDeleting] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const lastQuestion = useRef<HTMLLIElement>(null)

  const loadChats = () => {
    setListFailed(false)
    listChats().then(setChats, () => setListFailed(true))
  }
  useEffect(loadChats, [])

  useEffect(() => setDeleteFailed(false), [id])

  // Shows the latest question at the top when it's asked. It stays there while its answer is written below it.
  useEffect(() => {
    lastQuestion.current?.scrollIntoView()
  }, [chat?.id, chat?.questions.length])

  const asked = (chatId: string, question: ChatQuestion) => {
    loadChats()
    if (openId.current !== id) return
    add(chatId, question)
    if (!id) navigate(`/chats/${chatId}`)
  }

  const remove = async () => {
    setDeleting(true)
    setDeleteFailed(false)
    try {
      await deleteChat(id!)
      setChats((current) => current.filter((other) => other.id !== id))
      if (openId.current === id) navigate('/')
    } catch {
      if (openId.current === id) setDeleteFailed(true)
    }
    setDeleting(false)
  }

  return (
    <div className="jimmy">
      <aside className="chats" aria-label="Chats">
        <Link className="button" to="/">
          New chat
        </Link>
        {listFailed && (
          <div role="alert">
            <p>Your chats didn't load.</p>
            <button onClick={loadChats}>Try again</button>
          </div>
        )}
        <ul>
          {chats.map(({ id, name }) => (
            <li key={id}>
              <NavLink to={`/chats/${id}`}>{name}</NavLink>
            </li>
          ))}
        </ul>
      </aside>
      <section className="chat">
        <div className="page-header">
          <h1>Jimmy</h1>
          <div className="page-actions">
            {chat && (
              <button className="secondary" disabled={deleting} onClick={remove}>
                Delete chat
              </button>
            )}
            <Link className="button secondary" to="/what-jimmy-knows">
              What Jimmy knows
            </Link>
          </div>
        </div>
        {deleteFailed && (
          <p className="error page-problem" role="alert">
            This chat wasn't deleted. Try again.
          </p>
        )}
        <div className="messages">
          {failed && !chat && (
            <div className="status" role="alert">
              <p>{failed === 'missing' ? "This chat doesn't exist." : "This chat didn't load."}</p>
              {failed === 'not loaded' && <button onClick={load}>Try again</button>}
            </div>
          )}
          <ol>
            {chat?.questions.map((question, i) => (
              <li key={question.id} ref={i === chat.questions.length - 1 ? lastQuestion : undefined}>
                <p className="question">{question.question}</p>
                <Answer question={question} live={liveFor(question)} />
              </li>
            ))}
          </ol>
        </div>
        {/* A key for each chat, so that what's typed in one doesn't show in another */}
        <Ask key={id ?? 'new'} chatId={id} disabled={!!id && !chat} onAsked={asked} />
      </section>
    </div>
  )
}

interface AskProps {
  /** undefined for a new chat */
  chatId: string | undefined
  disabled: boolean
  onAsked: (chatId: string, question: ChatQuestion) => void
}

export function Ask({ chatId, disabled, onAsked }: AskProps) {
  const [text, setText] = useState('')
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<'no key' | 'not sent' | null>(null)
  const question = text.trim()

  const ask = async (event: FormEvent) => {
    event.preventDefault()
    setAsking(true)
    setProblem(null)
    try {
      const { chat_id, question_id } = await askJimmy(question, chatId)
      setText('')
      onAsked(chat_id, { id: question_id, question, status: 'PENDING', steps: [], seconds: null, answer: null, sources: [], problem: null })
    } catch (e) {
      setProblem(e instanceof ApiError && e.status === 409 ? 'no key' : 'not sent')
    }
    setAsking(false)
  }

  // Enter asks, and Shift and Enter starts a new line. While composing, such as in Japanese, Enter picks a word.
  const pressed = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.currentTarget.form!.requestSubmit()
  }

  return (
    <form className="ask" onSubmit={(e) => (question && !asking && !disabled ? ask(e) : e.preventDefault())}>
      {problem && (
        <p className="error" role="alert">
          {problem === 'no key' ? (
            <>
              Jimmy needs an Anthropic or OpenAI key. Add one in <Link to="/plug-ins">Plug-ins</Link>.
            </>
          ) : (
            "Your question wasn't sent. Try again."
          )}
        </p>
      )}
      <textarea
        rows={1}
        maxLength={10_000}
        placeholder="Ask Jimmy"
        aria-label="Ask Jimmy"
        autoFocus
        readOnly={asking}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={pressed}
      />
      <button disabled={asking || disabled || !question}>Ask</button>
    </form>
  )
}
