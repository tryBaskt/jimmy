import type { Editor } from '@docx-editor.dev/core'
import { useEffect, useLayoutEffect, useRef } from 'react'
import type { NoteComment } from '../api'

// Between the page and its comments, and between one comment and the next
const GAP = 8

/** Where the words a comment is about are */
interface Mark {
  comment: NoteComment
  blockId: string
  start: number
}

interface Props {
  editor: Editor
  /** In the order they're in the note */
  marks: Mark[]
  onAnswer: (comment: NoteComment, status: 'ACCEPTED' | 'DISMISSED') => void
}

/** Highlights what each comment is about, and shows it to the right of the page, level with that or below the one before it. */
export default function Comments({ editor, marks, onAnswer }: Props) {
  const list = useRef<HTMLUListElement>(null)
  // The editor only draws the pages in view, so this keeps where the other highlights were
  const tops = useRef(new Map<string, number>())

  useLayoutEffect(() => {
    const view = list.current!.parentElement!
    const cards = () => [...list.current!.children] as HTMLElement[]
    const ranges = marks.map(({ comment: { quote }, blockId, start }) => {
      return { blockId, start, length: quote.length, expectedText: quote }
    })
    editor.setHighlights('comments', ranges, { color: 'rgb(200 16 46 / 14%)' })

    const place = () => {
      const origin = view.getBoundingClientRect()
      const page = view.querySelector('.docx-page')?.getBoundingClientRect()
      if (page) list.current!.style.left = `${page.right - origin.left + view.scrollLeft + GAP}px`
      let free = 0
      cards().forEach((card, i) => {
        const { id } = marks[i].comment
        const drawn = view.querySelector(`[data-highlight-set="comments"] [data-highlight-index="${i}"]`)
        if (drawn) tops.current.set(id, drawn.getBoundingClientRect().top - origin.top + view.scrollTop)
        const top = tops.current.get(id)
        card.style.visibility = top === undefined ? 'hidden' : 'visible'
        if (top === undefined) return
        const y = Math.max(top, free)
        card.style.top = `${y}px`
        free = y + card.offsetHeight + GAP
      })
    }
    place()

    let frame = 0
    const placeSoon = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(place)
    }
    const drawing = new MutationObserver(placeSoon)
    drawing.observe(view.querySelector('.docx-pages')!, { childList: true, subtree: true, attributes: true })
    const resizing = new ResizeObserver(placeSoon)
    resizing.observe(view)
    // They grow while Jimmy writes
    for (const card of cards()) resizing.observe(card)

    const glow = ({ clientX, clientY }: MouseEvent) => {
      for (const { name, index } of editor.getHighlightsAt(clientX, clientY)) {
        if (name !== 'comments') continue
        const card = cards()[index]
        card.scrollIntoView({ block: 'nearest' })
        card.animate([{ boxShadow: '0 0 0 3px rgb(200 16 46 / 45%), 0 0 16px 4px rgb(200 16 46 / 35%)' }, {}], {
          duration: 2_000,
          easing: 'ease-in',
        })
      }
    }
    view.addEventListener('click', glow)
    return () => {
      cancelAnimationFrame(frame)
      drawing.disconnect()
      resizing.disconnect()
      view.removeEventListener('click', glow)
    }
  }, [editor, marks.map(({ comment, blockId, start }) => [comment.id, comment.answering, blockId, start]).join()])

  useEffect(() => () => editor.clearHighlights('comments'), [editor])

  return (
    <ul ref={list} className="note-comments" aria-label="Comments">
      {marks.map(({ comment, blockId }) => (
        <Comment
          key={comment.id}
          comment={comment}
          onShow={() => editor.scrollToBlock(blockId)}
          onAnswer={(status) => onAnswer(comment, status)}
        />
      ))}
    </ul>
  )
}

function Comment({
  comment: { comment, edits, passage, answering, problem },
  onShow,
  onAnswer,
}: {
  comment: NoteComment
  onShow: () => void
  onAnswer: (status: 'ACCEPTED' | 'DISMISSED') => void
}) {
  return (
    <li tabIndex={0} onClick={onShow} onKeyDown={(e) => e.key === 'Enter' && e.target === e.currentTarget && onShow()}>
      <button
        className="dismiss"
        aria-label="Dismiss"
        onClick={(e) => {
          e.stopPropagation()
          onAnswer('DISMISSED')
        }}
      >
        ×
      </button>
      {answering && !comment && (
        <p className="answering" role="status">
          <span className="visually-hidden">Jimmy is answering</span>
        </p>
      )}
      {problem && <p className="error">{problem}</p>}
      {comment && <p>{comment}</p>}
      {edits.map((edit, i) => (
        <blockquote key={i}>{edit.new_text || <del>{edit.old_text}</del>}</blockquote>
      ))}
      {passage && <blockquote>{passage}</blockquote>}
      {(edits.length > 0 || passage) && !answering && (
        <button
          className="accept"
          onClick={(e) => {
            e.stopPropagation()
            onAnswer('ACCEPTED')
          }}
        >
          Accept
        </button>
      )}
    </li>
  )
}
