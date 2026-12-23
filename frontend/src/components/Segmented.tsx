import { useId } from 'react'

export interface Option<T extends string> { value: T; label: string }

/** Radio group styled as a two-or-three-way switch. Arrow keys move between options (native radio behaviour). */
export function Segmented<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: Option<T>[]; onChange: (v: T) => void
}) {
  const name = useId()
  return (
    <fieldset className="m-0 p-0 border-0">
      <legend className="eyebrow mb-1">{label}</legend>
      <div className="inline-flex border border-ink">
        {options.map((o, i) => (
          <label key={o.value} className={`relative cursor-pointer select-none px-4 min-h-[40px] inline-flex items-center text-sm font-semibold
            ${i > 0 ? 'border-l border-ink' : ''} ${value === o.value ? 'bg-ink text-paper' : 'hover:bg-accentsoft'} has-[:focus-visible]:shadow-[var(--ring)]`}>
            <input type="radio" name={name} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} className="sr-only" />
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}
