import type { Editor } from '@docx-editor.dev/core'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

const LOOK_AT_EACH_MS = 700
// From the page's left edge to the middle of the dot
const BESIDE = 12

/** Pulses to the left of the page, next to each paragraph the agent is reading in turn. */
export default function ReadingDot({ editor, reading }: { editor: Editor; reading: string[] }) {
  const [look, setLook] = useState(0)
  const dot = useRef<HTMLDivElement>(null)
  const at = useRef<{ x: number; y: number } | null>(null)
  const text = reading[look % reading.length]

  useEffect(() => {
    const timer = setInterval(() => setLook((current) => current + 1), LOOK_AT_EACH_MS)
    return () => clearInterval(timer)
  }, [])

  // Follows the paragraph on every frame, since the user can scroll and type in the meantime.
  // A layout effect stops before the dot is removed, so no frame runs without it.
  useLayoutEffect(() => {
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches
    const start = at.current
    let from: { x: number; y: number } | null = null
    let began = 0
    let frame = requestAnimationFrame(function place(now) {
      frame = requestAnimationFrame(place)
      const target = whereToStand(editor, text, dot.current!.parentElement!)
      dot.current!.hidden = !target
      if (!target) return
      if (!from) {
        from = start && !still ? { x: start.x - target.x, y: start.y - target.y } : { x: 0, y: 0 }
        began = now
      }
      // How far it still has to go
      const left = Math.exp(-(now - began) / 140)
      at.current = { x: target.x + from.x * left, y: target.y + from.y * left }
      dot.current!.style.translate = `${at.current.x}px ${at.current.y}px`
    })
    return () => cancelAnimationFrame(frame)
  }, [editor, text])

  return <div ref={dot} className="reading-dot" aria-hidden="true" hidden />
}

/** Null if the paragraph isn't in view. */
function whereToStand(editor: Editor, text: string, container: HTMLElement) {
  const blockId = editor.getParagraphs().find((paragraph) => paragraph.acceptedText === text)?.blockId
  const paragraph = blockId && container.querySelector(`.layout-paragraph[data-paragraph-id="${CSS.escape(blockId)}"]`)
  const page = paragraph && paragraph.closest('.docx-page')
  const view = container.querySelector('.docx-editor-one-surface__viewport')
  if (!page || !view) return null
  const line = (paragraph.querySelector('[data-line-id]') ?? paragraph).getBoundingClientRect()
  const y = line.top + line.height / 2
  const { top, bottom, left } = view.getBoundingClientRect()
  if (y < top || y > bottom) return null
  const origin = container.getBoundingClientRect()
  // Never on the page, even if it's scrolled sideways
  return { x: Math.max(page.getBoundingClientRect().left, left) - BESIDE - origin.left, y: y - origin.top }
}
