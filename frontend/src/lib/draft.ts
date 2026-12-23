// The review screen edits "drafts": every number is a string while it is being typed.
// toApi() normalises and converts; problems() lists what must be fixed before an audit can run.
import { normalizeNumber } from './inr'
import type { AuditRequest, ContractTerms, Invoice, SourceRef } from './types'

type Src = SourceRef | null | undefined
export interface PriceRow { item: string; unit_price: string; source?: Src }
export interface TierRow { from_qty: string; to_qty: string; unit_price: string }
export interface TieredDraft { item: string; tiers: TierRow[]; source?: Src }
export interface DiscountRow { item: string; min_qty: string; inclusive: boolean; percent: string; source?: Src }
export type FeeMode = 'banned' | 'allowed' | 'capped'
export interface FeeRow { name: string; mode: FeeMode; max_amount: string; source?: Src }
export interface SlaDraft { on: boolean; min_uptime: string; credit: string; source?: Src }
export interface ContractDraft {
  vendor: string; contract_date: string
  prices: PriceRow[]; tiered: TieredDraft[]; discounts: DiscountRow[]; fees: FeeRow[]
  gst_percent: string; sla: SlaDraft; unparsed: string[]
}
export interface LineRow { description: string; qty: string; unit_price: string; line_total: string; is_fee: boolean; source?: Src }
export interface InvoiceDraft {
  vendor: string; invoice_no: string; invoice_date: string; lines: LineRow[]
  subtotal: string; tax_amount: string; tax_percent: string; grand_total: string; uptime: string
}

export type Kind = 'money' | 'int' | 'pct' | 'qty'

export function valid(kind: Kind, value: string, optional = false): boolean {
  if (value.trim() === '') return optional
  const n = normalizeNumber(value)
  if (n === null) return false
  if (kind === 'int') return /^\d+$/.test(n)
  if (kind === 'qty') return !n.startsWith('-')
  if (kind === 'pct') return !n.startsWith('-') && Number(n) <= 100
  return true
}

const s = (v: string | number | null | undefined) => (v == null ? '' : String(v))

export function fromApi(c: ContractTerms, i: Invoice): { contract: ContractDraft; invoice: InvoiceDraft } {
  return {
    contract: {
      vendor: s(c.vendor), contract_date: s(c.contract_date),
      prices: c.prices.map(p => ({ item: p.item, unit_price: p.unit_price, source: p.source })),
      tiered: c.tiered.map(t => ({
        item: t.item, source: t.source,
        tiers: t.tiers.map(x => ({ from_qty: s(x.from_qty), to_qty: s(x.to_qty), unit_price: x.unit_price })),
      })),
      discounts: c.volume_discounts.map(d => ({
        item: s(d.item), min_qty: s(d.min_qty), inclusive: d.inclusive, percent: d.percent, source: d.source,
      })),
      fees: c.fee_rules.map(f => ({
        name: f.name, source: f.source, max_amount: s(f.max_amount),
        mode: !f.allowed ? 'banned' : f.max_amount != null ? 'capped' : 'allowed',
      })),
      gst_percent: s(c.gst_percent),
      sla: c.sla
        ? { on: true, min_uptime: c.sla.min_uptime_percent, credit: c.sla.credit_percent, source: c.sla.source }
        : { on: false, min_uptime: '', credit: '' },
      unparsed: c.unparsed,
    },
    invoice: {
      vendor: s(i.vendor), invoice_no: s(i.invoice_no), invoice_date: s(i.invoice_date),
      lines: i.lines.map(l => ({
        description: l.description, qty: l.qty, unit_price: l.unit_price, line_total: l.line_total, is_fee: l.is_fee, source: l.source,
      })),
      subtotal: s(i.subtotal), tax_amount: s(i.tax_amount), tax_percent: s(i.tax_percent),
      grand_total: s(i.grand_total), uptime: s(i.reported_uptime_percent),
    },
  }
}

const num = (v: string) => normalizeNumber(v) as string
const opt = (v: string) => (v.trim() === '' ? null : num(v))
const text = (v: string) => (v.trim() === '' ? null : v.trim())

export function toApi(c: ContractDraft, i: InvoiceDraft): AuditRequest {
  return {
    contract: {
      vendor: text(c.vendor), contract_date: text(c.contract_date),
      prices: c.prices.map(p => ({ item: p.item.trim(), unit_price: num(p.unit_price), source: p.source })),
      tiered: c.tiered.map(t => ({
        item: t.item.trim(), source: t.source,
        tiers: t.tiers.map(x => ({ from_qty: Number(num(x.from_qty)), to_qty: opt(x.to_qty) === null ? null : Number(num(x.to_qty)), unit_price: num(x.unit_price) })),
      })),
      volume_discounts: c.discounts.map(d => ({
        item: text(d.item), min_qty: Number(num(d.min_qty)), inclusive: d.inclusive, percent: num(d.percent), source: d.source,
      })),
      fee_rules: c.fees.map(f => ({
        name: f.name.trim(), allowed: f.mode !== 'banned', max_amount: f.mode === 'capped' ? num(f.max_amount) : null, source: f.source,
      })),
      gst_percent: opt(c.gst_percent),
      sla: c.sla.on ? { min_uptime_percent: num(c.sla.min_uptime), credit_percent: num(c.sla.credit), applies_to: null, source: c.sla.source } : null,
      unparsed: [],
    },
    invoice: {
      vendor: text(i.vendor), invoice_no: text(i.invoice_no), invoice_date: text(i.invoice_date),
      lines: i.lines.map((l, n) => ({
        id: n + 1, description: l.description.trim(), qty: num(l.qty), unit_price: num(l.unit_price),
        line_total: num(l.line_total), is_fee: l.is_fee, source: l.source,
      })),
      subtotal: opt(i.subtotal), tax_amount: opt(i.tax_amount), tax_percent: opt(i.tax_percent),
      grand_total: opt(i.grand_total), reported_uptime_percent: opt(i.uptime),
    },
  }
}

/** Human-readable list of what stops an audit. Empty means ready. */
export function problems(c: ContractDraft, i: InvoiceDraft): string[] {
  const out: string[] = []
  const need = (ok: boolean, msg: string) => { if (!ok) out.push(msg) }
  c.prices.forEach((p, n) => {
    need(p.item.trim() !== '', `Prices, row ${n + 1}: name the item`)
    need(valid('money', p.unit_price), `Prices, row ${n + 1}: unit price must be a number`)
  })
  c.tiered.forEach((t, n) => t.tiers.forEach((x, k) => {
    const where = `Tiers for ${t.item || `item ${n + 1}`}, row ${k + 1}`
    need(valid('int', x.from_qty), `${where}: "from" must be a whole number`)
    need(valid('int', x.to_qty, true), `${where}: "to" must be a whole number or blank`)
    need(valid('money', x.unit_price), `${where}: price must be a number`)
  }))
  c.discounts.forEach((d, n) => {
    need(valid('int', d.min_qty), `Discounts, row ${n + 1}: quantity must be a whole number`)
    need(valid('pct', d.percent), `Discounts, row ${n + 1}: percent must be between 0 and 100`)
  })
  c.fees.forEach((f, n) => {
    need(f.name.trim() !== '', `Fees, row ${n + 1}: name the fee`)
    if (f.mode === 'capped') need(valid('money', f.max_amount), `Fees, row ${n + 1}: cap must be a number`)
  })
  need(valid('pct', c.gst_percent, true), 'GST rate must be between 0 and 100, or blank')
  if (c.sla.on) {
    need(valid('pct', c.sla.min_uptime), 'SLA: uptime target must be between 0 and 100')
    need(valid('pct', c.sla.credit), 'SLA: credit must be between 0 and 100')
  }
  need(i.lines.length > 0, 'The invoice needs at least one line')
  i.lines.forEach((l, n) => {
    need(l.description.trim() !== '', `Invoice line ${n + 1}: add a description`)
    need(valid('qty', l.qty), `Invoice line ${n + 1}: quantity must be a number`)
    need(valid('money', l.unit_price), `Invoice line ${n + 1}: rate must be a number`)
    need(valid('money', l.line_total), `Invoice line ${n + 1}: amount must be a number`)
  })
  ;(['subtotal', 'tax_amount', 'grand_total'] as const).forEach(k => need(valid('money', i[k], true), `Invoice ${k.replace('_', ' ')} must be a number or blank`))
  need(valid('pct', i.tax_percent, true), 'Invoice GST rate must be between 0 and 100, or blank')
  need(valid('pct', i.uptime, true), 'Uptime must be between 0 and 100, or blank')
  return out
}
