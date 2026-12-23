/** Ledger-line mark: a ruled page with the last line ticked off. */
export function Logo({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="2.5" y="2.5" width="19" height="19" stroke="currentColor" strokeWidth="1.5" />
      <path d="M6 8.5h12M6 12h12M6 15.5h6" stroke="currentColor" strokeWidth="1.25" />
      <path d="M13.5 16l2 2 3.5-4" stroke="var(--accent)" strokeWidth="1.9" strokeLinecap="square" />
    </svg>
  )
}
