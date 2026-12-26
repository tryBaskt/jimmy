import type { Editor } from '@docx-editor.dev/core'
import type { NoteComment } from '../api'

/** The paragraph that has this text, or had it when the agent read it */
export type Find = (text: string) => ReturnType<Editor['getParagraphs']>[number] | undefined

export const listTexts = (editor: Editor) => editor.getParagraphs().map((paragraph) => paragraph.acceptedText)

/** Whether what a comment is about, and would change, is still in the note */
export const isCurrent = ({ paragraph, quote, edits }: NoteComment, find: Find) =>
  !!find(paragraph)?.acceptedText.includes(quote) &&
  edits.every((edit) => find(edit.paragraph)?.acceptedText.includes(edit.old_text))

/** Makes the changes a comment suggests. Returns false, and changes nothing, if the words aren't there anymore. */
export function apply(editor: Editor, comment: NoteComment, find: Find): boolean {
  if (!isCurrent(comment, find)) return false
  const position = (text: string) => {
    const blockId = find(text)?.blockId
    return editor.getParagraphs().findIndex((paragraph) => paragraph.blockId === blockId)
  }
  let done = true
  // Before the edits, which can change the paragraph it goes after
  if (comment.passage) done = addAfter(editor, position(comment.paragraph), comment.passage)
  for (const { paragraph, old_text, new_text } of comment.edits) {
    const at = position(paragraph)
    const text = editor.getParagraphs()[at]?.acceptedText
    if (!text?.includes(old_text)) return false
    const isAll = text === old_text && !new_text
    done = (isAll ? remove(editor, at) : replace(editor, at, replaceOnce(text, old_text, new_text))) && done
  }
  return done
}

// A function, since $ has a meaning in a replacement that's a string
export const replaceOnce = (text: string, old: string, next: string) => text.replace(old, () => next)

/** Only replaces the part that's different, so the rest keeps its formatting. */
function replace(editor: Editor, at: number, text: string): boolean {
  const { blockId, acceptedText: old } = editor.getParagraphs()[at]
  let start = 0
  while (start < old.length && start < text.length && old[start] === text[start]) start++
  let end = 0
  while (end < Math.min(old.length, text.length) - start && old.at(-1 - end) === text.at(-1 - end)) end++
  const expectedText = old.slice(start, old.length - end)
  const match = { blockId, start, length: expectedText.length, expectedText }
  return editor.exec({ type: 'replaceAcceptedText', match, text: text.slice(start, text.length - end) }).ok
}

function remove(editor: Editor, at: number): boolean {
  const paragraphs = editor.getParagraphs()
  const { blockId, text } = paragraphs[at]
  const [before, after] = [paragraphs[at - 1], paragraphs[at + 1]]
  // Along with the line break before it, or after it if it's the first
  let anchor = { blockId, offset: 0 }
  let head = { blockId, offset: text.length }
  if (before) anchor = { blockId: before.blockId, offset: before.text.length }
  else if (after) head = { blockId: after.blockId, offset: 0 }
  editor.exec({ type: 'setSelection', range: { anchor, head } })
  const removed = editor.exec({ type: 'insertText', text: '' })
  const rest = paragraphs.filter((_, i) => i !== at).map((paragraph) => paragraph.acceptedText)
  if (removed.ok && isSame(listTexts(editor), rest)) return true

  // The one next to it is somewhere else, such as in another table cell, and lost its text. Only empty this one instead.
  if (removed.ok && removed.changed) editor.exec({ type: 'undo' })
  return isSame(listTexts(editor), paragraphs.map((paragraph) => paragraph.acceptedText)) && replace(editor, at, '')
}

const isSame = (a: string[], b: string[]) => a.length === b.length && a.every((text, i) => text === b[i])

function addAfter(editor: Editor, at: number, passage: string): boolean {
  const { blockId, text } = editor.getParagraphs()[at]
  const end = { blockId, offset: text.length }
  editor.exec({ type: 'setSelection', range: { anchor: end, head: end } })
  return editor.exec({ type: 'insertText', text: `\n${passage}` }).ok
}
