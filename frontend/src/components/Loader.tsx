/** Four ledger rules that draw themselves while we work. Static under reduced motion. */
export function Loader({ label, detail }: { label: string; detail?: string }) {
  const widths = ['w-full', 'w-5/6', 'w-2/3', 'w-3/4']
  return (
    <div role="status" aria-live="polite" className="py-8">
      <div aria-hidden className="space-y-3 mb-5 max-w-sm">
        {widths.map((w, i) => (
          <div key={i} className={`h-px bg-ink ledger-bar ${w}`} style={{ animationDelay: `${i * 160}ms` }} />
        ))}
      </div>
      <p className="font-display text-lg">{label}</p>
      {detail && <p className="text-sm text-ink3 mt-1">{detail}</p>}
    </div>
  )
}
