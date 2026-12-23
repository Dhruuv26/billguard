# BillGuard

**Does the bill match the deal you signed?** BillGuard reads a vendor contract and an invoice, lists every place the bill
breaks the contract, adds up the overcharge in rupees, and drafts the dispute email.

<!-- After deploying, add:  Live demo: https://YOUR-SERVICE.onrender.com   (free tier: the first visit can take about a minute) -->
<!-- After pushing, add:    ![ci](https://github.com/YOUR-USERNAME/billguard/actions/workflows/ci.yml/badge.svg) -->

![Results screen: ₹33,128.50 overbilled, with findings and source text](docs/screenshots/results.png)

<!-- GIF placeholder: record "Try with sample data → check → findings → email" and save as docs/demo.gif, then
     ![demo](docs/demo.gif) -->

| | |
|---|---|
| ![Start screen](docs/screenshots/start.png) | ![Review screen with editable terms](docs/screenshots/review.png) |

## The problem

Companies negotiate prices and discounts, then invoices quietly drift: a volume discount is skipped, an old rate is used,
a "handling charge" appears, a line is billed twice, an SLA credit is never applied. Checking every bill against every
contract by hand is tedious, so often nobody does.

## How it works

1. Upload a contract and an invoice (text, PDF, photo), or click **Try with sample data**.
2. Check the extracted terms and lines in editable tables.
3. A deterministic Python audit compares them and shows each overcharge with the contract and invoice text side by side.
4. Draft the dispute email, or export CSV / PDF.

**An AI model may only read text. It never does arithmetic and never decides what is an overcharge.**

```mermaid
flowchart LR
  U[Contract + invoice] --> L[Loader: text / pdfplumber / Tesseract]
  L --> R[Rules extractor]
  R -->|clauses Rules could not read, AI mode only| M[Ollama / Gemini / Groq]
  M --> G[Grounding check: every number must be in the quoted sentence]
  R --> T[(Terms + lines)]
  G --> T
  T --> V[Review screen: user edits]
  V --> A[Audit engine: pure Decimal Python]
  A --> F[Findings, total, email, CSV, PDF]
```

Uploads are processed in memory and never stored. There is no database.

## Supported clause types (v1)

1. Flat unit price per item
2. Volume discount (percentage above, or from, a quantity)
3. Tiered pricing (the tier a quantity falls in prices every unit)
4. Allowed, capped or forbidden fees (a fee the contract does not list is flagged)
5. GST rate
6. SLA credit (uptime below X% means Y% credit)

It detects: wrong unit price, discount missed or too small, unauthorised or excess fee, duplicate line, line or total
arithmetic error, GST error, and missing SLA credit.

## Evaluation

300 synthetic contract/invoice pairs with injected, labelled errors. Bugs were found and fixed using the first 30, so the
figures below are from the **other 270**. Local model: qwen2.5:3b via Ollama.

| Metric | Rules (default) | Hybrid AI + Rules |
|---|---|---|
| Clause extraction accuracy | 85.7% | **96.2%** |
| Invoice line extraction accuracy | 100% | 100% |
| Detection recall | 93.2% | **97.0%** |
| Detection precision | **100%** | 98.6% |
| Total overcharge exactly right | 90.7% | **94.4%** |
| Clean invoices wrongly flagged | **0%** | 1.8% |
| Average time per pair | **3.8 ms** | 1.6 s |

![Rules against hybrid, by clause type and error type](docs/evaluation.png)

The hybrid finds 14 more real errors and raises 5 false alarms (all "discount not applied"). Rules stays the default.

**Why a hybrid:** on the first 30 pairs, the model reading everything itself scored 49.5% clause accuracy and 61.5%
precision, took 12.7 s a pair and failed on 6 of 30. So the model is now shown only the clauses Rules could not read, and
each number it returns must appear in the sentence it quotes.

The audit engine run on the true terms (an "oracle" extractor) scores 100% on all of these, so every loss above is
extraction.

## Limitations

- **All numbers are on synthetic documents** from a generator written alongside the rules. Real contracts will likely score lower.
- English only; six clause types; one SLA level per contract.
- Rules does not read percentage fees ("late fee 2% a month"), price schedules drawn as tables, prices without a unit
  ("Widget @ ₹500"), price-first tier sentences, or a "Net Payable" total label. AI mode recovers some of these, not tiers reliably.
- OCR was tested on clean rendered images. Phone photos will be worse: check the review screen.
- GST on overcharged amounts uses the contract's rate, even if the invoice charged a higher one.
- The per-IP rate limit trusts the proxy's forwarded address, which a determined client can spoof.
- Hosted AI (Gemini/Groq) was tested only against mocked responses, never the live services.

## Local setup

Needs Python 3.12+, Node 22+, and Tesseract for scans (optional).

```bash
cd backend
pip install -r requirements-dev.txt
uvicorn app.main:app --reload          # API on http://localhost:8000/docs

cd frontend                            # second terminal
npm install && npm run dev             # http://localhost:5173
```

Single process, as deployed: `cd frontend && npm run build`, then
`cd ../backend && STATIC_DIR=../frontend/dist uvicorn app.main:app`
(PowerShell: `$env:STATIC_DIR="../frontend/dist"` on its own line first). Or with Docker:
`docker build -t billguard . && docker run -p 8000:8000 billguard`.

Tests: `pytest` in `backend/`, `npm test` in `frontend/`.

### AI mode (optional)

| Variable | Default | |
|---|---|---|
| `OLLAMA_URL` | unset | e.g. `http://localhost:11434`. Text stays on your machine |
| `OLLAMA_MODEL` | `qwen2.5:3b` | |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | unset | hosted free tiers. **Unclear clauses are sent to the provider** |
| `HOSTED_PROVIDER` | `auto` | `gemini`, `groq`, `auto` |
| `AI_STRATEGY` | `hybrid` | `llm` makes the model read everything (for benchmarking) |

If a model is down, slow or rate-limited, Rules take over and the page says so.

Other settings: `MAX_UPLOAD_MB` (5), `MAX_PDF_PAGES` (20), `MAX_OCR_PAGES` (5), `RATE_LIMIT_PER_MIN` (60), `CORS_ORIGINS`.

### Reproduce the benchmark

```bash
cd backend
python -m synth.generate --n 300 --out synth/out --seed 42
python -m app.extraction.llm_check ollama                             # quick model check
python -m synth.evaluate --backends oracle,rules,ollama --skip 30     # about 20 minutes with a small local model
python -m synth.diagnose ollama --fp                                  # inspect false findings
```

## Deploy for free (Render)

One Docker container serves the web app and the API. Render's free web service sleeps after 15 idle minutes (about a
minute to wake) and has 512 MB RAM. Check the current terms before relying on it.
(Hugging Face Docker Spaces are not used: they now need a paid plan.)

1. Push this folder to a new GitHub repository.
2. On [render.com](https://render.com), sign in with GitHub, choose **New → Blueprint**, pick the repository and apply
   `render.yaml`. Confirm the instance type says **Free**. Leave `GEMINI_API_KEY` empty for Rules only.
3. In the new service: **Settings → Deploy Hook**, copy the URL.
4. In GitHub: **Settings → Secrets and variables → Actions → New repository secret**, name `RENDER_DEPLOY_HOOK_URL`.
5. Push to `main`. CI lints, tests, builds the image, smoke-tests it, then triggers the deploy.
6. Check it: `sh scripts/smoke.sh https://YOUR-SERVICE.onrender.com`

The public demo is for sample or made-up documents only. Ollama is not available there.

## Resume line

> Built BillGuard, a contract-vs-invoice auditor (FastAPI, React, Docker) with deterministic price math and hybrid
> rules + local-LLM extraction; on 270 held-out synthetic pairs, raised error-detection recall from 93.2% to 97.0% at
> 98.6% precision.
