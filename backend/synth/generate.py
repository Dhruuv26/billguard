"""Synthetic contract + invoice generator with injected, labelled errors.

    python -m synth.generate --n 300 --out synth/out --seed 42

Writes, under --out:
    contracts/NNN.txt  invoices/NNN.txt  pdf/contract_NNN.pdf  pdf/invoice_NNN.pdf  labels.jsonl

labels.jsonl holds, per case, the TRUE contract terms, the TRUE invoice, and the list of injected
errors (type, line_id, overcharge in rupees). Wording and layout vary on purpose, and a minority of
phrasings are ones a regex extractor is not expected to handle, so extraction accuracy is not trivially 100%.

The generator computes expected prices itself (it does not import the audit checks), and
tests/test_synth.py then runs the audit engine on the TRUE terms and requires it to reproduce
the injected labels exactly. That cross-checks generator and engine against each other.
"""
from __future__ import annotations

import argparse
import json
import random
import textwrap
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from app.audit.money import format_inr, q
from app.schemas import (
    ContractTerms,
    FeeRule,
    Invoice,
    InvoiceLine,
    PriceTerm,
    SlaTerm,
    Tier,
    TieredPricing,
    VolumeDiscount,
)

D = Decimal

# ------------------------------------------------------------------ catalogue

GOODS = [
    ("Copper Wire 2.5mm Coil", 1850, "unit"), ("MS Angle 40x40 Bar", 920, "piece"),
    ("Corrugated Box 5-Ply", 38, "piece"), ("HDPE Woven Bag 50kg", 24, "piece"),
    ("A4 Copier Paper Ream", 285, "unit"), ("LED Panel Light 40W", 740, "unit"),
    ("Packaging Tape 48mm", 62, "piece"), ("Safety Helmet Yellow", 215, "piece"),
    ("Industrial Gloves Pair", 95, "set"), ("Cotton Waste Cloth", 54, "kg"),
    ("Hydraulic Oil 20L Drum", 4350, "unit"), ("Laptop Stand Aluminium", 1250, "unit"),
    ("Ergonomic Office Chair", 6400, "unit"), ("Steel Rivets 6mm", 7, "piece"),
]
SERVICES = [("Cloud Hosting Standard Plan", 12500, "month"), ("Helpdesk Support Seat", 1800, "seat"),
            ("Managed Backup Service", 6500, "month")]
SURNAMES = ["Sharma", "Iyer", "Reddy", "Patel", "Nair", "Kapoor", "Mehta", "Chowdhury", "Pillai", "Gupta",
            "Joshi", "Menon", "Bansal", "Verma", "Naidu", "Desai"]
TRADES = ["Industrial Supplies", "Packaging Works", "Fasteners & Tools", "Office Solutions", "Electricals",
          "Polymers", "Technologies", "Enterprises", "Traders", "Systems"]
SUFFIXES = ["Pvt Ltd", "LLP", "& Sons", "Industries"]
BUYERS = ["Aditya Auto Components Pvt Ltd", "Bluewave Retail Pvt Ltd", "Cauvery Foods Ltd", "Deccan Logistics LLP",
          "Everest Textiles Pvt Ltd", "Fortune Pharma Ltd", "Gateway Infra Pvt Ltd", "Horizon Healthcare LLP"]
FEE_FORBIDDEN = ["handling", "freight", "packaging", "insurance", "fuel", "courier"]
FEE_ALLOWED = ["installation", "delivery", "transport", "documentation", "setup"]
FEE_UNLISTED = ["loading", "convenience", "processing", "forwarding"]  # never in a contract: default-deny
LINE_LEVEL = {"price_mismatch", "arithmetic_error", "duplicate_line", "discount_missed", "discount_wrong"}


def w(rng: random.Random, options: list[tuple[int, str]]) -> str:
    return rng.choices([o[1] for o in options], [o[0] for o in options])[0]


def half(x: float) -> Decimal:
    """Nearest 0.50, as a Decimal with paise."""
    return q(D(str(round(x * 2) / 2)))


# ------------------------------------------------------------------ contract spec

@dataclass
class Spec:
    terms: ContractTerms
    units: dict[str, str]


def make_spec(rng: random.Random) -> Spec:
    sla_on = rng.random() < 0.35
    n_items = rng.choice([2, 3, 3, 4])
    entries = rng.sample(GOODS, n_items - (1 if sla_on else 0)) + ([rng.choice(SERVICES)] if sla_on else [])
    t = ContractTerms()
    units: dict[str, str] = {}
    for k, (name, base, unit) in enumerate(entries):
        units[name] = unit
        price = max(half(base * rng.uniform(0.8, 1.3)), D("1.50"))
        if k == 0 and unit != "month" and unit != "seat" and rng.random() < 0.25:
            b1 = rng.choice([50, 100, 200])
            b2 = b1 * rng.choice([3, 5, 10])
            p2 = min(half(float(price) * 0.92), price - D("0.50"))
            p3 = min(half(float(price) * 0.85), p2 - D("0.50"))
            t.tiered.append(TieredPricing(item=name, tiers=[
                Tier(from_qty=1, to_qty=b1, unit_price=price),
                Tier(from_qty=b1 + 1, to_qty=b2, unit_price=p2),
                Tier(from_qty=b2 + 1, to_qty=None, unit_price=p3)]))
        else:
            t.prices.append(PriceTerm(item=name, unit_price=price))
    names = [n for n, _, _ in entries]
    if rng.random() < 0.55:
        scoped = rng.random() < 0.4
        t.volume_discounts.append(VolumeDiscount(
            item=rng.choice([n for n in names if units[n] not in ("month", "seat")] or names) if scoped else None,
            min_qty=rng.choice([50, 100, 200, 500]), inclusive=rng.random() < 0.4,
            percent=D(str(rng.choice([5, 7.5, 10, 12.5, 15])))))
    if rng.random() < 0.75:
        for fw in rng.sample(FEE_FORBIDDEN, rng.choice([1, 1, 2, 3])):
            t.fee_rules.append(FeeRule(name=f"{fw} charge", allowed=False))
    if rng.random() < 0.4:
        t.fee_rules.append(FeeRule(name=f"{rng.choice(FEE_ALLOWED)} charge", allowed=True,
                                   max_amount=D(rng.choice([500, 1000, 2500, 5000, 10000]))))
    t.gst_percent = D(rng.choices([18, 12, 5, 28], [7, 1, 1, 1])[0])
    if sla_on:
        t.sla = SlaTerm(min_uptime_percent=D(rng.choice(["99.0", "99.5", "99.9"])),
                        credit_percent=D(rng.choice([2, 5, 10])))
    return Spec(t, units)


# ------------------------------------------------------------------ contract wording

def money_fn(style: str):
    def f(v) -> str:
        v = D(v)
        n = format_inr(v, 0 if v == v.to_integral_value() else 2).replace("₹", "")
        return {"sym": f"₹{n}", "rs": f"Rs. {n}", "inr": f"INR {n}", "dash": f"Rs. {n}/-"}[style]
    return f


PRICE = [(4, "{item}: {m} per {u}."), (3, "{item} - {m}/{u}"), (3, "The price of {item} is {m} per {u}."),
         (3, "Unit price for {item} shall be {m} per {u}."), (2, "{item} will be charged at {m} each."),
         (1, "{item} shall be supplied at {m} per {u}."), (1, "Rate for {item}: {m}."), (1, "{item} @ {m}")]
DISC_STRICT = [(4, "A discount of {p}% applies{on} on orders above {q} units."),
               (3, "Quantities exceeding {q} units{of} attract a {p}% discount."),
               (3, "Orders{for_} above {q} units get {p}% off."),
               (1, "Where the order quantity{of} is more than {q}, the unit rate reduces by {p} percent.")]
DISC_INCL = [(4, "{p}% discount{on} on orders of {q} units or more."),
             (2, "A {p}% discount is allowed{on} for a minimum order of {q} units."),
             (3, "Orders{for_} of at least {q} units get {p}% off."),
             (1, "For {q} units and above{of}, the Vendor shall allow {p}% rebate.")]
GST = [(4, "GST at {r}% shall be charged extra."), (3, "All prices are exclusive of GST @ {r}%."),
       (2, "Taxes: GST {r}% as applicable."), (2, "Prices are subject to {r}% GST."),
       (1, "Goods and Services Tax shall be payable at the prevailing rate of {r} per cent.")]
SLA = [(4, "If monthly uptime falls below {u}%, the Buyer shall receive a credit of {c}% of the monthly charges."),
       (3, "Uptime under {u}% entitles the Buyer to a {c}% service credit."),
       (2, "The Vendor guarantees {u}% availability; a shortfall earns a {c}% credit on that month's charges."),
       (1, "Service credits: {c}% of the monthly fee if availability is less than {u} per cent.")]


def pstr(x: Decimal) -> str:
    return format(x.normalize(), "f")


def render_contract(spec: Spec, rng: random.Random, vendor: str, buyer: str, date: str, layout: str) -> str:
    t, m = spec.terms, money_fn(rng.choice(["sym", "sym", "rs", "inr", "dash"]))
    sections: list[tuple[str, list[tuple[str, bool]]]] = []  # (title, [(line, numbered)])

    pricing: list[tuple[str, bool]] = []
    if layout == "table":
        pricing.append(("| Item | Unit Price | Basis |", False))
        pricing += [(f"| {p.item} | {m(p.unit_price)} | per {spec.units[p.item]} |", False) for p in t.prices]
    else:
        pricing += [(w(rng, PRICE).format(item=p.item, m=m(p.unit_price), u=spec.units[p.item]), True) for p in t.prices]
    for tp in t.tiered:
        a, b, c3 = tp.tiers
        if rng.random() < 0.75:
            rows = [f"{a.from_qty}-{a.to_qty} units: {m(a.unit_price)}", f"{b.from_qty}-{b.to_qty} units: {m(b.unit_price)}",
                    (f"{c3.from_qty} units and above: {m(c3.unit_price)}" if rng.random() < 0.5
                     else f"above {b.to_qty} units: {m(c3.unit_price)}")]
            if layout == "paragraph":
                pricing.append((f"Tiered pricing for {tp.item}: " + "; ".join(rows) + ".", True))
            else:
                pricing.append((f"Tiered pricing for {tp.item}:", True))
                pricing += [(f"- {r}", False) for r in rows]
        else:
            pricing.append((f"For {tp.item}, the price is {m(a.unit_price)} for {a.from_qty} to {a.to_qty} units, "
                            f"{m(b.unit_price)} for {b.from_qty} to {b.to_qty} units and {m(c3.unit_price)} "
                            f"for above {b.to_qty} units.", True))
    sections.append(("Pricing", pricing))

    if t.volume_discounts:
        d = t.volume_discounts[0]
        pool = DISC_INCL if d.inclusive else DISC_STRICT
        item = d.item
        s = w(rng, pool).format(p=pstr(d.percent), q=d.min_qty, on=f" on {item}" if item else "",
                                of=f" of {item}" if item else "", for_=f" for {item}" if item else "")
        sections.append(("Volume discount", [(s, True)]))

    fees: list[tuple[str, bool]] = []
    forb = [r.name.split()[0] for r in t.fee_rules if not r.allowed]
    if forb:
        if len(forb) == 1:
            fees.append((w(rng, [(3, "No {a} charges shall be levied."), (2, "{A} charges are not permitted."),
                                 (2, "Prices are inclusive of {a}."), (1, "The Vendor shall bear all {a} costs.")])
                         .format(a=forb[0], A=forb[0].title()), True))
        else:
            joined = ", ".join(forb[:-1]) + f" or {forb[-1]}"
            fees.append((w(rng, [(3, "No " + joined + " charges shall be levied."),
                                 (2, f"The Vendor shall not charge any {forb[0]} or {forb[1]} fees." if len(forb) == 2
                                  else "No " + joined + " charges shall be levied."),
                                 (2, "Prices are inclusive of " + " and ".join(forb) + ".")]), True))
    for r in t.fee_rules:
        if r.allowed:
            a = r.name.split()[0]
            fees.append((w(rng, [(3, "A {a} fee of up to {x} per invoice is permitted."),
                                 (2, "{A} charges, if any, shall not exceed {x}."), (2, "{A} charge: {x} fixed.")])
                         .format(a=a, A=a.title(), x=m(r.max_amount)), True))
    if fees:
        sections.append(("Fees", fees))

    sections.append(("Tax", [(w(rng, GST).format(r=pstr(t.gst_percent)), True)]))
    if t.sla:
        sections.append(("Service levels", [(w(rng, SLA).format(u=pstr(t.sla.min_uptime_percent),
                                                             c=pstr(t.sla.credit_percent)), True)]))

    title = rng.choice(["SUPPLY AGREEMENT", "PURCHASE CONTRACT", "MASTER SERVICES AGREEMENT"])
    out = [title, f"Vendor: {vendor}", f"Buyer: {buyer}", f"Date: {date}", ""]
    for i, (name, lines) in enumerate(sections, 1):
        if layout == "paragraph":
            body = " ".join(ln if ln.rstrip().endswith((".", ":")) else ln + "." for ln, _ in lines)
            out += [f"{name}. {body}", ""]
        else:
            out.append(f"{i}. {name}")
            n = 0
            for ln, numbered in lines:
                if numbered:
                    n += 1
                    out.append(f"{i}.{n} {ln}")
                else:
                    out.append(f"    {ln}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------------ invoice

@dataclass
class Ln:
    desc: str
    qty: Decimal
    unit: Decimal
    total: Decimal
    item: str | None = None
    is_fee: bool = False
    tag: str | None = None
    over: Decimal = Decimal(0)


def pick_plan(rng: random.Random, t: ContractTerms) -> list[str]:
    feasible = ["price_mismatch", "arithmetic_error", "duplicate_line", "unauthorized_fee", "grand_total", "tax_error"]
    if t.volume_discounts:
        feasible += ["discount_missed", "discount_wrong"]
    if any(r.allowed and r.max_amount for r in t.fee_rules):
        feasible.append("excess_fee")
    if t.sla:
        feasible.append("sla_credit_missing")
    n = rng.choices([0, 1, 2, 3], [2, 3.5, 3, 1.5])[0]
    return rng.sample(feasible, min(n, len(feasible)))


def build_invoice(spec: Spec, rng: random.Random, plan: list[str], vendor: str, inv_no: str, date: str):
    t = spec.terms
    items = [p.item for p in t.prices] + [x.item for x in t.tiered]
    rng.shuffle(items)

    def covers(d: VolumeDiscount, item: str) -> bool:
        return d.item is None or d.item == item

    def expected(item: str, qty: int):
        base = next((p.unit_price for p in t.prices if p.item == item), None)
        if base is None:
            tp = next(x for x in t.tiered if x.item == item)
            base = next(tr.unit_price for tr in tp.tiers if qty >= tr.from_qty and (tr.to_qty is None or qty <= tr.to_qty))
        pcts = [d.percent for d in t.volume_discounts if covers(d, item) and (qty > d.min_qty or (d.inclusive and qty == d.min_qty))]
        pct = max(pcts) if pcts else D(0)
        return base, pct, base * (D(100) - pct) / D(100)

    # which item carries which line-level injection
    targets: dict[str, str] = {}
    free = items[:]
    for tag in [p for p in plan if p in LINE_LEVEL]:
        pool = free
        if tag.startswith("discount"):
            pool = [i for i in free if any(covers(d, i) for d in t.volume_discounts)]
        if pool:
            pick = rng.choice(pool)
            targets[pick] = tag
            free.remove(pick)
    plan = [p for p in plan if p not in LINE_LEVEL] + list(targets.values())

    uppercase = rng.random() < 0.1
    lines: list[Ln] = []
    for item in items:
        service = spec.units[item] in ("month", "seat")
        if service:
            qty = rng.randint(1, 12)
        else:
            qty = rng.choice([rng.randint(1, 30), rng.randint(31, 120), rng.randint(121, 600), rng.randint(601, 2000)])
        disc = next((d for d in t.volume_discounts if covers(d, item)), None)
        if disc and not service and (targets.get(item, "").startswith("discount") or rng.random() < 0.3):
            qty = disc.min_qty + rng.choice([0, 0, 1, 5, 40]) + (0 if disc.inclusive else 1) * (1 if targets.get(item, "").startswith("discount") else 0)
            if rng.random() < 0.15 and not targets.get(item, "").startswith("discount"):
                qty = disc.min_qty - rng.choice([0, 1])  # at / just under the threshold
        base, pct, exp = expected(item, qty)
        unit = q(exp)
        ln = Ln(item.upper() if uppercase else item, D(qty), unit, q(qty * unit), item=item)
        tag = targets.get(item)
        if tag == "price_mismatch":
            u = D(str(rng.choice([0.03, 0.05, 0.08, 0.12, 0.2])))
            ln.unit = q((base if pct > 0 else exp) * (1 + u))
        elif tag == "discount_missed":
            ln.unit = base
        elif tag == "discount_wrong":
            ln.unit = q(base * (1 - pct * D(str(rng.choice([0.3, 0.5, 0.6]))) / 100))
            if not (ln.unit - q(exp) > D("0.01") and base - ln.unit > D("0.01")):
                ln.unit, tag = unit, None  # not separable from correct/missed: skip the injection
        if tag in ("price_mismatch", "discount_missed", "discount_wrong"):
            ln.total = q(qty * ln.unit)
            ln.over = ln.total - q(qty * exp)
            if ln.over <= 0:
                ln.unit, ln.total, ln.over, tag = unit, q(qty * unit), D(0), None
            ln.tag = tag
        elif tag == "arithmetic_error":
            delta = max(D(1), q(ln.total * D(str(rng.choice([0.02, 0.05, 0.1])))))
            ln.total += delta
            ln.tag, ln.over = tag, delta
        lines.append(ln)
        if tag == "duplicate_line":
            lines.append(replace(ln, tag="duplicate_line", over=ln.total))

    # fee lines
    caps = [r for r in t.fee_rules if r.allowed and r.max_amount]
    forbidden = [r.name.split()[0] for r in t.fee_rules if not r.allowed]

    def fee_line(word: str, amount: Decimal, tag=None, over=Decimal(0)):
        lines.append(Ln(f"{word.title()} {rng.choice(['Charge', 'Charges'])}", D(1), amount, amount, is_fee=True, tag=tag, over=over))

    for r in caps:
        word = r.name.split()[0]
        if "excess_fee" in plan:
            extra = max(D(100), q(r.max_amount * D(str(rng.choice([0.1, 0.25, 0.5])))))
            extra = (extra / 50).quantize(D(1)) * 50
            fee_line(word, r.max_amount + extra, "excess_fee", extra)
        elif rng.random() < 0.5:
            fee_line(word, D(rng.randint(1, int(r.max_amount) // 50)) * 50)
    if "unauthorized_fee" in plan:
        word = rng.choice(forbidden) if forbidden and rng.random() < 0.7 else rng.choice(FEE_UNLISTED)
        amt = D(rng.randint(5, 80) * 50)
        fee_line(word, amt, "unauthorized_fee", amt)

    # SLA uptime and credit
    uptime = None
    errors_invoice: list[tuple[str, D]] = []
    if t.sla:
        k = rng.choice([1, 2, 4, 8])
        below = "sla_credit_missing" in plan or rng.random() < 0.5
        mn = t.sla.min_uptime_percent
        uptime = mn - D(k) / 10 if below else min(D(100), mn + D(rng.choice([0, 1, 2, 4])) / 10)
        if below:
            charges = sum((ln.total for ln in lines if not ln.is_fee and ln.tag != "duplicate_line"), D(0))
            due = q(charges * t.sla.credit_percent / 100)
            if "sla_credit_missing" in plan:
                billed = D(0) if rng.random() < 0.6 else q(due * D("0.4"))
                if due - billed > D("0.01"):
                    errors_invoice.append(("sla_credit_missing", due - billed))
            else:
                billed = due
            if billed > 0:
                lines.append(Ln(rng.choice(["SLA Credit", "Service Credit (SLA)", "SLA Service Credit"]), D(1), -billed, -billed))

    # totals and tax
    subtotal = sum((ln.total for ln in lines), D(0))
    rate = t.gst_percent
    tax_pct = rate
    tax = q(subtotal * rate / 100)
    split = False
    if "tax_error" in plan:
        if rate < 28 and rng.random() < 0.5:
            tax_pct = rng.choice([r for r in (5, 12, 18, 28) if r > rate])
            tax_pct = D(tax_pct)
            tax = q(subtotal * tax_pct / 100)
        else:
            tax += D(rng.randint(10, 200))
        if tax - q(subtotal * rate / 100) > D("0.01"):
            errors_invoice.append(("tax_error", tax - q(subtotal * rate / 100)))
    elif rng.random() < 0.3:
        split, tax = True, 2 * q(tax / 2)
    grand = subtotal + tax
    if "grand_total" in plan:
        delta = D(rng.randint(100, 2000))
        grand += delta
        errors_invoice.append(("arithmetic_error", delta))

    invoice_lines = [InvoiceLine(id=i, description=ln.desc, qty=ln.qty, unit_price=ln.unit, line_total=ln.total, is_fee=ln.is_fee)
                     for i, ln in enumerate(lines, 1)]
    invoice = Invoice(vendor=vendor, invoice_no=inv_no, invoice_date=date, lines=invoice_lines, subtotal=subtotal,
                      tax_amount=tax, tax_percent=tax_pct, grand_total=grand, reported_uptime_percent=uptime)
    errors = [{"type": ln.tag, "line_id": i, "overcharge": str(q(ln.over))} for i, ln in enumerate(lines, 1) if ln.tag]
    errors += [{"type": ty, "line_id": None, "overcharge": str(q(o))} for ty, o in errors_invoice]
    return invoice, errors, split


# ------------------------------------------------------------------ invoice rendering

def num(v) -> str:
    return format_inr(v).replace("₹", "")


def render_invoice(inv: Invoice, rng: random.Random, layout: str, split_tax: bool, buyer: str) -> str:
    sub_label = rng.choice(["Subtotal", "Sub Total", "Sub-Total"])
    grand_label = w(rng, [(4, "Grand Total"), (3, "Total Amount Payable"), (3, "Total"), (1, "Net Payable")])
    pct = pstr(inv.tax_percent)
    if split_tax:
        half_pct = pstr(inv.tax_percent / 2)
        half_amt = inv.tax_amount / 2
        tax_rows = [(f"CGST @ {half_pct}%", half_amt), (f"SGST @ {half_pct}%", half_amt)]
    else:
        tax_rows = [(w(rng, [(4, f"GST @ {pct}%"), (2, f"GST ({pct}%)"), (2, f"IGST @ {pct}%")]), inv.tax_amount)]
    summary = [(sub_label, inv.subtotal)] + tax_rows + [(grand_label, inv.grand_total)]
    head = [rng.choice(["TAX INVOICE", "INVOICE", "Tax Invoice"]), f"Vendor: {inv.vendor}", f"Bill To: {buyer}",
            f"Invoice No: {inv.invoice_no}", f"Date: {inv.invoice_date}", ""]
    tail = []
    if inv.reported_uptime_percent is not None:
        tail = ["", rng.choice(["Service uptime this month: {u}%", "Uptime: {u}%", "Monthly availability: {u}%"])
                .format(u=pstr(inv.reported_uptime_percent))]
    cr = lambda v: f"({num(-v)})" if v < 0 else num(v)  # noqa: E731

    out = list(head)
    if layout == "aligned":
        out.append(f"{'Sr':<4}{'Description':<34}{'Qty':>8}{'Rate':>18}{'Amount':>22}")
        for ln in inv.lines:
            out.append(f"{ln.id:<4}{ln.description:<34}{pstr(ln.qty):>8}{num(ln.unit_price):>18}{num(ln.line_total):>22}")
        out.append("")
        out += [f"{lab:<46}{num(v):>40}" for lab, v in summary]
    elif layout == "pipe":
        out.append("| Sr | Description | Qty | Rate (Rs.) | Amount (Rs.) |")
        for ln in inv.lines:
            out.append(f"| {ln.id} | {ln.description} | {pstr(ln.qty)} | {cr(ln.unit_price)} | {cr(ln.line_total)} |")
        out += [f"| | {lab} | | | {num(v)} |" for lab, v in summary]
    elif layout == "rupee":
        out.append(f"{'No.':<4}{'Item':<34}{'Qty':>10}{'Rate':>18}{'Amount':>22}")
        for ln in inv.lines:
            out.append(f"{ln.id:<4}{ln.description:<34}{pstr(ln.qty) + ' nos':>10}{'Rs. ' + num(ln.unit_price):>18}{'Rs. ' + num(ln.line_total):>22}")
        out.append("")
        out += [f"{lab:<44}{'Rs. ' + num(v):>44}" for lab, v in summary]
    else:  # compact: no serial numbers, "x" notation
        for ln in inv.lines:
            out.append(f"{ln.description:<34}{pstr(ln.qty):>7} x {num(ln.unit_price):>14}{num(ln.line_total):>20}")
        out.append("")
        out += [f"{lab:<46}{num(v):>42}" for lab, v in summary]
    return "\n".join(out + tail).rstrip() + "\n"


# ------------------------------------------------------------------ cases

@dataclass
class Case:
    id: str
    contract_text: str
    invoice_text: str
    truth_contract: ContractTerms
    truth_invoice: Invoice
    errors: list[dict]
    meta: dict = field(default_factory=dict)


def generate_case(index: int, seed: int = 42) -> Case:
    rng = random.Random(f"{seed}-{index}")
    vendor = f"{rng.choice(SURNAMES)} {rng.choice(TRADES)} {rng.choice(SUFFIXES)}"
    buyer = rng.choice(BUYERS)
    c_date = f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.choice([2025, 2026])}"
    i_date = f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/2026"
    spec = make_spec(rng)
    spec.terms.vendor, spec.terms.contract_date = vendor, c_date
    c_layout = rng.choices(["list", "paragraph", "table"], [6, 2.5, 1.5])[0]
    i_layout = rng.choice(["aligned", "pipe", "rupee", "compact"])
    plan = pick_plan(rng, spec.terms)
    inv_no = f"INV-{i_date[-4:]}-{rng.randint(1000, 9999)}"
    invoice, errors, split = build_invoice(spec, rng, plan, vendor, inv_no, i_date)
    return Case(
        id=f"{index:03d}",
        contract_text=render_contract(spec, rng, vendor, buyer, c_date, c_layout),
        invoice_text=render_invoice(invoice, rng, i_layout, split, buyer),
        truth_contract=spec.terms, truth_invoice=invoice, errors=errors,
        meta={"contract_layout": c_layout, "invoice_layout": i_layout, "split_gst": split},
    )


# ------------------------------------------------------------------ output

def _pdf(text: str, path: Path) -> None:
    import matplotlib
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    if "DejaVuMono" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVuMono", str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSansMono.ttf")))
    c = canvas.Canvas(str(path), pagesize=A4)
    _, h = A4
    y = h - 48
    c.setFont("DejaVuMono", 8.3)
    for raw in text.splitlines():
        for ln in (textwrap.wrap(raw, 98, subsequent_indent="    ", break_long_words=False) or [""]):
            if y < 48:
                c.showPage()
                c.setFont("DejaVuMono", 8.3)
                y = h - 48
            c.drawString(40, y, ln)
            y -= 11
    c.save()


def write_all(n: int, out: Path, seed: int, pdf: bool = True) -> None:
    for sub in ("contracts", "invoices") + (("pdf",) if pdf else ()):
        (out / sub).mkdir(parents=True, exist_ok=True)
    with open(out / "labels.jsonl", "w", encoding="utf-8") as fh:
        for i in range(1, n + 1):
            case = generate_case(i, seed)
            (out / "contracts" / f"{case.id}.txt").write_text(case.contract_text, encoding="utf-8")
            (out / "invoices" / f"{case.id}.txt").write_text(case.invoice_text, encoding="utf-8")
            if pdf:
                _pdf(case.contract_text, out / "pdf" / f"contract_{case.id}.pdf")
                _pdf(case.invoice_text, out / "pdf" / f"invoice_{case.id}.pdf")
            fh.write(json.dumps({
                "id": case.id, "contract_file": f"contracts/{case.id}.txt", "invoice_file": f"invoices/{case.id}.txt",
                "truth_contract": case.truth_contract.model_dump(mode="json", exclude={"unparsed"}),
                "truth_invoice": case.truth_invoice.model_dump(mode="json"),
                "errors": case.errors, "meta": case.meta,
            }, ensure_ascii=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--out", type=Path, default=Path("synth/out"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    write_all(a.n, a.out, a.seed, pdf=not a.no_pdf)
    print(f"wrote {a.n} cases to {a.out}")


if __name__ == "__main__":
    main()
