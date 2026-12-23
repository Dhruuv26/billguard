import { useEffect, useRef, type ReactNode } from 'react'

/** Native <dialog>: focus trap, Escape to close and inert background come from the browser. */
export function Dialog({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) (typeof d.showModal === 'function' ? d.showModal() : d.setAttribute('open', ''))
    if (!open && d.open) (typeof d.close === 'function' ? d.close() : d.removeAttribute('open'))
  }, [open])
  return (
    <dialog ref={ref} onClose={onClose} onClick={e => { if (e.target === ref.current) onClose() }} aria-labelledby="dlg-title"
      className="panel p-0 w-[min(720px,calc(100vw-32px))] max-h-[calc(100vh-32px)] text-ink backdrop:bg-black/40">
      <div className="flex items-center justify-between px-5 py-3 rule-b">
        <h2 id="dlg-title" className="text-lg">{title}</h2>
        <button className="btn btn-quiet" onClick={onClose} aria-label="Close">Close</button>
      </div>
      <div className="p-5">{open && children}</div>
    </dialog>
  )
}
