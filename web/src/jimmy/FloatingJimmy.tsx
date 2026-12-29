import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { listChats, type ChatQuestion, type ChatSummary } from '../api'
import { Answer } from './Answer'
import { Ask } from './Jimmy'
import { useChat } from './useChat'

// The J's size, and how far it stays from the edges, as in index.css
const SIZE = 56
const EDGE = 16
// A press that moves less than this is a click
const DRAG_PX = 5

const within = (value: number) => Math.min(Math.max(value, 0), 1)

/** A J that floats over the page and can be dragged anywhere. Clicking it opens a small chat with Jimmy. */
export function FloatingJimmy({ hidden }: { hidden: boolean }) {
  // From 0 at the top left to 1 at the bottom right, so that it stays on the page when the window changes size
  const [place, setPlace] = useState({ x: 1, y: 1 })
  const [open, setOpen] = useState(false)
  const [chatId, setChatId] = useState<string>()
  // Where the J was pressed, and whether it has moved since
  const press = useRef<{ x: number; y: number; left: number; top: number } | null>(null)
  const dragged = useRef(false)

  if (hidden) return null

  const pressed = (event: PointerEvent<HTMLButtonElement>) => {
    const { left, top } = event.currentTarget.getBoundingClientRect()
    event.currentTarget.setPointerCapture(event.pointerId)
    press.current = { x: event.clientX, y: event.clientY, left, top }
    dragged.current = false
  }

  const moved = ({ clientX, clientY }: PointerEvent) => {
    if (!press.current) return
    const { x, y, left, top } = press.current
    if (Math.hypot(clientX - x, clientY - y) >= DRAG_PX) dragged.current = true
    if (!dragged.current) return
    const { clientWidth, clientHeight } = document.documentElement
    setPlace({
      x: within((left + clientX - x - EDGE) / (clientWidth - SIZE - 2 * EDGE)),
      y: within((top + clientY - y - EDGE) / (clientHeight - SIZE - 2 * EDGE)),
    })
  }

  const released = () => (press.current = null)

  const clicked = () => {
    // Letting go after dragging counts as a click too
    if (!dragged.current) setOpen(!open)
    dragged.current = false
  }

  return (
    <div className="floating-jimmy" style={{ '--x': place.x, '--y': place.y } as CSSProperties}>
      <button
        className="floating-j"
        aria-label="Talk to Jimmy"
        aria-expanded={open}
        onPointerDown={pressed}
        onPointerMove={moved}
        onPointerUp={released}
        onPointerCancel={released}
        onClick={clicked}
      >
        <img src="/mark.svg" alt="" draggable={false} />
      </button>
      {open && <SmallChat side={place.y > 0.5 ? 'above' : 'below'} chatId={chatId} onPick={setChatId} />}
    </div>
  )
}

interface SmallChatProps {
  /** Which side of the J it opens on */
  side: 'above' | 'below'
  /** undefined for a new chat */
  chatId: string | undefined
  onPick: (chatId: string | undefined) => void
}

/** Shows only Jimmy's latest message */
function SmallChat({ side, chatId, onPick }: SmallChatProps) {
  const { chat, failed, openId, load, add, liveFor } = useChat(chatId)
  const [chats, setChats] = useState<ChatSummary[]>([])
  const [listFailed, setListFailed] = useState(false)
  const latest = chat?.questions.at(-1)

  const loadChats = () => {
    setListFailed(false)
    listChats().then(setChats, () => setListFailed(true))
  }
  useEffect(loadChats, [])

  const asked = (id: string, question: ChatQuestion) => {
    loadChats()
    if (openId.current !== chatId) return
    add(id, question)
    onPick(id)
  }

  return (
    <section className={`floating-chat ${side}`} aria-label="Chat with Jimmy">
      <select aria-label="Chat" value={chatId ?? ''} onChange={(e) => onPick(e.target.value || undefined)}>
        <option value="">New chat</option>
        {/* A chat that was just started isn't in the list yet */}
        {chatId && !chats.some(({ id }) => id === chatId) && (
          <option value={chatId}>{chat?.questions[0]?.question ?? 'This chat'}</option>
        )}
        {chats.map(({ id, name }) => (
          <option key={id} value={id}>
            {name}
          </option>
        ))}
      </select>
      {listFailed && (
        <div role="alert">
          <p>Your chats didn't load.</p>
          <button onClick={loadChats}>Try again</button>
        </div>
      )}
      {failed && !chat && (
        <div role="alert">
          <p>{failed === 'missing' ? "This chat doesn't exist." : "This chat didn't load."}</p>
          {failed === 'not loaded' && <button onClick={load}>Try again</button>}
        </div>
      )}
      {latest && (
        <div className="floating-message" key={latest.id}>
          <Answer question={latest} live={liveFor(latest)} />
        </div>
      )}
      <Ask key={chatId ?? 'new'} chatId={chatId} disabled={!!chatId && !chat} onAsked={asked} />
    </section>
  )
}
