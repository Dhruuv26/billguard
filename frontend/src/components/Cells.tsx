import { valid, type Kind } from '../lib/draft'

type Common = { label: string; value: string; onChange: (v: string) => void }

export function TextCell({ label, value, onChange, placeholder }: Common & { placeholder?: string }) {
  return <input className="cell" aria-label={label} value={value} placeholder={placeholder} onChange={e => onChange(e.target.value)} />
}

/** Numeric cell: accepts "1,24,500" or "₹500" while typing, marks itself invalid, tidies on blur. */
export function NumCell({ label, value, onChange, kind = 'money', optional = false, placeholder, boxed = false }: Common & { kind?: Kind; optional?: boolean; placeholder?: string; boxed?: boolean }) {
  const ok = valid(kind, value, optional)
  return (
    <input className={boxed ? 'input num' : 'cell num'} inputMode="decimal" aria-label={label} aria-invalid={!ok} value={value} placeholder={placeholder}
      onChange={e => onChange(e.target.value)}
      onBlur={e => {
        const clean = e.target.value.replace(/rs\.?|inr|₹|\/-|,|\s/gi, '')
        if (clean !== e.target.value && valid(kind, clean, optional)) onChange(clean)
      }} />
  )
}

export function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return <input type="checkbox" aria-label={label} checked={checked} onChange={e => onChange(e.target.checked)} className="h-4 w-4 accent-[var(--accent)] mx-2" />
}
