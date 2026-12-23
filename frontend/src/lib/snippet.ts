import type { SourceRef } from './types'

export interface SnippetParts { before: string; hit: string; after: string }

/** The whole line that holds a source snippet, split around the exact highlighted range.
 *  Falls back to highlighting just the snippet text if the offsets do not match the document. */
export function splitSnippet(text: string, ref: SourceRef): SnippetParts {
  const { start, end } = ref
  if (start != null && end != null && start >= 0 && end <= text.length && text.slice(start, end) === ref.text) {
    const lineStart = text.lastIndexOf('\n', start - 1) + 1
    const nl = text.indexOf('\n', end)
    const lineEnd = nl === -1 ? text.length : nl
    return { before: text.slice(lineStart, start), hit: ref.text, after: text.slice(end, lineEnd) }
  }
  return { before: '', hit: ref.text, after: '' }
}
