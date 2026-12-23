import { act, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useCountUp } from './hooks'

function Probe({ value }: { value: string }) { return <p data-testid="v">{useCountUp(value, 1000)}</p> }
const motion = (reduce: boolean) => { window.matchMedia = ((q: string) => ({ matches: reduce && /reduce/.test(q), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia }

afterEach(() => { vi.restoreAllMocks(); motion(true) })

describe('useCountUp', () => {
  it('shows the exact amount straight away under reduced motion', () => {
    motion(true)
    const { getByTestId } = render(<Probe value="33128.50" />)
    expect(getByTestId('v').textContent).toBe('₹33,128.50')
  })

  it('never shows a negative or overshooting amount, even when the frame timestamp precedes the start', () => {
    motion(false)
    const frames: FrameRequestCallback[] = []
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation(cb => { frames.push(cb); return frames.length })
    vi.spyOn(performance, 'now').mockReturnValue(1000)
    const { getByTestId } = render(<Probe value="33128.50" />)
    const seen: string[] = []
    for (const t of [900, 1000, 1250, 1500, 1999, 2000, 2500]) {   // 900 < start: the bug case
      act(() => { frames.shift()?.(t) })
      seen.push(getByTestId('v').textContent!)
    }
    expect(seen.every(s => !s.startsWith('-'))).toBe(true)
    expect(seen[0]).toBe('₹0.00')
    expect(seen.at(-1)).toBe('₹33,128.50')              // lands on the exact API value, not a float
  })
})
