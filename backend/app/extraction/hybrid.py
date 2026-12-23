"""Rules first, AI for what Rules could not read.

Measured on 30 synthetic pairs, a 3B local model read worse than Rules on almost every clause type and invoice line,
and was 5000x slower. So the model is used only where Rules has nothing:
  contract: Rules reads it all, then the model is shown ONLY the clauses Rules did not understand.
  invoice:  Rules reads the table; the model is used only if Rules found no lines or no totals.
Whatever the model adds is checked against the document (see llm.py) and listed as "AI read this", so it is easy to check.
"""
from __future__ import annotations

import re

from ..schemas import ContractTerms, Invoice
from .base import Extractor
from .clients import LlmClient
from .llm import LlmExtractor
from .rules import RulesExtractor, _gst, prep, split_clauses

_HEADER = re.compile(r"(?i)^\s*(?:vendor|supplier|seller|buyer|date|between|invoice)\b")
_NUMERIC = re.compile(r"(?i)₹|\brs\b|\binr\b|%|per\s*cent|percent|rupee")
_KEYWORD = re.compile(r"(?i)fee|charge|cost|free\b|inclusive|discount|rebate|credit|uptime|availability|tier|slab|\bgst\b|\btax\b")
MAX_CONTEXT = 12_000


def _spans(c: ContractTerms) -> list[tuple[int, int]]:
    terms = [*c.prices, *c.tiered, *c.volume_discounts, *c.fee_rules]
    if c.sla:
        terms.append(c.sla)
    return [(t.source.start, t.source.end) for t in terms if t.source and t.source.start is not None and t.source.end is not None]


def residual_text(text: str, base: ContractTerms) -> str:
    """The clauses that carry a price, percentage or fee wording but were not turned into any term by Rules,
    each with the clause before it for context (e.g. the item name above a tier row). Empty if Rules understood everything."""
    clauses = split_clauses(text)
    spans = _spans(base)
    picked: list[int] = []
    for i, (c, s, e) in enumerate(clauses):
        if any(s < se and ss < e for ss, se in spans):
            continue  # Rules already turned this clause into a term
        if base.gst_percent is not None and _gst(prep(c)) is not None:
            continue
        if _HEADER.match(c):
            continue
        if _NUMERIC.search(c) or (_KEYWORD.search(c) and len(c.split()) >= 4):  # a lone heading like "3. Fees" is not worth a call
            picked.append(i)
    keep = sorted({j for i in picked for j in (i - 1, i) if 0 <= j < len(clauses) and not _HEADER.match(clauses[j][0])})
    # clauses Rules already read are shown only for reference (e.g. the item name above a tier row), marked so the model skips them
    return "\n".join(clauses[j][0] if j in picked else f"[context] {clauses[j][0]}" for j in keep)[:MAX_CONTEXT] if picked else ""


def _quote(t) -> str:
    return (t.source.text if t.source else "").replace("\n", " ")[:140]


def merge_contract(base: ContractTerms, extra: ContractTerms, notes: list[str]) -> ContractTerms:
    """Add the model's terms to Rules' terms. Rules wins any conflict; the model only fills gaps."""
    known_items = {p.item.lower() for p in base.prices} | {t.item.lower() for t in base.tiered}
    spans = _spans(base)  # clauses Rules already turned into terms: the model's terms from those are duplicates, never added

    def duplicate(term) -> bool:
        src = term.source
        return bool(src and src.start is not None and any(src.start < se and ss < (src.end or 0) for ss, se in spans))
    fee_key = lambda n: re.sub(r"(?i)\b(?:charges?|fees?|surcharges?)\b", "", n).strip().lower()  # noqa: E731
    added: list[str] = []      # what to tell the user
    explained: list[str] = []  # source text of added terms, to clear matching "unread" clauses

    def take(term, fallback: str) -> None:
        added.append(_quote(term) or fallback)
        if term.source:
            explained.append(term.source.text)

    for p in extra.prices:
        if p.item.lower() not in known_items and not duplicate(p):
            base.prices.append(p); known_items.add(p.item.lower()); take(p, f"price for {p.item}")
    for t in extra.tiered:
        if t.item.lower() not in known_items and not duplicate(t):
            base.tiered.append(t); known_items.add(t.item.lower()); take(t, f"tiered price for {t.item}")
    for d in extra.volume_discounts:
        if not duplicate(d) and not any((d.min_qty, d.percent) == (x.min_qty, x.percent) for x in base.volume_discounts):
            base.volume_discounts.append(d); take(d, f"{d.percent}% discount")
    for f in extra.fee_rules:
        if not duplicate(f) and all(fee_key(f.name) != fee_key(x.name) for x in base.fee_rules):
            base.fee_rules.append(f); take(f, f.name)
    if base.gst_percent is None and extra.gst_percent is not None:
        base.gst_percent = extra.gst_percent
        added.append(f"GST {extra.gst_percent}%")
    if base.sla is None and extra.sla is not None and not duplicate(extra.sla):
        base.sla = extra.sla; take(extra.sla, "SLA credit clause")

    base.unparsed = [u for u in base.unparsed if not any(u in q or q in u for q in explained)]
    base.unparsed.extend(x for x in extra.unparsed if x not in base.unparsed)
    for a in added[:5]:
        notes.append(f"AI read this clause, which Rules could not: “{a}”. Check it in the tables.")
    if len(added) > 5:
        notes.append(f"AI read {len(added) - 5} more clauses that Rules could not. Check the tables.")
    return base


class HybridExtractor(Extractor):
    def __init__(self, client: LlmClient):
        self.llm = LlmExtractor(client)
        self.rules = RulesExtractor()
        self.name, self.label = client.name, f"{client.label} + Rules"
        self.warnings: list[str] = self.llm.warnings
        self.llm_calls = 0
        self.llm_error: Exception | None = None  # set when the model failed; Rules' answer is still returned

    def extract_contract(self, text: str) -> ContractTerms:
        base = self.rules.extract_contract(text)
        focus = residual_text(text, base)
        if not focus:
            return base
        self.llm_calls += 1
        try:
            extra = self.llm.extract_contract(text, focus=focus, allow_empty=True,
                                              known_items=[*(p.item for p in base.prices), *(t.item for t in base.tiered)])
        except Exception as exc:  # noqa: BLE001
            self.llm_error = exc
            return base
        return merge_contract(base, extra, self.warnings)

    def extract_invoice(self, text: str) -> Invoice:
        base = self.rules.extract_invoice(text)
        if base.lines and (base.subtotal is not None or base.grand_total is not None):
            return base
        self.llm_calls += 1
        try:
            return self.llm.extract_invoice(text)
        except Exception as exc:  # noqa: BLE001
            self.llm_error = exc
            if base.lines:
                return base
            raise
