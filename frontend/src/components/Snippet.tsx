import { splitSnippet } from '../lib/snippet'
import type { SourceRef } from '../lib/types'

/** The source line with the exact matched text highlighted. */
export function Snippet({ text, source }: { text: string; source: SourceRef }) {
  const { before, hit, after } = splitSnippet(text, source)
  return (
    <pre className="m-0 whitespace-pre-wrap break-words font-mono text-xs leading-5 text-ink2">
      {before}<mark>{hit}</mark>{after}
    </pre>
  )
}
