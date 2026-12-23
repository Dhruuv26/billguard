import { useEffect, useRef, useState } from 'react'
import { formatInr } from './inr'

export function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** Counts a rupee amount up from zero. The final frame is always the exact string from the API. */
export function useCountUp(target: string, ms = 900): string {
  const exact = formatInr(target)
  const [shown, setShown] = useState(() => (prefersReducedMotion() ? exact : formatInr(0)))
  const raf = useRef(0)
  useEffect(() => {
    const goal = Number(target)
    if (prefersReducedMotion() || !Number.isFinite(goal) || goal === 0) { setShown(exact); return }
    const t0 = performance.now()
    const tick = (now: number) => {
      const p = Math.max(0, Math.min(1, (now - t0) / ms)) // rAF timestamps can precede t0
      const eased = 1 - Math.pow(1 - p, 3)
      setShown(p >= 1 ? exact : formatInr(goal * eased))
      if (p < 1) raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [target, exact, ms])
  return shown
}
