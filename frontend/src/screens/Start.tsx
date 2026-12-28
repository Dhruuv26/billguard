import { useRef, useState } from 'react'
import { Loader } from '../components/Loader'
import { Notice } from '../components/Notice'
import { Segmented } from '../components/Segmented'
import type { ApiError } from '../lib/api'
import type { AiBackend, SampleInfo } from '../lib/types'

interface Doc { file: File | null; text: string; paste: boolean }
const EMPTY: Doc = { file: null, text: '', paste: false }
const ready = (d: Doc) => (d.paste ? d.text.trim().length > 0 : d.file !== null)
const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)

function DocInput({ label, doc, onChange, disabled }: { label: string; doc: Doc; onChange: (d: Doc) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const id = `doc-${label.toLowerCase()}`
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <label htmlFor={id} className="eyebrow">{label}</label>
        <button type="button" className="btn btn-quiet min-h-0 h-6 text-xs" disabled={disabled}
          onClick={() => onChange({ ...doc, paste: !doc.paste })}>
          {doc.paste ? 'Upload a file instead' : 'Paste text instead'}
        </button>
      </div>
      {doc.paste ? (
        <textarea id={id} className="input mt-1 h-36 font-mono text-xs" value={doc.text} disabled={disabled}
          placeholder={`Paste the ${label.toLowerCase()} text here`} onChange={e => onChange({ ...doc, text: e.target.value })} />
      ) : (
        <div
          onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
          onDrop={e => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) onChange({ ...doc, file: f }) }}
          className={`mt-1 border px-4 py-3 flex items-center justify-between gap-3 ${over ? 'border-accent bg-accentsoft' : 'border-strong bg-paper'}`}>
          <div className="min-w-0 text-sm">
            {doc.file
              ? <><p className="font-semibold truncate">{doc.file.name}</p><p className="text-ink3 text-xs">{kb(doc.file.size)}</p></>
              : <p className="text-ink3">Drop a PDF, photo or text file here</p>}
          </div>
          <button type="button" className="btn shrink-0" disabled={disabled} onClick={() => input.current?.click()}>
            {doc.file ? 'Replace' : 'Choose file'}
          </button>
          <input id={id} ref={input} type="file" className="sr-only" tabIndex={-1} disabled={disabled}
            accept=".pdf,.png,.jpg,.jpeg,.txt,application/pdf,image/png,image/jpeg,text/plain"
            onChange={e => { const f = e.target.files?.[0]; if (f) onChange({ ...doc, file: f }) }} />
        </div>
      )}
    </div>
  )
}

/** Plain words about what AI reading means for the user's data. */
export function aiNote(backends: AiBackend[] | null): string {
  if (backends === null || backends.length === 0) return 'AI reading is not set up on this server yet, so Rules will be used.'
  const outside = backends.filter(b => b.external)
  const local = backends.filter(b => !b.external)
  const hybrid = backends.every(b => b.strategy === 'hybrid')
  const what = hybrid ? 'only the clauses Rules could not read' : 'the text of both documents'
  const where = outside.length === 0
    ? `Runs on a model on this server (${local[0].label}). Your text is not sent anywhere else.`
    : local.length === 0
      ? `Sends ${what} to an outside service (${outside[0].label}).`
      : `Tries a model on this server first (${local[0].label}). If that is down, it sends ${what} to an outside service (${outside[0].label}).`
  const how = hybrid
    ? 'Rules read the documents first and the AI only handles what they miss, so most documents never reach it.'
    : 'Slower than Rules, and better with unusual wording or layouts.'
  return `${where} ${how} If it fails, Rules take over.`
}

function FileHelp() {
  return (
    <details className="mb-5 border-y border-rule py-2 text-sm">
      <summary className="cursor-pointer font-semibold py-1">What files work?</summary>
      <ul className="mt-2 mb-3 pl-5 list-disc text-ink2 space-y-1">
        <li>PDF, PNG, JPEG or plain text, up to 5 MB each. On this demo, PDFs can have 10 pages, and only the first 2 pages of a scan are read.</li>
        <li>Invoice: one row per item, with description, quantity, rate and amount in that order.</li>
        <li>Contract: plain sentences such as “Widget A: ₹500 per unit”, “10% discount on orders above 100 units” or “GST at 18%”.</li>
        <li>Not read reliably: prices in a table, prices with no unit (“Widget A @ ₹500”) and percentage late fees.</li>
        <li>Check the next screen, where you can fix or add anything that was missed.</li>
      </ul>
      <p className="text-ink3">
        Try the upload with these:{' '}
        <a className="underline text-accent" href="/examples/example-contract.txt" download>example contract</a> and{' '}
        <a className="underline text-accent" href="/examples/example-invoice.txt" download>example invoice</a>.
      </p>
    </details>
  )
}

export function Start({ samples, busy, error, aiBackends, onSample, onExtract }: {
  samples: SampleInfo[]; busy: null | 'sample' | 'extract'; error: { from: 'sample' | 'extract'; err: ApiError } | null; aiBackends: AiBackend[] | null
  onSample: (id?: string) => void; onExtract: (form: FormData) => void
}) {
  const [contract, setContract] = useState<Doc>(EMPTY)
  const [invoice, setInvoice] = useState<Doc>(EMPTY)
  const [mode, setMode] = useState<'rules' | 'ai'>('rules')

  const submit = () => {
    const f = new FormData()
    f.set('mode', mode)
    contract.paste ? f.set('contract_text', contract.text) : f.set('contract', contract.file as File)
    invoice.paste ? f.set('invoice_text', invoice.text) : f.set('invoice', invoice.file as File)
    onExtract(f)
  }

  return (
    <div className="grid gap-10 lg:grid-cols-[1.05fr_1fr] lg:gap-16 items-start">
      <section aria-labelledby="start-h">
        <p className="eyebrow mb-3">Contract against invoice</p>
        <h1 id="start-h" tabIndex={-1} className="text-2xl max-w-[16ch]">Does the bill match the deal you signed?</h1>
        <p className="mt-4 text-ink2 max-w-[46ch]">
          Give BillGuard a vendor contract and an invoice. It lists every place the bill breaks the contract, adds up the overcharge in rupees, and drafts the email to dispute it.
        </p>
        {busy === 'sample' ? <Loader label="Opening the sample" /> : (
          <div className="mt-8">
            <button className="btn btn-primary btn-lg" onClick={() => onSample()} disabled={busy !== null}>Try with sample data</button>
            <p className="mt-2 text-sm text-ink3">One click. No signup, nothing to upload.</p>
            {error?.from === 'sample' && <div className="mt-4 max-w-md"><Notice kind="error" title="Couldn't open the sample">{error.err.message}</Notice></div>}
            {samples.length > 1 && (
              <div className="mt-8">
                <p className="eyebrow mb-1">Other samples</p>
                <ul className="m-0 p-0 list-none">
                  {samples.map(s => (
                    <li key={s.id} className="rule-t last:border-b last:border-rule">
                      <button className="w-full text-left py-3 pr-2 bg-transparent border-0 cursor-pointer group" onClick={() => onSample(s.id)} disabled={busy !== null}>
                        <span className="block font-semibold text-sm group-hover:text-accent">{s.title}</span>
                        <span className="block text-sm text-ink3">{s.blurb}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        <p className="mt-8 text-sm text-ink3 max-w-[52ch]">
          Prices are worked out by plain arithmetic, never by an AI. Files are read in memory and not stored.
        </p>
      </section>

      <section aria-labelledby="form-h" className="panel p-5 lg:p-6">
        <h2 id="form-h" className="text-lg mb-2">Your documents</h2>
        <FileHelp />
        {busy === 'extract' ? <Loader label="Reading the documents" detail="Scans and photos take a few seconds longer." /> : (
          <form className="space-y-5" onSubmit={e => { e.preventDefault(); if (ready(contract) && ready(invoice)) submit() }}>
            <DocInput label="Contract" doc={contract} onChange={setContract} disabled={busy !== null} />
            <DocInput label="Invoice" doc={invoice} onChange={setInvoice} disabled={busy !== null} />
            <div>
              <Segmented label="How to read them" value={mode} onChange={setMode}
                options={[{ value: 'rules', label: 'Rules' }, { value: 'ai', label: 'AI' }]} />
              <p className="mt-2 text-sm text-ink3 max-w-[48ch]">
                {mode === 'rules'
                  ? 'Instant, and works offline. Reads the usual contract wording and tidy tables.'
                  : aiNote(aiBackends)}
              </p>
            </div>
            {error?.from === 'extract' && <Notice kind="error" title="Couldn't read those documents">{error.err.message}</Notice>}
            <button type="submit" className="btn btn-primary btn-lg w-full" disabled={!ready(contract) || !ready(invoice)}>Read the documents</button>
          </form>
        )}
      </section>
    </div>
  )
}
