// Indian digit grouping (₹1,24,500.00) done on strings and BigInt so money never passes through floating point.

const NUM = /^-?\d+(\.\d+)?$/

/** "₹1,24,500.50", "Rs. 500/-", " 1 200 " -> "124500.50" | "500" | "1200". Returns null if it is not a plain number. */
export function normalizeNumber(input: string): string | null {
  const s = input.replace(/rs\.?|inr|₹|\/-|,|\s/gi, '')
  return NUM.test(s) ? s : null
}

export function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits
  const tail = digits.slice(-3)
  let head = digits.slice(0, -3)
  const groups: string[] = []
  while (head.length > 2) { groups.unshift(head.slice(-2)); head = head.slice(0, -2) }
  if (head) groups.unshift(head)
  return [...groups, tail].join(',')
}

export function formatInr(value: string | number, decimals = 2): string {
  const raw = typeof value === 'number' ? value.toFixed(decimals + 2) : value
  const s = normalizeNumber(raw)
  if (s === null) return String(value)
  const neg = s.startsWith('-')
  const [whole, frac = ''] = (neg ? s.slice(1) : s).split('.')
  // round half up to `decimals` using BigInt
  const scaled = BigInt(whole + frac.padEnd(decimals + 1, '0').slice(0, decimals + 1))
  const rounded = (scaled + 5n) / 10n
  const str = rounded.toString().padStart(decimals + 1, '0')
  const intPart = decimals ? str.slice(0, -decimals) : str
  const fracPart = decimals ? str.slice(-decimals) : ''
  const isZero = rounded === 0n
  return `${neg && !isZero ? '-' : ''}₹${groupIndian(intPart)}${decimals ? '.' + fracPart : ''}`
}

export const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`
