import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { aiNote } from './screens/Start'
import cleanAudit from './test/fixtures/clean-invoice.audit.json'
import cleanExtract from './test/fixtures/clean-invoice.extract.json'
import dispute from './test/fixtures/dispute.json'
import audit from './test/fixtures/overbilled-supplier.audit.json'
import extract from './test/fixtures/overbilled-supplier.extract.json'
import samples from './test/fixtures/samples.json'

const ok = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
const fail = (status: number, code: string, message: string) => Promise.resolve(new Response(JSON.stringify({ error: { code, message } }), { status }))
let calls: { url: string; body?: unknown }[]

function mockApi(overrides: Record<string, () => Promise<Response>> = {}, aiBackends: { name: string; label: string; external: boolean }[] = []) {
  calls = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const path = url.split('?')[0]
    calls.push({ url, body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body })
    if (overrides[path]) return overrides[path]()
    if (path === '/api/samples') return ok(samples)
    if (path === '/api/health') return ok({ status: 'ok', ocr: false, backends: { rules: true, ai: aiBackends.length > 0 }, ai_backends: aiBackends })
    if (path === '/api/samples/overbilled-supplier') return ok(extract)
    if (path === '/api/samples/clean-invoice') return ok(cleanExtract)
    if (path === '/api/audit') return ok(audit)
    if (path === '/api/dispute-email') return ok(dispute)
    return fail(404, 'not_found', 'nope')
  }))
}

beforeEach(() => { mockApi() })

describe('the whole flow', () => {
  it('sample data -> review -> results, with the exact total as the hero number', async () => {
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    expect(await screen.findByRole('heading', { name: 'Check what we read' })).toBeInTheDocument()
    expect(screen.getByLabelText('Line 2 rate')).toHaveValue('330.00')
    expect(screen.getByLabelText('Contract GST rate')).toHaveValue('18')

    await u.click(screen.getByRole('button', { name: 'Find overcharges' }))
    expect(await screen.findByRole('heading', { name: 'Found 5 problems.' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('hero')).toHaveTextContent('₹33,128.50'))
    expect(screen.getByRole('table', { name: 'How the total adds up' })).toHaveTextContent('₹28,075.00')
    expect(screen.getByRole('table', { name: 'How the total adds up' })).toHaveTextContent('₹5,053.50')

    const list = within(screen.getByRole('region', { name: /What's wrong/ })).getByRole('list')
    const first = within(list).getAllByRole('button')[0]
    expect(first).toHaveAttribute('aria-expanded', 'true')            // biggest finding open by default
    expect(first).toHaveTextContent('Billed twice')
    expect(first).toHaveTextContent('₹16,500.00')
    expect(screen.getAllByText('Contract says').length).toBe(1)
    expect(screen.getByText(/The contract doesn't cover this/)).toBeInTheDocument()   // duplicate: no clause, says so plainly
    await u.click(within(list).getAllByRole('button')[1])             // keyboard-reachable accordion
    expect(document.querySelector('mark')).toHaveTextContent('A discount of 10% applies to Widget A on orders above 100 units.')
  })

  it('what the user edits is what gets audited', async () => {
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    const rate = await screen.findByLabelText('Price 2 unit price')
    await u.clear(rate)
    await u.type(rate, '₹330')
    await u.tab()
    await u.click(screen.getByRole('button', { name: 'Find overcharges' }))
    await screen.findByRole('heading', { name: /Found/ })
    const sent = calls.find(c => c.url.startsWith('/api/audit'))!.body as { contract: { prices: { unit_price: string }[] } }
    expect(sent.contract.prices[1].unit_price).toBe('330')
  })

  it('blocks the audit and says why when a field is not a number', async () => {
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    const qty = await screen.findByLabelText('Line 1 quantity')
    await u.clear(qty); await u.type(qty, 'many')
    expect(qty).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Find overcharges' })).toBeDisabled()
    expect(screen.getByText(/One thing to fix/).parentElement).toHaveTextContent('Invoice line 1: quantity must be a number')
  })

  it('a clean invoice gets its own result, with nothing to dispute', async () => {
    mockApi({ '/api/audit': () => ok(cleanAudit) })
    const u = userEvent.setup()
    render(<App />)
    await u.click(await screen.findByRole('button', { name: /An invoice that follows the contract/ }))
    await u.click(await screen.findByRole('button', { name: 'Find overcharges' }))
    expect(await screen.findByRole('heading', { name: 'No problems found.' })).toBeInTheDocument()
    expect(screen.getByText(/We checked 2 invoice lines against 2 prices, 1 volume discount, 1 fee rule and GST at 18%\./)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Draft dispute email' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('hero')).not.toBeInTheDocument()
  })

  it('drafts the dispute email from the server and lets the user edit it', async () => {
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    await u.click(await screen.findByRole('button', { name: 'Find overcharges' }))
    await u.click(await screen.findByRole('button', { name: 'Draft dispute email' }))
    const body = await screen.findByLabelText('Email body')
    expect((body as HTMLTextAreaElement).value).toContain('₹33,128.50')
    expect(screen.getByText(/Overbilling on invoice INV-2026-0412/)).toBeInTheDocument()
    await u.type(body, ' Thanks.')
    expect((body as HTMLTextAreaElement).value).toMatch(/Thanks\.$/)
    expect(screen.getByRole('link', { name: 'Open in mail app' })).toHaveAttribute('href', expect.stringContaining('mailto:'))
  })
})

describe('failure states are designed, not default', () => {
  it('shows a plain message when the server cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => (url.startsWith('/api/samples/') ? Promise.reject(new TypeError('fail')) : ok(samples))))
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't reach the server")
    expect(screen.getByRole('button', { name: 'Try with sample data' })).toBeEnabled()  // can retry
  })

  it('shows the server message for a bad upload and keeps the user on the form', async () => {
    mockApi({ '/api/extract': () => fail(415, 'unsupported_type', 'Unsupported file type. Use a PDF, a PNG/JPEG image, or a text file.') })
    const u = userEvent.setup()
    render(<App />)
    const [cBtn, iBtn] = screen.getAllByRole('button', { name: 'Paste text instead' })
    await u.click(cBtn); await u.click(iBtn)
    const [c, i] = screen.getAllByRole('textbox')
    await u.type(c, 'contract'); await u.type(i, 'invoice')
    await u.click(screen.getByRole('button', { name: 'Read the documents' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Unsupported file type')
    expect(screen.getByRole('heading', { name: /Does the bill match/ })).toBeInTheDocument()
  })

  it('read button stays disabled until both documents are given', async () => {
    const u = userEvent.setup()
    render(<App />)
    const btn = screen.getByRole('button', { name: 'Read the documents' })
    expect(btn).toBeDisabled()
    const [cBtn] = screen.getAllByRole('button', { name: 'Paste text instead' })
    await u.click(cBtn)
    await u.type(screen.getAllByRole('textbox')[0], 'x')
    expect(btn).toBeDisabled()
  })

  it('tells the user when AI reading is not set up', async () => {
    const u = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(calls.some(c => c.url === '/api/health')).toBe(true))
    await u.click(screen.getByRole('radio', { name: 'AI' }))
    expect(await screen.findByText(/not set up on this server yet, so Rules will be used/)).toBeInTheDocument()
  })

  it('an audit error is shown in the action bar and the tables stay editable', async () => {
    mockApi({ '/api/audit': () => fail(429, 'rate_limited', 'Too many requests. Wait a minute and try again.') })
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    await u.click(await screen.findByRole('button', { name: 'Find overcharges' }))
    expect(await screen.findByText('Too many requests. Wait a minute and try again.')).toBeInTheDocument()
    expect(screen.getByLabelText('Line 1 quantity')).toBeEnabled()
  })
})


describe('AI mode is honest about where the text goes', () => {
  const local = { name: 'ollama', label: 'Ollama qwen2.5:3b', external: false }
  const hosted = { name: 'hosted', label: 'Gemini gemini-2.5-flash', external: true }

  it('wording for each setup', () => {
    expect(aiNote(null)).toMatch(/not set up on this server yet/)
    expect(aiNote([])).toMatch(/not set up on this server yet/)
    expect(aiNote([local])).toMatch(/Runs on a model on this server \(Ollama qwen2.5:3b\)\. Your text is not sent anywhere else/)
    expect(aiNote([hosted])).toMatch(/Sends the text of both documents to an outside service \(Gemini gemini-2.5-flash\)/)
    expect(aiNote([local, hosted])).toMatch(/Tries a model on this server first.*outside service/)
    expect(aiNote([hosted])).toMatch(/If it fails, Rules take over/)
    expect(aiNote([{ ...hosted, strategy: 'hybrid' }])).toMatch(/Sends only the clauses Rules could not read to an outside service/)
    expect(aiNote([{ ...local, strategy: 'hybrid' }])).toMatch(/most documents never reach it/)
  })

  it('shows the outside-service warning when the AI radio is chosen', async () => {
    mockApi({}, [hosted])
    const u = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(calls.some(c => c.url === '/api/health')).toBe(true))
    await u.click(screen.getByRole('radio', { name: 'AI' }))
    expect(await screen.findByText(/Sends the text of both documents to an outside service/)).toBeInTheDocument()
  })

  it('the review screen says which model read the documents', async () => {
    const ai = { ...extract, extraction_backend: 'ollama', extraction_label: 'Ollama qwen2.5:3b' }
    mockApi({ '/api/samples/overbilled-supplier': () => ok(ai) }, [local])
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    expect(await screen.findByText(/Read by AI \(Ollama qwen2.5:3b\)\. Check the numbers/)).toBeInTheDocument()
  })

  it('dropped terms from the AI show up as notes on the review screen', async () => {
    const ai = { ...extract, extraction_backend: 'ollama', warnings: ["Dropped price for 'Widget B': a number in it is not in the contract text."] }
    mockApi({ '/api/samples/overbilled-supplier': () => ok(ai) }, [local])
    const u = userEvent.setup()
    render(<App />)
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    expect(await screen.findByText(/Dropped price for 'Widget B'/)).toBeInTheDocument()
  })

  async function openEmail(backends: typeof local[]) {
    mockApi({}, backends)
    const u = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(calls.some(c => c.url === '/api/health')).toBe(true))
    await u.click(screen.getByRole('button', { name: 'Try with sample data' }))
    await u.click(await screen.findByRole('button', { name: 'Find overcharges' }))
    await u.click(await screen.findByRole('button', { name: 'Draft dispute email' }))
    await screen.findByLabelText('Email body')
    return u
  }

  it('offers email polishing only when an AI backend exists, and says where the text goes', async () => {
    await openEmail([])
    expect(screen.queryByLabelText(/Polish the wording with AI/)).not.toBeInTheDocument()
  })

  it('sends polish=true when ticked and reports a polished result', async () => {
    const u = await openEmail([hosted])
    expect(screen.getByText(/sends the email text to an outside service \(Gemini gemini-2.5-flash\)/i)).toBeInTheDocument()
    mockApi({ '/api/dispute-email': () => ok({ ...dispute, polished: true, warnings: [] }) }, [hosted])
    await u.click(screen.getByLabelText(/Polish the wording with AI/))
    await u.click(screen.getByRole('button', { name: 'Update' }))
    expect(await screen.findByText(/Reworded by AI/)).toBeInTheDocument()
    const sent = calls.filter(c => c.url.startsWith('/api/dispute-email')).at(-1)!.body as { polish: boolean }
    expect(sent.polish).toBe(true)
  })
})
