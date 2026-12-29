import { useEffect, useRef, useState } from 'react'
import { ApiError, getChat, openSocket, type ChatDetails, type ChatQuestion, type LiveAnswer } from '../api'

// How often to look for an answer, in case the socket missed it
const REFRESH_MS = 15_000

/** One of the user's chats, kept up to date while Jimmy answers. Without an ID, it's a new one. */
export function useChat(id: string | undefined) {
  const [loaded, setLoaded] = useState<ChatDetails | null>(null)
  // The answer being written now
  const [live, setLive] = useState<(LiveAnswer & { question_id: string }) | null>(null)
  const [failed, setFailed] = useState<'missing' | 'not loaded' | null>(null)
  // The chat that's open now, for requests that finish after the user has gone to another one
  const openId = useRef(id)
  openId.current = id

  const chat = loaded?.id === id ? loaded : null
  const waiting = !!chat?.questions.some((question) => question.status === 'PENDING')

  const load = async () => {
    if (!id) return
    setFailed(null)
    try {
      const found = await getChat(id)
      if (openId.current !== id) return
      // It may have been asked for before the latest question was
      setLoaded((current) =>
        current?.id === id && current.questions.length > found.questions.length ? current : found,
      )
    } catch (e) {
      if (openId.current !== id) return
      setFailed(e instanceof ApiError && [404, 422].includes(e.status) ? 'missing' : 'not loaded')
    }
  }
  useEffect(() => {
    setFailed(null)
    load()
  }, [id])

  // It only connects while there's an answer to wait for, so that an open page doesn't keep the backend on
  useEffect(() => {
    if (!waiting) return
    let left = false
    let socket: WebSocket | null = null
    openSocket().then(
      (opened) => {
        if (left) return opened.close()
        socket = opened
        opened.onmessage = ({ data }) => {
          const message = JSON.parse(data)
          if (message.question_id) setLive(message)
          else if (message.chat_id === id) load()
        }
        // The answer may have come while it was connecting
        load()
      },
      () => {},
    )
    const timer = setInterval(load, REFRESH_MS)
    return () => {
      left = true
      socket?.close()
      clearInterval(timer)
    }
  }, [id, waiting])

  /** Shows a question that was just asked */
  const add = (chatId: string, question: ChatQuestion) =>
    setLoaded((current) => ({ id: chatId, questions: [...(current?.id === chatId ? current.questions : []), question] }))

  /** What there is of the answer to a question while it's being written */
  const liveFor = (question: ChatQuestion) => (live?.question_id === question.id ? live : null)

  return { chat, failed, openId, load, add, liveFor }
}
