"""LLM extractor: asks a client for JSON, then checks every number against the document.

The model may only COPY terms. Anything whose numbers are not in the text is dropped and reported
(contract: into ContractTerms.unparsed so the review screen shows it; invoice: as a warning), so a
hallucinated price can never reach the audit.
"""
from __future__ import annotations

import re
from decimal import Decimal

from pydantic import BaseModel

from ..schemas import (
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
from .base import Extractor
from .clients import ExtractionError, LlmClient
from .grounding import clause_at, clause_tokens, locate, number_tokens, present, row_has_numbers
from .llm_schema import (
    CONTRACT_PROMPT,
    CONTRACT_SYSTEM,
    INVOICE_PROMPT,
    INVOICE_SYSTEM,
    MAX_CHARS,
    LContract,
    LInvoice,
    parse_json,
    prompt,
)
from .rules import split_clauses

HUNDRED = Decimal(100)
_INCL = re.compile(r"(?i)\bor\s+more\b|\band\s+(?:above|over|more)\b|\bor\s+above\b|\bat\s+least\b|\bminimum\b|\bnot\s+less\s+than\b|\bfrom\s+\d")
_STRICT = re.compile(r"(?i)\b(?:above|over|exceed(?:s|ing)?|more\s+than|greater\s+than|beyond|in\s+excess\s+of)\s+\d")
# a sentence that prices a quantity range: any single rate in it is a tier rate, not a flat price
_TIER_WORDING = re.compile(r"(?i)\d[\d,]*\s*(?:-|–|—|to)\s*\d[\d,]*\s*(?:units?|pcs|pieces|nos|kg)\b|\b(?:above|over|more\s+than)\s+\d[\d,]*\s*units?\s*:|\d[\d,]*\s*units?\s+(?:and\s+above|or\s+more)\s*:")
# "discount for LED Panel Light": the sentence is about a particular item, even if we do not know it
_NAMES_ITEM = re.compile(r"\b(?:on|for|of|to)\s+(?:the\s+)?(?!Buyer\b|Vendor\b|Customer\b|Supplier\b)[A-Z][A-Za-z0-9]")
_FEE = re.compile(r"(?i)\b(?:charges?|fees?|surcharges?)\b")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def repair_discount(item: str | None, inclusive: bool, sentence: str | None, names: list[str]) -> tuple[str | None, bool, bool]:
    """Check the model's discount against the words of the sentence it quoted. Returns (item, inclusive, ok).
    The scope must be an item the sentence actually names (none named: it covers every item), and above / or-more wording wins
    over the model's inclusive flag."""
    item = (item or "").strip() or None
    if sentence is None:
        return item, inclusive, True
    ns = f" {_norm(sentence)} "
    mentioned = [n for n in sorted(set(names), key=len, reverse=True) if _norm(n) and f" {_norm(n)} " in ns]
    if item:
        if f" {_norm(item)} " not in ns:
            if not mentioned:
                return None, inclusive, False  # a scope the sentence never mentions: invented
            item = mentioned[0]
    elif mentioned:
        item = mentioned[0]
    elif _NAMES_ITEM.search(sentence):
        return None, inclusive, False  # scoped to an item we cannot identify: never apply it to everything
    incl, strict = bool(_INCL.search(sentence)), bool(_STRICT.search(sentence))
    if incl and not strict:
        inclusive = True
    elif strict and not incl:
        inclusive = False
    return item, inclusive, True


class LlmExtractor(Extractor):
    def __init__(self, client: LlmClient):
        self.client = client
        self.name = client.name
        self.label = client.label
        self.warnings: list[str] = []  # terms dropped because their numbers are not in the document

    # ---------------------------------------------------------------- model call

    def _ask(self, system: str, user: str, model: type[BaseModel]):
        problem = ""
        for attempt in range(2):
            msg = user if attempt == 0 else f"{user}\n\nYour previous reply was not usable ({problem}). Reply again with only the corrected JSON object."
            raw = self.client.complete(system, msg, schema=model.model_json_schema(), json_mode=True)
            try:
                return model.model_validate(parse_json(raw))
            except ValueError as exc:  # JSON errors and pydantic ValidationError are both ValueErrors
                problem = str(exc).splitlines()[0][:160]
        raise ExtractionError("bad_output", problem)

    @staticmethod
    def _check_length(text: str) -> None:
        if len(text) > MAX_CHARS:
            raise ExtractionError("too_long", f"{len(text)} characters")

    # ---------------------------------------------------------------- contract

    def extract_contract(self, text: str, *, focus: str | None = None, allow_empty: bool = False, known_items: list[str] | None = None) -> ContractTerms:
        """`focus`: ask the model about just these clauses; numbers are still checked against, and quotes located in, the full `text`."""
        self._check_length(text)
        data: LContract = self._ask(CONTRACT_SYSTEM, prompt(CONTRACT_PROMPT, focus if focus is not None else text), LContract)
        tokens = number_tokens(text)
        out = ContractTerms(vendor=data.vendor, contract_date=data.contract_date)

        def near(value: Decimal, quote: str | None, slack: int = 0) -> bool:
            """The number must be in the whole document AND, when the quote can be found, in the sentence it was quoted from."""
            if not present(value, tokens, slack):
                return False
            sentence = clause_tokens(text, locate(quote, text))
            return sentence is None or present(value, sentence, slack)

        def drop(what: str, quote: str | None) -> None:
            self.warnings.append(f"Dropped {what}: a number in it is not in the contract text.")
            out.unparsed.append(f"{what} ({quote})" if quote else what)

        def tier_rate(value: Decimal, quote: str | None) -> bool:
            sentence = clause_at(text, locate(quote, text))
            if sentence is not None:
                return bool(_TIER_WORDING.search(sentence))
            holders = [c for c, _, _ in split_clauses(text) if present(value, number_tokens(c))]  # no usable quote: look wherever the number is
            return bool(holders) and all(_TIER_WORDING.search(c) for c in holders)

        for p in data.prices:
            if p.item.strip() and near(p.unit_price, p.quote) and p.unit_price >= 0 and not tier_rate(p.unit_price, p.quote):
                out.prices.append(PriceTerm(item=p.item.strip(), unit_price=p.unit_price, source=locate(p.quote, text)))
            else:
                drop(f"price for '{p.item}'", p.quote)  # (also: one rate of a tiered sentence offered as a flat price)

        for t in data.tiered:
            tiers = sorted(t.tiers, key=lambda x: x.from_qty)
            ok = bool(t.item.strip()) and len(tiers) >= 2
            for k, x in enumerate(tiers):
                ok &= present(x.unit_price, tokens) and x.unit_price >= 0
                ok &= (k == 0 and x.from_qty <= 1) or present(Decimal(x.from_qty), tokens, 1)
                ok &= x.to_qty is None or (x.to_qty >= x.from_qty and present(Decimal(x.to_qty), tokens, 1))
                ok &= x.to_qty is not None or k == len(tiers) - 1  # only the last tier is open-ended
                ok &= k == 0 or tiers[k - 1].to_qty is not None and tiers[k - 1].to_qty < x.from_qty
            if ok:
                out.tiered.append(TieredPricing(item=t.item.strip(), source=locate(t.quote, text),
                                                tiers=[Tier(from_qty=x.from_qty, to_qty=x.to_qty, unit_price=x.unit_price) for x in tiers]))
            else:
                drop(f"tiered price for '{t.item}'", t.quote)

        names = [*(known_items or []), *(p.item for p in data.prices), *(t.item for t in data.tiered)]
        for d in data.volume_discounts:
            src = locate(d.quote, text)
            sentence = clause_at(text, src)
            item, inclusive, ok = repair_discount(d.item, d.inclusive, sentence, names)
            # the threshold must be written exactly. Models turn "above 50" into 51, so step back when the wording shows it.
            numbers = number_tokens(sentence) if sentence is not None else tokens
            min_qty = d.min_qty
            if not present(Decimal(min_qty), numbers):
                if not inclusive and present(Decimal(min_qty - 1), numbers):
                    min_qty -= 1
                elif inclusive and present(Decimal(min_qty + 1), numbers):
                    min_qty += 1
                else:
                    ok = False
            if ok and 0 < d.percent <= HUNDRED and min_qty >= 0 and near(d.percent, d.quote):
                out.volume_discounts.append(VolumeDiscount(item=item, min_qty=min_qty, inclusive=inclusive, percent=d.percent, source=src))
            else:
                drop(f"volume discount of {d.percent}%", d.quote)

        for f in data.fee_rules:
            name = f.name.strip().lower()
            if name and (f.max_amount is None or (f.max_amount >= 0 and near(f.max_amount, f.quote))):
                if not _FEE.search(name):
                    name += " charge"
                out.fee_rules.append(FeeRule(name=name, allowed=f.allowed, max_amount=f.max_amount if f.allowed else None,
                                             source=locate(f.quote, text)))
            else:
                drop(f"fee rule '{f.name}'", f.quote)

        if data.gst_percent is not None:
            if 0 <= data.gst_percent <= HUNDRED and present(data.gst_percent, tokens):
                out.gst_percent = data.gst_percent
            else:
                drop(f"GST rate {data.gst_percent}%", None)

        if data.sla is not None:
            s = data.sla
            if 0 < s.min_uptime_percent <= HUNDRED and 0 < s.credit_percent <= HUNDRED \
                    and near(s.min_uptime_percent, s.quote) and near(s.credit_percent, s.quote):
                out.sla = SlaTerm(min_uptime_percent=s.min_uptime_percent, credit_percent=s.credit_percent, source=locate(s.quote, text))
            else:
                drop("SLA credit clause", s.quote)

        if not allow_empty and not (out.prices or out.tiered or out.volume_discounts or out.fee_rules or out.gst_percent is not None or out.sla):
            raise ExtractionError("empty", "no usable terms")
        return out

    # ---------------------------------------------------------------- invoice

    def extract_invoice(self, text: str) -> Invoice:
        self._check_length(text)
        data: LInvoice = self._ask(INVOICE_SYSTEM, prompt(INVOICE_PROMPT, text), LInvoice)
        tokens = number_tokens(text)
        inv = Invoice(vendor=data.vendor, invoice_no=data.invoice_no, invoice_date=data.invoice_date, lines=[])

        for ln in data.lines:
            desc = ln.description.strip()
            if desc and row_has_numbers(text, [ln.qty, ln.unit_price, ln.line_total]):
                inv.lines.append(InvoiceLine(
                    id=len(inv.lines) + 1, description=desc, qty=ln.qty, unit_price=ln.unit_price, line_total=ln.line_total,
                    is_fee=bool(_FEE.search(desc)), source=locate(ln.quote, text)))
            else:
                self.warnings.append(f"Dropped invoice line '{desc or '?'}': its numbers are not together on one row of the invoice.")
        if not inv.lines:
            raise ExtractionError("empty", "no usable invoice lines")

        def grounded(name: str, v: Decimal | None) -> Decimal | None:
            if v is None:
                return None
            if present(v, tokens):
                return v
            self.warnings.append(f"Ignored the invoice {name}: {v} is not in the invoice text.")
            return None

        inv.subtotal = grounded("subtotal", data.subtotal)
        inv.grand_total = grounded("total", data.grand_total)
        inv.reported_uptime_percent = grounded("uptime", data.reported_uptime_percent)
        taxes = [t for t in data.tax_lines if present(t.amount, tokens)]
        if taxes:  # summing the printed CGST/SGST rows is plain Decimal arithmetic, done here and not by the model
            inv.tax_amount = sum((t.amount for t in taxes), Decimal(0))
            pcts = [t.percent for t in taxes]
            if all(p is not None and present(p, tokens) for p in pcts):
                inv.tax_percent = sum((p for p in pcts if p is not None), Decimal(0))
        elif data.tax_lines:
            self.warnings.append("Ignored the invoice tax rows: their amounts are not in the invoice text.")
        return inv
