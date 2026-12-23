"""Audit entry point: runs every check and totals the overcharge."""
from __future__ import annotations

from decimal import Decimal

from ..schemas import AuditResult, ContractTerms, FindingType, Invoice
from .checks import (
    HUNDRED,
    ZERO,
    Ctx,
    check_duplicates,
    check_lines,
    check_sla,
    check_totals,
)
from .money import q


def audit(contract: ContractTerms, invoice: Invoice, backend: str = "", fell_back: bool = False) -> AuditResult:
    ctx = Ctx(contract, invoice)
    findings = []
    findings += check_duplicates(ctx)  # must run first: duplicates are skipped by later checks
    findings += check_lines(ctx)
    findings += check_totals(ctx)
    findings += check_sla(ctx)
    findings.sort(key=lambda f: f.overcharge, reverse=True)  # stable: ties keep check order

    findings_total = sum((f.overcharge for f in findings), ZERO)

    # GST was also paid on every overbilled line amount (not on tax/total errors themselves).
    rate = contract.gst_percent if contract.gst_percent is not None else invoice.tax_percent
    gst_on: Decimal = ZERO
    if rate is not None and invoice.tax_amount is not None and invoice.tax_amount > 0:
        taxed = sum(
            (f.overcharge for f in findings
             if f.type != FindingType.TAX_ERROR
             and not (f.type == FindingType.ARITHMETIC_ERROR and f.line_id is None)),
            ZERO,
        )
        gst_on = q(taxed * rate / HUNDRED)

    return AuditResult(
        findings=findings,
        findings_total=q(findings_total),
        gst_on_overcharges=gst_on,
        total_overcharge=q(findings_total + gst_on),
        notes=ctx.notes,
        extraction_backend=backend,
        fell_back=fell_back,
    )
