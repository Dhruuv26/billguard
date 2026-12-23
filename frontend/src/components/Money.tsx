import { formatInr } from '../lib/inr'

export function Money({ value, decimals = 2, className = '' }: { value: string | number; decimals?: number; className?: string }) {
  return <span className={`num whitespace-nowrap ${className}`}>{formatInr(value, decimals)}</span>
}
