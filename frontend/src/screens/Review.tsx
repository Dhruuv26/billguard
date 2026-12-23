import type { ReactNode } from 'react'
import { Check, NumCell, TextCell } from '../components/Cells'
import { Notice } from '../components/Notice'
import type { ApiError } from '../lib/api'
import type { ContractDraft, FeeMode, InvoiceDraft } from '../lib/draft'
import { plural } from '../lib/inr'

const setAt = <T,>(list: T[], i: number, patch: Partial<T>): T[] => list.map((x, k) => (k === i ? { ...x, ...patch } : x))
const dropAt = <T,>(list: T[], i: number): T[] => list.filter((_, k) => k !== i)

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="panel">
      <header className="px-4 pt-4 pb-2">
        <h2 className="text-lg">{title}</h2>
        {hint && <p className="text-sm text-ink3 mt-1">{hint}</p>}
      </header>
      <div className="px-4 pb-4">{children}</div>
    </section>
  )
}

const Wrap = ({ children }: { children: ReactNode }) => <div className="overflow-x-auto -mx-1 px-1">{children}</div>
const Empty = ({ children }: { children: ReactNode }) => <p className="text-sm text-ink3 py-3 rule-t">{children}</p>
const Remove = ({ label, onClick }: { label: string; onClick: () => void }) => (
  <button type="button" className="btn btn-quiet min-h-[32px] text-xs text-ink3" onClick={onClick} aria-label={label}>Remove</button>
)
const Add = ({ children, onClick }: { children: ReactNode; onClick: () => void }) => (
  <button type="button" className="btn btn-quiet mt-2 -ml-2 text-accent" onClick={onClick}>{children}</button>
)
const Th = ({ children, right, w }: { children?: ReactNode; right?: boolean; w?: string }) => (
  <th scope="col" className={`th ${right ? 'text-right' : ''} ${w ?? ''}`}>{children}</th>
)

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block"><span className="eyebrow block mb-1">{label}</span>{children}</label>
}

export function Review({ contract, invoice, onContract, onInvoice, info, issues, busy, error, onBack, onAudit, contractText, invoiceText }: {
  contract: ContractDraft; invoice: InvoiceDraft
  onContract: (c: ContractDraft) => void; onInvoice: (i: InvoiceDraft) => void
  info: { backend: string; label: string; fellBack: boolean; warnings: string[]; parse: Record<string, string> }
  issues: string[]; busy: boolean; error: ApiError | null
  onBack: () => void; onAudit: () => void; contractText: string; invoiceText: string
}) {
  const c = (patch: Partial<ContractDraft>) => onContract({ ...contract, ...patch })
  const i = (patch: Partial<InvoiceDraft>) => onInvoice({ ...invoice, ...patch })
  const blankLine = { description: '', qty: '1', unit_price: '', line_total: '', is_fee: false }

  return (
    <div className="pb-28">
      <p className="eyebrow mb-3">Step 2 of 3</p>
      <h1 tabIndex={-1} className="text-2xl">Check what we read</h1>
      <p className="mt-3 text-ink2 max-w-[60ch]">
        Fix anything we got wrong. Every rupee figure in the result is worked out from these tables, so a wrong number here means a wrong answer there.
      </p>

      <div className="mt-6 space-y-3">
        {info.fellBack && <Notice kind="warn" title="AI reading wasn't available">The documents were read with Rules instead. Check the tables below.</Notice>}
        {info.warnings.filter(w => !(info.fellBack && /rule-based/.test(w))).map(w => <Notice key={w} kind="warn">{w}</Notice>)}
        {contract.unparsed.length > 0 && (
          <Notice kind="warn" title={`We couldn't read ${plural(contract.unparsed.length, 'clause')} in the contract`}>
            <p>If any of these sets a price, fee or discount, add it in the tables below.</p>
            <ul className="mt-2 pl-4 list-disc">{contract.unparsed.map(u => <li key={u} className="break-words">{u}</li>)}</ul>
          </Notice>
        )}
        {invoice.lines.length === 0 && (
          <Notice kind="warn" title="No invoice lines were found">Add the lines below, or go back and check the file is the right one.</Notice>
        )}
      </div>

      {/* ---------------- invoice ---------------- */}
      <div className="mt-8 grid gap-6">
        <Section title="Invoice lines" hint="One row per charged item, fee or credit. Credits are negative.">
          <div className="grid gap-4 sm:grid-cols-3 mb-4">
            <Labelled label="Vendor"><input className="input" value={invoice.vendor} onChange={e => i({ vendor: e.target.value })} /></Labelled>
            <Labelled label="Invoice number"><input className="input" value={invoice.invoice_no} onChange={e => i({ invoice_no: e.target.value })} /></Labelled>
            <Labelled label="Invoice date (DD/MM/YYYY)"><input className="input" value={invoice.invoice_date} onChange={e => i({ invoice_date: e.target.value })} /></Labelled>
          </div>
          <Wrap>
            <table className="min-w-[640px]">
              <thead><tr><Th w="w-10">#</Th><Th>Description</Th><Th right w="w-24">Qty</Th><Th right w="w-32">Rate (₹)</Th><Th right w="w-36">Amount (₹)</Th><Th w="w-16">Fee</Th><Th w="w-20"><span className="sr-only">Remove</span></Th></tr></thead>
              <tbody>
                {invoice.lines.map((l, n) => (
                  <tr key={n}>
                    <td className="td num text-ink3 text-sm px-2">{n + 1}</td>
                    <td className="td"><TextCell label={`Line ${n + 1} description`} value={l.description} onChange={v => i({ lines: setAt(invoice.lines, n, { description: v }) })} /></td>
                    <td className="td"><NumCell kind="qty" label={`Line ${n + 1} quantity`} value={l.qty} onChange={v => i({ lines: setAt(invoice.lines, n, { qty: v }) })} /></td>
                    <td className="td"><NumCell label={`Line ${n + 1} rate`} value={l.unit_price} onChange={v => i({ lines: setAt(invoice.lines, n, { unit_price: v }) })} /></td>
                    <td className="td"><NumCell label={`Line ${n + 1} amount`} value={l.line_total} onChange={v => i({ lines: setAt(invoice.lines, n, { line_total: v }) })} /></td>
                    <td className="td"><Check label={`Line ${n + 1} is a fee`} checked={l.is_fee} onChange={v => i({ lines: setAt(invoice.lines, n, { is_fee: v }) })} /></td>
                    <td className="td"><Remove label={`Remove invoice line ${n + 1}`} onClick={() => i({ lines: dropAt(invoice.lines, n) })} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Wrap>
          <Add onClick={() => i({ lines: [...invoice.lines, blankLine] })}>Add a line</Add>
          <div className="mt-5 pt-4 rule-t grid gap-4 grid-cols-2 sm:grid-cols-5">
            <Labelled label="Subtotal (₹)"><NumCell boxed optional label="Subtotal" value={invoice.subtotal} onChange={v => i({ subtotal: v })} /></Labelled>
            <Labelled label="GST rate (%)"><NumCell boxed optional kind="pct" label="Invoice GST rate" value={invoice.tax_percent} onChange={v => i({ tax_percent: v })} /></Labelled>
            <Labelled label="GST amount (₹)"><NumCell boxed optional label="Invoice GST amount" value={invoice.tax_amount} onChange={v => i({ tax_amount: v })} /></Labelled>
            <Labelled label="Total (₹)"><NumCell boxed optional label="Invoice total" value={invoice.grand_total} onChange={v => i({ grand_total: v })} /></Labelled>
            <Labelled label="Uptime this month (%)"><NumCell boxed optional kind="pct" label="Uptime" value={invoice.uptime} onChange={v => i({ uptime: v })} /></Labelled>
          </div>
        </Section>

        {/* ---------------- contract ---------------- */}
        <div className="grid gap-6 lg:grid-cols-2 items-start">
          <Section title="Prices" hint="What the contract says each item costs.">
            <Wrap>
              <table className="min-w-[320px]">
                <thead><tr><Th>Item</Th><Th right w="w-32">Unit price (₹)</Th><Th w="w-20"><span className="sr-only">Remove</span></Th></tr></thead>
                <tbody>
                  {contract.prices.map((p, n) => (
                    <tr key={n}>
                      <td className="td"><TextCell label={`Price ${n + 1} item`} value={p.item} onChange={v => c({ prices: setAt(contract.prices, n, { item: v }) })} /></td>
                      <td className="td"><NumCell label={`Price ${n + 1} unit price`} value={p.unit_price} onChange={v => c({ prices: setAt(contract.prices, n, { unit_price: v }) })} /></td>
                      <td className="td"><Remove label={`Remove price ${n + 1}`} onClick={() => c({ prices: dropAt(contract.prices, n) })} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Wrap>
            {contract.prices.length === 0 && <Empty>No flat prices found.</Empty>}
            <Add onClick={() => c({ prices: [...contract.prices, { item: '', unit_price: '' }] })}>Add a price</Add>
          </Section>

          <Section title="Tiered prices" hint="The tier a quantity falls in sets the price for every unit. Leave “to” blank for the last tier.">
            {contract.tiered.map((t, n) => (
              <div key={n} className="mb-4">
                <div className="flex items-center gap-2">
                  <div className="flex-1"><TextCell label={`Tiered item ${n + 1} name`} value={t.item} onChange={v => c({ tiered: setAt(contract.tiered, n, { item: v }) })} /></div>
                  <Remove label={`Remove tiered item ${n + 1}`} onClick={() => c({ tiered: dropAt(contract.tiered, n) })} />
                </div>
                <Wrap>
                  <table className="min-w-[360px]">
                    <thead><tr><Th right w="w-24">From qty</Th><Th right w="w-24">To qty</Th><Th right>Price (₹)</Th><Th w="w-20"><span className="sr-only">Remove</span></Th></tr></thead>
                    <tbody>
                      {t.tiers.map((x, k) => {
                        const setTier = (patch: Partial<typeof x>) => c({ tiered: setAt(contract.tiered, n, { tiers: setAt(t.tiers, k, patch) }) })
                        return (
                          <tr key={k}>
                            <td className="td"><NumCell kind="int" label={`${t.item} tier ${k + 1} from`} value={x.from_qty} onChange={v => setTier({ from_qty: v })} /></td>
                            <td className="td"><NumCell kind="int" optional label={`${t.item} tier ${k + 1} to`} value={x.to_qty} placeholder="no limit" onChange={v => setTier({ to_qty: v })} /></td>
                            <td className="td"><NumCell label={`${t.item} tier ${k + 1} price`} value={x.unit_price} onChange={v => setTier({ unit_price: v })} /></td>
                            <td className="td"><Remove label={`Remove ${t.item} tier ${k + 1}`} onClick={() => c({ tiered: setAt(contract.tiered, n, { tiers: dropAt(t.tiers, k) }) })} /></td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </Wrap>
                <Add onClick={() => c({ tiered: setAt(contract.tiered, n, { tiers: [...t.tiers, { from_qty: '', to_qty: '', unit_price: '' }] }) })}>Add a tier</Add>
              </div>
            ))}
            {contract.tiered.length === 0 && <Empty>No tiered prices found.</Empty>}
            <Add onClick={() => c({ tiered: [...contract.tiered, { item: '', tiers: [{ from_qty: '1', to_qty: '', unit_price: '' }] }] })}>Add a tiered item</Add>
          </Section>

          <Section title="Volume discounts" hint="Leave the item blank if the discount covers every item.">
            <Wrap>
              <table className="min-w-[520px]">
                <thead><tr><Th w="min-w-[120px]">Item</Th><Th w="w-40">Applies</Th><Th right w="w-24">Qty</Th><Th right w="w-20">Off (%)</Th><Th w="w-20"><span className="sr-only">Remove</span></Th></tr></thead>
                <tbody>
                  {contract.discounts.map((d, n) => (
                    <tr key={n}>
                      <td className="td"><TextCell label={`Discount ${n + 1} item`} placeholder="all items" value={d.item} onChange={v => c({ discounts: setAt(contract.discounts, n, { item: v }) })} /></td>
                      <td className="td">
                        <select className="cell" aria-label={`Discount ${n + 1} applies`} value={d.inclusive ? 'at' : 'above'}
                          onChange={e => c({ discounts: setAt(contract.discounts, n, { inclusive: e.target.value === 'at' }) })}>
                          <option value="above">Above</option><option value="at">At or above</option>
                        </select>
                      </td>
                      <td className="td"><NumCell kind="int" label={`Discount ${n + 1} quantity`} value={d.min_qty} onChange={v => c({ discounts: setAt(contract.discounts, n, { min_qty: v }) })} /></td>
                      <td className="td"><NumCell kind="pct" label={`Discount ${n + 1} percent`} value={d.percent} onChange={v => c({ discounts: setAt(contract.discounts, n, { percent: v }) })} /></td>
                      <td className="td"><Remove label={`Remove discount ${n + 1}`} onClick={() => c({ discounts: dropAt(contract.discounts, n) })} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Wrap>
            {contract.discounts.length === 0 && <Empty>No volume discount found.</Empty>}
            <Add onClick={() => c({ discounts: [...contract.discounts, { item: '', min_qty: '', inclusive: false, percent: '' }] })}>Add a discount</Add>
          </Section>

          <Section title="Fees" hint="Any fee not listed here is treated as not allowed.">
            <Wrap>
              <table className="min-w-[440px]">
                <thead><tr><Th>Fee</Th><Th w="w-44">Rule</Th><Th right w="w-28">Cap (₹)</Th><Th w="w-20"><span className="sr-only">Remove</span></Th></tr></thead>
                <tbody>
                  {contract.fees.map((f, n) => (
                    <tr key={n}>
                      <td className="td"><TextCell label={`Fee ${n + 1} name`} value={f.name} onChange={v => c({ fees: setAt(contract.fees, n, { name: v }) })} /></td>
                      <td className="td">
                        <select className="cell" aria-label={`Fee ${n + 1} rule`} value={f.mode}
                          onChange={e => c({ fees: setAt(contract.fees, n, { mode: e.target.value as FeeMode }) })}>
                          <option value="banned">Not allowed</option><option value="allowed">Allowed</option><option value="capped">Allowed up to</option>
                        </select>
                      </td>
                      <td className="td">{f.mode === 'capped'
                        ? <NumCell label={`Fee ${n + 1} cap`} value={f.max_amount} onChange={v => c({ fees: setAt(contract.fees, n, { max_amount: v }) })} />
                        : <span className="block text-right px-2 text-ink3 text-sm">–</span>}</td>
                      <td className="td"><Remove label={`Remove fee ${n + 1}`} onClick={() => c({ fees: dropAt(contract.fees, n) })} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Wrap>
            {contract.fees.length === 0 && <Empty>No fee rules found. Every fee on the invoice will be flagged.</Empty>}
            <Add onClick={() => c({ fees: [...contract.fees, { name: '', mode: 'banned', max_amount: '' }] })}>Add a fee rule</Add>
          </Section>

          <Section title="GST and service levels">
            <div className="grid grid-cols-2 gap-4">
              <Labelled label="GST rate in the contract (%)"><NumCell boxed optional kind="pct" label="Contract GST rate" value={contract.gst_percent} onChange={v => c({ gst_percent: v })} /></Labelled>
            </div>
            <div className="mt-5 pt-4 rule-t">
              <label className="flex items-center text-sm font-semibold -ml-2">
                <Check label="The contract has an SLA credit clause" checked={contract.sla.on} onChange={v => c({ sla: { ...contract.sla, on: v } })} />
                The contract has an SLA credit clause
              </label>
              {contract.sla.on && (
                <div className="mt-3 grid grid-cols-2 gap-4">
                  <Labelled label="Uptime target (%)"><NumCell boxed kind="pct" label="SLA uptime target" value={contract.sla.min_uptime} onChange={v => c({ sla: { ...contract.sla, min_uptime: v } })} /></Labelled>
                  <Labelled label="Credit if missed (%)"><NumCell boxed kind="pct" label="SLA credit percent" value={contract.sla.credit} onChange={v => c({ sla: { ...contract.sla, credit: v } })} /></Labelled>
                </div>
              )}
            </div>
          </Section>

          <Section title="Original text" hint="What we read. Open to compare with the tables.">
            <details className="rule-t py-2"><summary className="cursor-pointer text-sm font-semibold py-1">Contract</summary>
              <pre className="m-0 mt-2 max-h-72 overflow-auto whitespace-pre-wrap font-mono text-xs leading-5 text-ink2">{contractText}</pre></details>
            <details className="rule-t border-b border-rule py-2"><summary className="cursor-pointer text-sm font-semibold py-1">Invoice</summary>
              <pre className="m-0 mt-2 max-h-72 overflow-auto font-mono text-xs leading-5 text-ink2">{invoiceText}</pre></details>
          </Section>
        </div>
      </div>

      {/* ---------------- action bar ---------------- */}
      <div className="fixed inset-x-0 bottom-0 z-10 bg-surface border-t border-ink">
        <div className="mx-auto max-w-page px-4 sm:px-6 py-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button className="btn" onClick={onBack} disabled={busy}>Start over</button>
          <div className="flex-1 min-w-[200px] text-sm" aria-live="polite">
            {error ? <span className="text-high font-semibold">{error.message}</span>
              : issues.length > 0 ? <span className="text-high"><strong>{issues.length === 1 ? 'One thing to fix' : `${issues.length} things to fix`}.</strong> {issues[0]}.</span>
              : <span className="text-ink3">{info.backend === 'rules' ? 'Read with Rules.' : `Read by AI (${info.label}). Check the numbers.`} Nothing is stored.</span>}
          </div>
          <button className="btn btn-primary btn-lg" onClick={onAudit} disabled={issues.length > 0 || busy}>{busy ? 'Adding it up…' : 'Find overcharges'}</button>
        </div>
      </div>
    </div>
  )
}
