import { useCallback, useEffect, useRef, useState } from 'react'
import { Logo } from './components/Logo'
import { api, ApiError } from './lib/api'
import { fromApi, problems, toApi, type ContractDraft, type InvoiceDraft } from './lib/draft'
import type { AiBackend, AuditRequest, AuditResult, ExtractResponse, SampleInfo } from './lib/types'
import { Results } from './screens/Results'
import { Review } from './screens/Review'
import { Start } from './screens/Start'

type Stage = 'start' | 'review' | 'results'
const STEPS: [Stage, string][] = [['start', 'Documents'], ['review', 'Check what we read'], ['results', 'Findings']]
const DEFAULT_SAMPLE = 'overbilled-supplier'

interface Loaded {
  contract: ContractDraft; invoice: InvoiceDraft; contractText: string; invoiceText: string
  info: { backend: string; label: string; fellBack: boolean; warnings: string[]; parse: Record<string, string> }
}

export default function App() {
  const [stage, setStage] = useState<Stage>('start')
  const [samples, setSamples] = useState<SampleInfo[]>([])
  const [aiBackends, setAiBackends] = useState<AiBackend[] | null>(null)
  const [busy, setBusy] = useState<null | 'sample' | 'extract' | 'audit'>(null)
  const [error, setError] = useState<{ from: 'sample' | 'extract' | 'audit'; err: ApiError } | null>(null)
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [result, setResult] = useState<{ res: AuditResult; req: AuditRequest } | null>(null)
  const first = useRef(true)

  useEffect(() => {
    api.samples().then(setSamples).catch(() => undefined)
    api.health().then(h => setAiBackends(h.ai_backends ?? [])).catch(() => undefined)
  }, [])

  // move focus to the new screen's heading so keyboard and screen-reader users land in the right place
  useEffect(() => {
    if (first.current) { first.current = false; return }
    window.scrollTo({ top: 0 })
    document.querySelector<HTMLElement>('main h1')?.focus()
  }, [stage])

  const accept = useCallback((r: ExtractResponse) => {
    const d = fromApi(r.contract, r.invoice)
    setLoaded({ ...d, contractText: r.contract_text, invoiceText: r.invoice_text,
      info: { backend: r.extraction_backend, label: r.extraction_label ?? r.extraction_backend, fellBack: r.fell_back, warnings: r.warnings, parse: r.parse } })
    setResult(null); setError(null); setStage('review')
  }, [])

  const run = async (kind: 'sample' | 'extract', job: () => Promise<ExtractResponse>) => {
    setBusy(kind); setError(null)
    try { accept(await job()) } catch (e) { setError({ from: kind, err: e as ApiError }) } finally { setBusy(null) }
  }

  const audit = async () => {
    if (!loaded || problems(loaded.contract, loaded.invoice).length) return
    setBusy('audit'); setError(null)
    try {
      const req = toApi(loaded.contract, loaded.invoice)
      const res = await api.audit(req, { backend: loaded.info.backend, fellBack: loaded.info.fellBack })
      setResult({ res, req }); setStage('results')
    } catch (e) { setError({ from: 'audit', err: e as ApiError }) } finally { setBusy(null) }
  }

  const restart = () => { setStage('start'); setLoaded(null); setResult(null); setError(null) }
  const stepIndex = STEPS.findIndex(s => s[0] === stage)

  return (
    <div className="min-h-screen flex flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-20 btn bg-surface">Skip to content</a>
      <header className="border-b border-ink bg-surface">
        <div className="mx-auto max-w-page px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <button className="flex items-center gap-2 bg-transparent border-0 cursor-pointer text-ink p-0" onClick={restart} aria-label="BillGuard, start over">
            <Logo />
            <span className="font-display text-lg font-semibold tracking-tight">BillGuard</span>
          </button>
          <nav aria-label="Progress">
            <ol className="m-0 p-0 list-none flex gap-4 text-sm">
              {STEPS.map(([key, label], i) => (
                <li key={key} aria-current={i === stepIndex ? 'step' : undefined}
                  className={`${i === stepIndex ? 'text-ink font-semibold border-b-2 border-accent' : 'text-ink3'} ${i === stepIndex ? '' : 'hidden sm:block'} pb-px`}>
                  <span className="num mr-1">{i + 1}</span>{label}
                </li>
              ))}
            </ol>
          </nav>
        </div>
      </header>

      <main id="main" className="flex-1 mx-auto w-full max-w-page px-4 sm:px-6 py-8 sm:py-12">
        <div className="margin-rule">
          {stage === 'start' && (
            <Start samples={samples} busy={busy === 'sample' || busy === 'extract' ? busy : null}
              error={error && error.from !== 'audit' ? { from: error.from, err: error.err } : null} aiBackends={aiBackends}
              onSample={id => run('sample', () => api.sample(id ?? DEFAULT_SAMPLE))}
              onExtract={form => run('extract', () => api.extract(form))} />
          )}
          {stage === 'review' && loaded && (
            <Review contract={loaded.contract} invoice={loaded.invoice} info={loaded.info}
              contractText={loaded.contractText} invoiceText={loaded.invoiceText}
              onContract={contract => setLoaded({ ...loaded, contract })} onInvoice={invoice => setLoaded({ ...loaded, invoice })}
              issues={problems(loaded.contract, loaded.invoice)} busy={busy === 'audit'}
              error={error?.from === 'audit' ? error.err : null} onBack={restart} onAudit={audit} />
          )}
          {stage === 'results' && result && loaded && (
            <Results result={result.res} request={result.req} contractText={loaded.contractText} invoiceText={loaded.invoiceText}
              onEdit={() => setStage('review')} onRestart={restart} aiBackends={aiBackends ?? []} />
          )}
        </div>
      </main>

      <footer className="border-t border-rule">
        <div className="mx-auto max-w-page px-4 sm:px-6 py-4 text-xs text-ink3 flex flex-wrap gap-x-6 gap-y-1">
          <span>Public demo. Use sample or made-up documents only.</span>
          <span>Calculations are plain arithmetic on the numbers in the tables. Nothing you upload is stored.</span>
        </div>
      </footer>
    </div>
  )
}
