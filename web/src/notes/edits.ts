import type { Editor } from '@docx-editor.dev/core'
import type { NoteComment } from '../api'

export const listTexts = (editor: Editor) => editor.getParagraphs().map((paragraph) => paragraph.acceptedText)

/** Makes the changes a comment suggests. Returns false, and changes nothing, if the text isn't what the agent read. */
export function apply(editor: Editor, { paragraph, edits, passage }: NoteComment): boolean {
  const find = (text: string) => editor.getParagraphs().findIndex((found) => found.acceptedText === text)
  if (find(paragraph) < 0 || edits.some((edit) => find(edit.old_text) < 0)) return false
  let done = true
  // Before the edits, which can change the paragraph it goes after
  if (passage) done = addAfter(editor, find(paragraph), passage)
  for (const edit of edits) {
    const at = find(edit.old_text)
    done = (edit.new_text ? replace(editor, at, edit.new_text) : remove(editor, at)) && done
  }
  return done
}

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
