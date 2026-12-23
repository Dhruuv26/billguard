import type { ReactNode } from 'react'

type Kind = 'info' | 'warn' | 'error'
const STYLE: Record<Kind, string> = {
  info: 'border-strong bg-surface', warn: 'border-med bg-medsoft', error: 'border-high bg-highsoft',
}

/** A ruled note with a coloured left edge. Errors are announced to screen readers. */
export function Notice({ kind = 'info', title, children, action }: { kind?: Kind; title?: string; children?: ReactNode; action?: ReactNode }) {
  const edge = kind === 'error' ? 'bg-high' : kind === 'warn' ? 'bg-med' : 'bg-accent'
  return (
    <div role={kind === 'error' ? 'alert' : 'status'} className={`relative border ${STYLE[kind]} pl-4 pr-3 py-3 flex flex-wrap gap-x-4 gap-y-2 items-start justify-between`}>
      <span aria-hidden className={`absolute left-0 top-0 bottom-0 w-1 ${edge}`} />
      <div className="min-w-0 flex-1 text-sm">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className="text-ink2">{children}</div>}
      </div>
      {action}
    </div>
  )
}
