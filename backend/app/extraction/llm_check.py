"""Smoke-test one AI backend on a contract and invoice, with no fallback, and compare it with Rules.

    python -m app.extraction.llm_check ollama
    python -m app.extraction.llm_check hosted [CONTRACT.txt INVOICE.txt]

Needs OLLAMA_URL (and a pulled model), or GEMINI_API_KEY / GROQ_API_KEY, in the environment.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from ..audit.engine import audit
from ..audit.money import format_inr as inr
from ..config import Settings
from . import router

SAMPLES = Path(__file__).resolve().parent.parent.parent / "data" / "samples"


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4) or argv[1] not in ("ollama", "hosted"):
        print(__doc__)
        return 2
    name = argv[1]
    ctext = Path(argv[2] if len(argv) == 4 else SAMPLES / "sample_contract.txt").read_text(encoding="utf-8")
    itext = Path(argv[3] if len(argv) == 4 else SAMPLES / "sample_invoice.txt").read_text(encoding="utf-8")
    s = Settings()
    router.configure(s)
    client = router.CLIENTS.get(name)
    if client is None:
        print(f"Not configured: backend '{name}'. Set OLLAMA_URL, or GEMINI_API_KEY / GROQ_API_KEY.")
        return 2
    ex = router.LlmExtractor(client)  # the model reads everything, so this really tests it (the app's hybrid may not need to)
    info = router.INFO[name]
    print(f"Backend: {ex.label}  ({'text is sent to a third party' if info.external else 'runs locally'})")

    t0 = time.perf_counter()
    try:
        c = ex.extract_contract(ctext)
        t1 = time.perf_counter()
        i = ex.extract_invoice(itext)
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {router.describe(exc)} {exc}. In the app this request would fall back to Rules.")
        return 1
    t2 = time.perf_counter()
    print(f"Contract read in {t1 - t0:.1f}s, invoice in {t2 - t1:.1f}s")
    print(f"  contract: {len(c.prices)} prices, {len(c.tiered)} tiered, {len(c.volume_discounts)} discounts, "
          f"{len(c.fee_rules)} fee rules, GST {c.gst_percent}, SLA {'yes' if c.sla else 'no'}")
    print(f"  invoice:  {len(i.lines)} lines, subtotal {i.subtotal}, tax {i.tax_amount}, total {i.grand_total}, uptime {i.reported_uptime_percent}")
    for w in ex.warnings:
        print(f"  warning: {w}")
    for u in c.unparsed:
        print(f"  unread:  {u}")

    rules = router.get_extractor("rules")
    mine = audit(c, i)
    ref = audit(rules.extract_contract(ctext), rules.extract_invoice(itext))
    print(f"\nTotal overcharge  {ex.name}: {inr(mine.total_overcharge)}   rules: {inr(ref.total_overcharge)}")
    key = lambda r: sorted((f.type.value, f.line_id, str(f.overcharge)) for f in r.findings)  # noqa: E731
    print("Same findings as Rules." if key(mine) == key(ref) else f"Findings differ:\n  {ex.name}: {key(mine)}\n  rules:  {key(ref)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
