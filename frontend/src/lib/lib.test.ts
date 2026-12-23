import { describe, expect, it } from 'vitest'
import { fromApi, problems, toApi, valid } from './draft'
import { formatInr, groupIndian, normalizeNumber } from './inr'
import { splitSnippet } from './snippet'
import sample from '../test/fixtures/overbilled-supplier.extract.json'
import type { ExtractResponse } from './types'

const extract = sample as unknown as ExtractResponse

describe('Indian rupee formatting', () => {
  it.each([
    ['0', '₹0.00'], ['999', '₹999.00'], ['1000', '₹1,000.00'], ['12450', '₹12,450.00'], ['124500', '₹1,24,500.00'],
    ['12450000', '₹1,24,50,000.00'], ['1234567.5', '₹12,34,567.50'], ['33128.50', '₹33,128.50'], ['-2000', '-₹2,000.00'],
    ['0.005', '₹0.01'], ['2.675', '₹2.68'], ['-0.001', '₹0.00'],
  ])('%s -> %s', (input, out) => expect(formatInr(input)).toBe(out))

  it('formats numbers (animation frames) and optional decimals', () => {
    expect(formatInr(33128.5)).toBe('₹33,128.50')
    expect(formatInr('124500.60', 0)).toBe('₹1,24,501')
  })
  it('does not lose precision on large exact strings', () => {
    expect(formatInr('99999999999999.99')).toBe('₹9,99,99,99,99,99,999.99')
  })
  it('groups digits', () => { expect(groupIndian('1234567')).toBe('12,34,567') })
  it('normalises typed numbers', () => {
    expect(normalizeNumber('₹1,24,500.50')).toBe('124500.50')
    expect(normalizeNumber('Rs. 500/-')).toBe('500')
    expect(normalizeNumber('abc')).toBeNull()
    expect(normalizeNumber('')).toBeNull()
  })
})

describe('source snippets', () => {
  const text = 'line one\nWidget A: ₹500 per unit.\nline three'
  it('shows the whole line with the exact range marked', () => {
    const start = text.indexOf('Widget'), end = text.indexOf('\nline three')
    expect(splitSnippet(text, { text: 'Widget A: ₹500 per unit.', start, end })).toEqual({ before: '', hit: 'Widget A: ₹500 per unit.', after: '' })
    expect(splitSnippet(text, { text: '₹500', start: text.indexOf('₹500'), end: text.indexOf('₹500') + 4 }))
      .toEqual({ before: 'Widget A: ', hit: '₹500', after: ' per unit.' })
  })
  it('falls back to the snippet alone when offsets no longer match', () => {
    expect(splitSnippet('changed text', { text: 'Widget A', start: 0, end: 8 })).toEqual({ before: '', hit: 'Widget A', after: '' })
    expect(splitSnippet('x', { text: 'Widget A', start: null, end: null }).hit).toBe('Widget A')
  })
})

describe('drafts', () => {
  it('round-trips API data without changing numbers', () => {
    const d = fromApi(extract.contract, extract.invoice)
    const back = toApi(d.contract, d.invoice)
    expect(back.invoice.lines.map(l => [l.id, l.qty, l.unit_price, l.line_total])).toEqual(
      extract.invoice.lines.map(l => [l.id, l.qty, l.unit_price, l.line_total]))
    expect(back.contract.prices.map(p => p.unit_price)).toEqual(['500', '300'])
    expect(back.contract.volume_discounts[0]).toMatchObject({ min_qty: 100, inclusive: false, percent: '10', item: 'Widget A' })
    expect(back.contract.sla).toMatchObject({ min_uptime_percent: '99.5', credit_percent: '5' })
    expect(problems(d.contract, d.invoice)).toEqual([])
  })
  it('accepts pasted rupee formats and renumbers lines', () => {
    const d = fromApi(extract.contract, extract.invoice)
    d.invoice.lines[0].unit_price = '₹1,500.50'
    d.invoice.lines.splice(1, 1)
    const back = toApi(d.contract, d.invoice)
    expect(back.invoice.lines[0].unit_price).toBe('1500.50')
    expect(back.invoice.lines.map(l => l.id)).toEqual([1, 2, 3])
  })
  it('lists what to fix', () => {
    const d = fromApi(extract.contract, extract.invoice)
    d.invoice.lines[1].qty = 'ten'
    d.contract.discounts[0].percent = '140'
    d.invoice.lines[0].description = ' '
    const p = problems(d.contract, d.invoice)
    expect(p).toHaveLength(3)
    expect(p.join(' ')).toMatch(/line 2: quantity/)
    expect(p.join(' ')).toMatch(/percent must be between 0 and 100/)
  })
  it('validation rules', () => {
    expect(valid('int', '12')).toBe(true); expect(valid('int', '1.5')).toBe(false)
    expect(valid('pct', '100')).toBe(true); expect(valid('pct', '101')).toBe(false)
    expect(valid('money', '')).toBe(false); expect(valid('money', '', true)).toBe(true)
    expect(valid('qty', '-1')).toBe(false); expect(valid('money', '-2,000.00')).toBe(true)
  })
  it('keeps optional blanks as null', () => {
    const d = fromApi(extract.contract, extract.invoice)
    d.contract.gst_percent = ''; d.invoice.subtotal = ''; d.contract.sla.on = false; d.contract.discounts[0].item = ''
    const back = toApi(d.contract, d.invoice)
    expect(back.contract.gst_percent).toBeNull(); expect(back.invoice.subtotal).toBeNull()
    expect(back.contract.sla).toBeNull(); expect(back.contract.volume_discounts[0].item).toBeNull()
  })
})
