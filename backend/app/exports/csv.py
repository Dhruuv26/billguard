from __future__ import annotations

import csv
import io

from ..schemas import AuditResult

HEADER = ["line", "type", "severity", "expected_inr", "billed_inr", "overcharge_inr", "explanation",
          "contract_says", "invoice_says"]


def safe(value) -> str:
    """Neutralise spreadsheet formula injection: text that starts with = + - @ is prefixed with a quote."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def findings_csv(result: AuditResult) -> str:
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(HEADER)
    for f in result.findings:
        wr.writerow([f.line_id or "invoice", f.type.value, f.severity.value, f.expected, f.billed, f.overcharge,
                     safe(f.explanation), safe(f.contract_source.text if f.contract_source else ""),
                     safe(f.invoice_source.text if f.invoice_source else "")])
    wr.writerow([])
    wr.writerow(["", "", "", "", "findings total", result.findings_total])
    wr.writerow(["", "", "", "", "GST on overcharges", result.gst_on_overcharges])
    wr.writerow(["", "", "", "", "total overcharge", result.total_overcharge])
    return buf.getvalue()
