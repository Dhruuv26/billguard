"""Quick manual run: python -m app.cli CONTRACT.txt INVOICE.txt"""
from __future__ import annotations

import sys
from pathlib import Path

from .audit.engine import audit
from .audit.money import format_inr as inr
from .extraction.rules import RulesExtractor


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: python -m app.cli CONTRACT.txt INVOICE.txt")
        return 2
    ex = RulesExtractor()
    contract = ex.extract_contract(Path(argv[1]).read_text(encoding="utf-8"))
    invoice = ex.extract_invoice(Path(argv[2]).read_text(encoding="utf-8"))
    res = audit(contract, invoice, backend=ex.name)
    n = len(res.findings)
    print(f"Found {n} problem{'s' if n != 1 else ''}. You were overbilled {inr(res.total_overcharge)}.\n")
    for f in res.findings:
        where = f"line {f.line_id}" if f.line_id else "invoice"
        print(f"[{f.severity.value:6}] {f.type.value:20} {where:8} {inr(f.overcharge):>14}  {f.explanation}")
    print(f"\nFindings {inr(res.findings_total)} + GST on them {inr(res.gst_on_overcharges)}")
    for note in res.notes:
        print(f"note: {note}")
    for clause in contract.unparsed:
        print(f"unparsed contract clause: {clause}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
