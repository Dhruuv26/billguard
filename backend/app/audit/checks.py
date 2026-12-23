"""Deterministic audit checks. Pure Decimal arithmetic; no LLM, no floats, no I/O.

Each check takes the shared Ctx and returns a list of Findings. Things that are
not overcharges (underbilling, unmatched items, skipped checks) go to ctx.notes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from ..schemas import (
    ContractTerms,
    FeeRule,
    Finding,
    FindingType,
    Invoice,
    InvoiceLine,
    PriceTerm,
    Severity,
    SourceRef,
    TieredPricing,
    VolumeDiscount,
)
from .money import TOL, close, pct_str, q, unit_close
from .money import format_inr as inr

ZERO = Decimal(0)
HUNDRED = Decimal(100)


# ---------- matching helpers ----------

def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def name_matches(desc: str, name: str) -> bool:
    """True if the contract name appears, as whole words, inside the invoice description."""
    n = norm(name)
    return bool(n) and f" {n} " in f" {norm(desc)} "


def tier_price(t: TieredPricing, qty: Decimal) -> Decimal | None:
    for tier in sorted(t.tiers, key=lambda x: x.from_qty):
        if qty >= tier.from_qty and (tier.to_qty is None or qty <= tier.to_qty):
            return tier.unit_price
    return None


def best_discount(contract: ContractTerms, desc: str, qty: Decimal) -> VolumeDiscount | None:
    hits = []
    for d in contract.volume_discounts:
        if d.item is not None and not name_matches(desc, d.item):
            continue
        if qty > d.min_qty or (d.inclusive and qty == d.min_qty):
            hits.append(d)
    return max(hits, key=lambda d: d.percent) if hits else None


def find_fee_rule(contract: ContractTerms, desc: str) -> FeeRule | None:
    for rule in contract.fee_rules:
        key = norm(re.sub(r"(?i)\b(charges?|fees?|surcharges?)\b", "", rule.name))
        if key and f" {key} " in f" {norm(desc)} ":
            return rule
    return None


def is_credit(line: InvoiceLine) -> bool:
    return line.line_total < 0 and bool(re.search(r"(?i)credit|sla|rebate|uptime|downtime", line.description))


# ---------- context ----------

@dataclass
class Ctx:
    contract: ContractTerms
    invoice: Invoice
    notes: list[str] = field(default_factory=list)
    duplicate_ids: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        # tiered terms first so they win ties against a flat price with the same name
        self.catalog: list[tuple[str, PriceTerm | TieredPricing]] = (
            [(t.item, t) for t in self.contract.tiered] + [(p.item, p) for p in self.contract.prices]
        )
        positive = sum((ln.line_total for ln in self.invoice.lines if ln.line_total > 0), ZERO)
        self.base: Decimal = positive or self.invoice.subtotal or Decimal(1)
        self.lines_sum: Decimal = sum((ln.line_total for ln in self.invoice.lines), ZERO)

    def lookup(self, desc: str) -> PriceTerm | TieredPricing | None:
        best: tuple[str, PriceTerm | TieredPricing] | None = None
        for name, term in self.catalog:
            if name_matches(desc, name) and (best is None or len(norm(name)) > len(norm(best[0]))):
                best = (name, term)
        return best[1] if best else None

    def severity(self, amount: Decimal) -> Severity:
        share = amount / self.base
        if share >= Decimal("0.10"):
            return Severity.HIGH
        if share >= Decimal("0.02"):
            return Severity.MEDIUM
        return Severity.LOW


def _finding(ctx: Ctx, type_: FindingType, line: InvoiceLine | None, expected, billed, overcharge,
             text: str, contract_source: SourceRef | None = None) -> Finding:
    return Finding(
        type=type_,
        severity=ctx.severity(q(overcharge)),
        line_id=line.id if line else None,
        expected=q(expected),
        billed=q(billed),
        overcharge=q(overcharge),
        explanation=text,
        contract_source=contract_source,
        invoice_source=line.source if line else None,
    )


# ---------- checks ----------

def check_duplicates(ctx: Ctx) -> list[Finding]:
    seen: dict[tuple, InvoiceLine] = {}
    out: list[Finding] = []
    for line in ctx.invoice.lines:
        if line.line_total <= 0:
            continue
        key = (norm(line.description), line.qty, line.unit_price, line.line_total)
        first = seen.get(key)
        if first is None:
            seen[key] = line
            continue
        ctx.duplicate_ids.add(line.id)
        out.append(_finding(
            ctx, FindingType.DUPLICATE_LINE, line, ZERO, line.line_total, line.line_total,
            f"Line {line.id} repeats line {first.id}: same item, quantity, rate and amount "
            f"({line.description}, {pct_str(line.qty)} x {inr(line.unit_price)}). "
            f"If you really ordered it twice, ignore this; otherwise {inr(line.line_total)} was billed twice.",
        ))
    return out


def check_lines(ctx: Ctx) -> list[Finding]:
    out: list[Finding] = []
    for line in ctx.invoice.lines:
        if line.id in ctx.duplicate_ids:
            continue
        if line.line_total < 0 or line.qty < 0:
            if not is_credit(line):
                ctx.notes.append(f"Line {line.id} ({line.description}) is a negative amount that is not a "
                                 f"recognised credit, so it was skipped.")
            continue
        out += _arithmetic(ctx, line)
        term = ctx.lookup(line.description)
        if term is not None:
            out += _price(ctx, line, term)
        elif line.is_fee:
            out += _fee(ctx, line)
        else:
            ctx.notes.append(f"Line {line.id} ({line.description}) matches no item in the contract, "
                             f"so its price was not checked.")
    return out


def _arithmetic(ctx: Ctx, line: InvoiceLine) -> list[Finding]:
    computed = q(line.qty * line.unit_price)
    diff = line.line_total - computed
    if diff > TOL:
        return [_finding(
            ctx, FindingType.ARITHMETIC_ERROR, line, computed, line.line_total, diff,
            f"Line {line.id} ({line.description}): {pct_str(line.qty)} x {inr(line.unit_price)} is "
            f"{inr(computed)}, but the line total says {inr(line.line_total)}.",
        )]
    if -diff > TOL:
        ctx.notes.append(f"Line {line.id} ({line.description}) total is {inr(-diff)} lower than "
                         f"qty x rate. In your favour.")
    return []


def _price(ctx: Ctx, line: InvoiceLine, term: PriceTerm | TieredPricing) -> list[Finding]:
    qty = line.qty
    if qty <= 0:
        return []
    if isinstance(term, TieredPricing):
        base_unit = tier_price(term, qty)
        if base_unit is None:
            ctx.notes.append(f"Line {line.id} ({line.description}): quantity {pct_str(qty)} falls in no "
                             f"tier of the contract, so its price was not checked.")
            return []
    else:
        base_unit = term.unit_price

    disc = best_discount(ctx.contract, line.description, qty)
    pct = disc.percent if disc else ZERO
    expected_unit = base_unit * (HUNDRED - pct) / HUNDRED
    billed_unit = line.unit_price

    if unit_close(billed_unit, expected_unit):
        return []
    if billed_unit < expected_unit:
        ctx.notes.append(f"Line {line.id} ({line.description}) is billed at {inr(billed_unit)} per unit, "
                         f"below the contract's {inr(expected_unit)}. In your favour.")
        return []

    expected_total = q(qty * expected_unit)
    billed_total = q(qty * billed_unit)
    over = billed_total - expected_total
    if over <= 0:
        return []

    name = line.description
    if disc is not None and unit_close(billed_unit, base_unit):
        kind = FindingType.DISCOUNT_MISSED
        rule = f"{'at least' if disc.inclusive else 'more than'} {disc.min_qty}"
        text = (f"{pct_str(qty)} units of {name} qualify for the {pct_str(pct)}% volume discount "
                f"(order {rule} units), but the invoice charges the full {inr(base_unit)} per unit. "
                f"Should be {inr(expected_total)}, billed {inr(billed_total)}.")
    elif disc is not None and billed_unit < base_unit:
        kind = FindingType.DISCOUNT_WRONG
        applied = (base_unit - billed_unit) / base_unit * HUNDRED
        text = (f"{name}: the contract gives {pct_str(pct)}% off {inr(base_unit)} "
                f"({inr(expected_unit)} per unit). The invoice's {inr(billed_unit)} is only "
                f"{pct_str(q(applied))}% off. Over {pct_str(qty)} units that is {inr(over)} extra.")
    else:
        kind = FindingType.PRICE_MISMATCH
        basis = "the contract price" if disc is None else f"the contract price after {pct_str(pct)}% discount"
        text = (f"{name} is billed at {inr(billed_unit)} per unit; {basis} is {inr(expected_unit)}. "
                f"Over {pct_str(qty)} units that is {inr(over)} extra.")
    # a discount finding points at the discount clause, the others at the price clause
    source = disc.source if disc is not None and kind != FindingType.PRICE_MISMATCH and disc.source else term.source
    return [_finding(ctx, kind, line, expected_total, billed_total, over, text, source)]


def _fee(ctx: Ctx, line: InvoiceLine) -> list[Finding]:
    rule = find_fee_rule(ctx.contract, line.description)
    total = line.line_total
    if rule is None:
        return [_finding(
            ctx, FindingType.UNAUTHORIZED_FEE, line, ZERO, total, total,
            f"'{line.description}' ({inr(total)}) is a fee that the contract does not list. "
            f"Fees are only payable if the contract allows them.",
        )]
    if not rule.allowed:
        return [_finding(
            ctx, FindingType.UNAUTHORIZED_FEE, line, ZERO, total, total,
            f"The contract rules out '{rule.name}', but the invoice bills {inr(total)} for "
            f"'{line.description}'.", rule.source,
        )]
    if rule.max_amount is not None and total - rule.max_amount > TOL:
        over = total - rule.max_amount
        return [_finding(
            ctx, FindingType.EXCESS_FEE, line, rule.max_amount, total, over,
            f"The contract allows '{rule.name}' up to {inr(rule.max_amount)}; the invoice bills "
            f"{inr(total)}. That is {inr(over)} too much.", rule.source,
        )]
    return []


def check_totals(ctx: Ctx) -> list[Finding]:
    inv, out = ctx.invoice, []
    lines_sum = ctx.lines_sum

    if inv.subtotal is not None:
        d = inv.subtotal - lines_sum
        if d > TOL:
            out.append(_finding(
                ctx, FindingType.ARITHMETIC_ERROR, None, lines_sum, inv.subtotal, d,
                f"The line amounts add up to {inr(lines_sum)}, but the invoice subtotal says "
                f"{inr(inv.subtotal)}."))
        elif -d > TOL:
            ctx.notes.append(f"Invoice subtotal is {inr(-d)} lower than the sum of its lines. In your favour.")
    basis = inv.subtotal if inv.subtotal is not None else lines_sum

    rate = ctx.contract.gst_percent if ctx.contract.gst_percent is not None else inv.tax_percent
    if inv.tax_amount is not None and rate is not None:
        expected = q(lines_sum * rate / HUNDRED)
        d = inv.tax_amount - expected
        if d > TOL:
            if (ctx.contract.gst_percent is not None and inv.tax_percent is not None
                    and not close(inv.tax_percent, ctx.contract.gst_percent, Decimal("0.001"))):
                text = (f"The invoice charges GST at {pct_str(inv.tax_percent)}%, but the contract rate is "
                        f"{pct_str(rate)}%. GST on {inr(lines_sum)} should be {inr(expected)}; "
                        f"{inr(inv.tax_amount)} was billed.")
            else:
                text = (f"GST at {pct_str(rate)}% on {inr(lines_sum)} should be {inr(expected)}, "
                        f"but {inr(inv.tax_amount)} was billed.")
            out.append(_finding(ctx, FindingType.TAX_ERROR, None, expected, inv.tax_amount, d, text))
        elif -d > TOL:
            ctx.notes.append(f"GST billed is {inr(-d)} lower than {pct_str(rate)}% of the lines. In your favour.")

    if inv.grand_total is not None:
        expected = basis + (inv.tax_amount or ZERO)
        d = inv.grand_total - expected
        if d > TOL:
            out.append(_finding(
                ctx, FindingType.ARITHMETIC_ERROR, None, expected, inv.grand_total, d,
                f"Subtotal plus GST is {inr(expected)}, but the invoice total says {inr(inv.grand_total)}."))
        elif -d > TOL:
            ctx.notes.append(f"Invoice total is {inr(-d)} lower than subtotal plus GST. In your favour.")
    return out


def check_sla(ctx: Ctx) -> list[Finding]:
    sla, inv = ctx.contract.sla, ctx.invoice
    if sla is None:
        return []
    uptime = inv.reported_uptime_percent
    if uptime is None:
        ctx.notes.append("The contract has an SLA credit clause but the invoice gives no uptime figure, "
                         "so the SLA was not checked.")
        return []
    if uptime >= sla.min_uptime_percent:
        return []

    base = ZERO
    for ln in inv.lines:
        if ln.id in ctx.duplicate_ids or ln.line_total <= 0:
            continue
        if sla.applies_to:
            if not name_matches(ln.description, sla.applies_to):
                continue
        elif ln.is_fee and ctx.lookup(ln.description) is None:
            continue
        base += ln.line_total
    expected = q(base * sla.credit_percent / HUNDRED)
    billed = sum((-ln.line_total for ln in inv.lines if is_credit(ln)), ZERO)
    short = expected - billed
    if short <= TOL:
        return []
    return [_finding(
        ctx, FindingType.SLA_CREDIT_MISSING, None, expected, billed, short,
        f"Uptime was {pct_str(uptime)}%, below the {pct_str(sla.min_uptime_percent)}% in the contract, so a "
        f"{pct_str(sla.credit_percent)}% credit ({inr(expected)} on {inr(base)} of charges) is due. "
        f"The invoice credits {inr(billed)}.", sla.source,
    )]
