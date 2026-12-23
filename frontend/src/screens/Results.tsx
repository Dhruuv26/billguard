import { useEffect, useState } from 'react'
import { Dialog } from '../components/Dialog'
import { Loader } from '../components/Loader'
import { Money } from '../components/Money'
import { Notice } from '../components/Notice'
import { SeverityTag } from '../components/SeverityTag'
import { Snippet } from '../components/Snippet'
import { api, ApiError } from '../lib/api'
import { useCountUp } from '../lib/hooks'
import { plural } from '../lib/inr'
import { TYPE_LABEL } from '../lib/labels'
import type { AiBackend, AuditRequest, AuditResult, DisputeResponse, Finding, FindingType } from '../lib/types'

/** "2 invoice lines against 2 prices, 1 volume discount and GST at 18%" */
function checkedSummary(req: AuditRequest): string {
  const c = req.contract
  const parts = [
    c.prices.length + c.tiered.length > 0 && plural(c.prices.length + c.tiered.length, 'price'),
    c.volume_discounts.length > 0 && plural(c.volume_discounts.length, 'volume discount'),
    c.fee_rules.length > 0 && plural(c.fee_rules.length, 'fee rule'),
    c.gst_percent && `GST at ${Number(c.gst_percent)}%`,
    c.sla && 'the SLA credit',
  ].filter(Boolean) as string[]
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0] ?? 'the terms you entered'
  return `We checked ${plural(req.invoice.lines.length, 'invoice line')} against ${list}.`
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const NO_CLAUSE: Partial<Record<FindingType, string>> = {
  duplicate_line: "The contract doesn't cover this. A repeated line is a billing mistake, not a clause.",
  unauthorized_fee: "The contract doesn't list this fee, so it isn't payable.",
  arithmetic_error: 'No clause involved. This is a sum that does not add up.',
  tax_error: "The contract's GST rate applies. See the GST rate in the tables.",
}

function Side({ title, amountLabel, amount, text, source, fallback }: {
  title: string; amountLabel: string; amount: string; text: string; source?: Finding['contract_source']; fallback: string
}) {
  return (
    <div className="border border-rule bg-paper p-3 min-w-0">
      <p className="eyebrow">{title}</p>
      <p className="mt-1 text-sm">{amountLabel} <Money value={amount} className="font-medium" /></p>
      <div className="mt-2 pt-2 rule-t">
        {source ? <Snippet text={text} source={source} /> : <p className="text-xs text-ink3">{fallback}</p>}
      </div>
    </div>
  )
}

function FindingRow({ f, n, open, onToggle, contractText, invoiceText }: {
  f: Finding; n: number; open: boolean; onToggle: () => void; contractText: string; invoiceText: string
}) {
  const id = `finding-${n}`
  return (
    <li className="rule-b rowin" style={{ animationDelay: `${n * 70}ms` }}>
      <button type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}
        className="w-full grid grid-cols-[auto_1fr_auto] items-center gap-x-4 gap-y-1 text-left bg-transparent border-0 cursor-pointer px-2 py-3 hover:bg-accentsoft">
        <SeverityTag severity={f.severity} />
        <span className="min-w-0">
          <span className="font-semibold">{TYPE_LABEL[f.type]}</span>
          <span className="text-ink3 text-sm"> · {f.line_id ? `line ${f.line_id}` : 'whole invoice'}</span>
        </span>
        <Money value={f.overcharge} className="text-lg" />
      </button>
      {open && (
        <div id={id} className="px-2 pb-5 pt-1 sm:pl-[88px]">
          <p className="max-w-[68ch] text-ink2">{f.explanation}</p>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <Side title="Contract says" amountLabel="Should be" amount={f.expected} text={contractText} source={f.contract_source}
              fallback={NO_CLAUSE[f.type] ?? 'No single line says this.'} />
            <Side title="Invoice says" amountLabel="Billed" amount={f.billed} text={invoiceText} source={f.invoice_source}
              fallback="This comes from the invoice totals, not a single line." />
          </div>
        </div>
      )}
    </li>
  )
}

export function Results({ result, request, contractText, invoiceText, onEdit, onRestart, aiBackends }: {
  result: AuditResult; request: AuditRequest; contractText: string; invoiceText: string; onEdit: () => void; onRestart: () => void; aiBackends: AiBackend[]
}) {
  const n = result.findings.length
  const hero = useCountUp(result.total_overcharge)
  const [openId, setOpenId] = useState<number | null>(n ? 0 : null)
  const [email, setEmail] = useState(false)
  const [exportError, setExportError] = useState<ApiError | null>(null)
  const [busyFile, setBusyFile] = useState<'csv' | 'pdf' | null>(null)
  useEffect(() => { setOpenId(n ? 0 : null) }, [result, n])

  const save = async (kind: 'csv' | 'pdf') => {
    setBusyFile(kind); setExportError(null)
    try { download(await api.exportFile(kind, request), `billguard-${kind === 'csv' ? 'findings.csv' : 'report.pdf'}`) }
    catch (e) { setExportError(e as ApiError) }
    finally { setBusyFile(null) }
  }

  return (
    <div>
      <p className="eyebrow mb-3">Step 3 of 3</p>
      <div className="grid gap-8 lg:grid-cols-[1.35fr_1fr] items-end">
        <div>
          {n > 0 ? (
            <>
              <h1 tabIndex={-1} className="text-xl">Found {plural(n, 'problem')}.</h1>
              <p className="mt-6 text-ink2">You were overbilled</p>
              <p className="num text-hero font-medium text-accent leading-none mt-1" aria-label={`${hero}`} data-testid="hero">{hero}</p>
            </>
          ) : (
            <>
              <h1 tabIndex={-1} className="text-2xl">No problems found.</h1>
              <p className="mt-4 text-ink2 max-w-[48ch]">Every line on this invoice follows the contract terms you checked. Nothing to dispute.</p>
              <p className="mt-2 text-sm text-ink3 max-w-[60ch]">{checkedSummary(request)}</p>
            </>
          )}
        </div>
        {n > 0 && (
          <table className="text-sm self-end" aria-label="How the total adds up">
            <tbody>
              <tr><th scope="row" className="py-2 text-left font-normal text-ink2 border-b border-rule">Overcharges found</th><td className="py-2 text-right border-b border-rule"><Money value={result.findings_total} /></td></tr>
              <tr><th scope="row" className="py-2 text-left font-normal text-ink2 border-b border-rule">GST paid on those</th><td className="py-2 text-right border-b border-rule"><Money value={result.gst_on_overcharges} /></td></tr>
              <tr><th scope="row" className="py-2 text-left font-semibold border-b-2 border-ink">Total to claim back</th><td className="py-2 text-right font-semibold border-b-2 border-ink"><Money value={result.total_overcharge} /></td></tr>
            </tbody>
          </table>
        )}
      </div>

      <div className="mt-8 flex flex-wrap gap-3 items-center">
        {n > 0 && <button className="btn btn-primary" onClick={() => setEmail(true)}>Draft dispute email</button>}
        <button className="btn" onClick={() => save('csv')} disabled={busyFile !== null}>{busyFile === 'csv' ? 'Preparing…' : 'Download CSV'}</button>
        <button className="btn" onClick={() => save('pdf')} disabled={busyFile !== null}>{busyFile === 'pdf' ? 'Preparing…' : 'Download PDF report'}</button>
        <span className="flex-1" />
        <button className="btn btn-quiet" onClick={onEdit}>Edit the tables</button>
        <button className="btn btn-quiet" onClick={onRestart}>Start over</button>
      </div>
      {exportError && <div className="mt-4"><Notice kind="error" title="Couldn't make the file">{exportError.message}</Notice></div>}

      {n > 0 && (
        <section className="mt-10" aria-labelledby="findings-h">
          <h2 id="findings-h" className="text-lg mb-2">What's wrong, biggest first</h2>
          <ul className="m-0 p-0 list-none border-t border-ink">
            {result.findings.map((f, i) => (
              <FindingRow key={i} f={f} n={i} open={openId === i} onToggle={() => setOpenId(openId === i ? null : i)}
                contractText={contractText} invoiceText={invoiceText} />
            ))}
          </ul>
        </section>
      )}

      {result.notes.length > 0 && (
        <section className="mt-10 max-w-[72ch]">
          <details>
            <summary className="cursor-pointer font-semibold text-sm py-1">Also noticed ({result.notes.length}). Not counted as overcharges.</summary>
            <ul className="mt-2 pl-5 text-sm text-ink2 list-disc">{result.notes.map(x => <li key={x} className="py-0.5">{x}</li>)}</ul>
          </details>
        </section>
      )}

      <EmailDialog open={email} onClose={() => setEmail(false)} request={request} aiBackends={aiBackends} />
    </div>
  )
}

function EmailDialog({ open, onClose, request, aiBackends }: { open: boolean; onClose: () => void; request: AuditRequest; aiBackends: AiBackend[] }) {
  const [buyer, setBuyer] = useState('')
  const [sender, setSender] = useState('')
  const [draft, setDraft] = useState<DisputeResponse | null>(null)
  const [body, setBody] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [polish, setPolish] = useState(false)
  const outside = aiBackends.find(b => b.external)

  const generate = async () => {
    setBusy(true); setError(null)
    try {
      const d = await api.dispute({ ...request, buyer: buyer || undefined, sender: sender || undefined, polish })
      setDraft(d); setBody(d.body)
    } catch (e) { setError(e as ApiError) } finally { setBusy(false) }
  }
  useEffect(() => { if (open && !draft) void generate() }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  const copy = async () => {
    try { await navigator.clipboard.writeText(`Subject: ${draft?.subject}\n\n${body}`); setCopied(true); setTimeout(() => setCopied(false), 2000) }
    catch { setError(new ApiError('clipboard', "Couldn't copy. Select the text and copy it by hand.")) }
  }
  const mailto = draft ? `mailto:?subject=${encodeURIComponent(draft.subject)}&body=${encodeURIComponent(body)}` : '#'

  return (
    <Dialog open={open} onClose={onClose} title="Dispute email">
      {busy && !draft ? <Loader label="Drafting the email" /> : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] items-end">
            <label><span className="eyebrow block mb-1">Your company</span><input className="input" value={buyer} onChange={e => setBuyer(e.target.value)} /></label>
            <label><span className="eyebrow block mb-1">Your name</span><input className="input" value={sender} onChange={e => setSender(e.target.value)} /></label>
            <button className="btn" onClick={generate} disabled={busy}>Update</button>
          </div>
          {aiBackends.length > 0 && (
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1 h-4 w-4 accent-[var(--accent)]" checked={polish} onChange={e => setPolish(e.target.checked)} />
              <span>Polish the wording with AI, then press Update.
                <span className="block text-ink3">{outside ? `This sends the email text to an outside service (${outside.label}).` : 'Runs on a model on this server.'} Every number is checked afterwards and the rewrite is thrown away if any changed.</span></span>
            </label>
          )}
          {error && <Notice kind="error">{error.message}</Notice>}
          {draft && (
            <>
              <p className="text-sm"><span className="eyebrow mr-2">Subject</span>{draft.subject}</p>
              <label className="block"><span className="sr-only">Email body</span>
                <textarea className="input font-mono text-xs leading-5 h-72" value={body} onChange={e => setBody(e.target.value)} /></label>
              {draft.polished && <Notice kind="info">Reworded by AI. Every amount, date and line number was checked and is unchanged.</Notice>}
              {draft.warnings.map(w => <Notice key={w} kind="info">{w}</Notice>)}
              <div className="flex flex-wrap gap-3">
                <button className="btn btn-primary" onClick={copy}>{copied ? 'Copied' : 'Copy email'}</button>
                <a className="btn" href={mailto}>Open in mail app</a>
              </div>
              <p className="text-xs text-ink3">Read it once before sending. Edit anything above, it won't be changed when you press Copy.</p>
            </>
          )}
        </div>
      )}
    </Dialog>
  )
}
