"""Template-based dispute email. Every number comes from the AuditResult; no LLM is involved
(an optional polish step arrives with the LLM backends in M5)."""
from __future__ import annotations

from ..audit.money import format_inr as inr
from ..schemas import AuditResult


def draft(result: AuditResult, *, vendor: str | None, invoice_no: str | None, invoice_date: str | None,
          contract_date: str | None = None, buyer: str | None = None, sender: str | None = None) -> tuple[str, str]:
    ref = f"invoice {invoice_no}" if invoice_no else "your invoice"
    if invoice_date:
        ref += f" dated {invoice_date}"
    subject = f"Overbilling on {ref}: credit of {inr(result.total_overcharge)} requested"

    n = len(result.findings)
    agreement = f"our agreement dated {contract_date}" if contract_date else "our agreement"
    out = [f"Dear {vendor or 'Accounts'} team,", ""]
    out.append(f"We checked {ref} against {agreement}. We found {n} problem{'s' if n != 1 else ''}, "
               f"which add up to {inr(result.total_overcharge)}.")
    out.append("")
    for i, f in enumerate(result.findings, 1):
        where = f"Line {f.line_id}" if f.line_id else "Invoice total"
        out.append(f"{i}. {where}: {f.explanation} (overcharge {inr(f.overcharge)})")
    out.append("")
    if result.gst_on_overcharges > 0:
        out.append(f"The {inr(result.findings_total)} above is before GST. A further {inr(result.gst_on_overcharges)} "
                   f"of GST was charged on the overbilled amounts.")
        out.append("")
    out.append(f"Please send a credit note for {inr(result.total_overcharge)} or a corrected invoice within 7 days. "
               f"If you read the contract differently on any point, tell us which clause and we will look at it again.")
    out += ["", "Regards,", sender or "[Your name]", buyer or "[Your company]"]
    return subject, "\n".join(out)
