"""Rule-based extractor (regex + patterns). Always available, no network, deterministic.

It understands the six v1 clause types in common English phrasings. Anything with a
rupee amount or % that it cannot classify goes to ContractTerms.unparsed so the
review screen can show it instead of silently dropping it.
"""
from __future__ import annotations

import re
from decimal import Decimal

from ..audit.money import parse_amount
from ..schemas import (
    ContractTerms,
    FeeRule,
    Invoice,
    InvoiceLine,
    PriceTerm,
    SlaTerm,
    SourceRef,
    Tier,
    TieredPricing,
    VolumeDiscount,
)
from .base import Extractor

NUM = r"\d[\d,]*(?:\.\d+)?"
UNIT = r"(?:units?|pieces?|pcs?|items?|licen[cs]es?|seats?|users?|kgs?|litres?|liters?|hours?|hrs?|months?|days?|box(?:es)?|sets?|nos)"
FEE_WORDS = {
    "handling", "freight", "shipping", "delivery", "packaging", "packing", "insurance", "processing",
    "convenience", "administrative", "admin", "service", "fuel", "late", "setup", "installation",
    "documentation", "courier", "loading", "unloading", "transport", "transportation", "cartage",
    "forwarding", "penalty", "mobilization", "miscellaneous", "platform",
}
_FEE_ALT = "|".join(sorted(FEE_WORDS))
STOP = {"a", "an", "the", "any", "no", "additional", "extra", "fixed", "flat", "other", "such",
        "applicable", "one-time", "onetime", "total", "same", "of", "per", "all", "hidden", "further",
        "separate", "similar", "these", "those", "and", "or"}
FEE_NOUN = r"(?:charges?|fees?|surcharges?)"


# ---------- text helpers ----------

def prep(s: str) -> str:
    """Normalise currency notation for matching: Rs. 500/- -> ₹500."""
    s = re.sub(r"(?i)\b(?:rs\.?|inr)\s*(?=-?\(?\d)", "₹", s)
    s = s.replace("/-", "")
    s = re.sub(r"(?i)(\d)\s*(?:per\s*cent|percent)\b", r"\1%", s)
    return re.sub(r"₹\s+", "₹", s)


_MARKER = re.compile(r"^\W*(?:\d{1,2}|[A-Za-z]|[ivxIVX]{1,4})\W*$")
_ABBREV = re.compile(r"(?i)\b(?:rs|no|e\.g|i\.e|approx|etc|inc|ltd|pvt|co|vs)\.?$")


def split_clauses(text: str) -> list[tuple[str, int, int]]:
    """Split into (clause, start, end) by line, then by sentence. Offsets index into `text`."""
    out: list[tuple[str, int, int]] = []
    pos = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        base = pos
        pos += len(raw)
        if not line.strip():
            continue
        start = 0
        cuts: list[tuple[int, int]] = []  # (segment_end, next_start)
        for m in re.finditer(r"[.;]\s+(?=[A-Z0-9₹(\"'])", line):
            seg = line[start:m.start() + 1].strip().rstrip(".;")
            if _MARKER.match(seg) or _ABBREV.search(seg):
                continue
            cuts.append((m.start() + 1, m.end()))
            start = m.end()
        bounds, s = [], 0
        for seg_end, nxt in cuts:
            bounds.append((s, seg_end))
            s = nxt
        bounds.append((s, len(line)))
        for a, b in bounds:
            seg = line[a:b]
            stripped = seg.strip()
            if stripped:
                lead = len(seg) - len(seg.lstrip())
                out.append((stripped, base + a + lead, base + a + lead + len(stripped)))
    return out


def _src(text: str, start: int, end: int) -> SourceRef:
    return SourceRef(text=text, start=start, end=end)


_BULLET = re.compile(r"^\s*(?:[-•*●▪]|\d{1,2}(?:\.\d{1,2})+\.?|\(?\d{1,2}[.)]|\(?[a-z][.)])\s+")
_TRAIL = re.compile(
    r"(?i)(?:\b(?:shall\s+be|shall\s+cost|will\s+be|will\s+cost|shall\s+be\s+priced\s+at|costs?|is|are|at|@|"
    r"priced\s+at|fixed\s+at|set\s+at|charged\s+at|billed\s+at|rate\s+of|price\s+of|price|rate|cost|"
    r"unit\s+price|supplied|sold|offered|available|billed|invoiced|charged|for)\b|[:=\-–—,;])+\s*$"
)


def clean_item(lead: str) -> str | None:
    s = _BULLET.sub("", lead.strip())
    s = re.sub(r"(?i)^(?:and|&|,|;)\s*", "", s).strip()
    m = re.search(r"(?i)\b(?:price|rate|cost)s?\s+(?:for|of)\s+(?:the\s+)?(?P<item>.+?)\s*"
                  r"(?:shall\s+be|will\s+be|is|are|:|=|-|–)\s*(?:fixed\s+at\s+|set\s+at\s+)?$", s)
    if m:
        s = m.group("item")
    else:
        prev = None
        while prev != s:
            prev, s = s, _TRAIL.sub("", s).strip()
        if ":" in s:
            s = s.rsplit(":", 1)[1].strip()
    s = re.sub(r"(?i)\b(?:tier(?:ed)?|slabs?|pricing)\b", "", s)
    s = re.sub(r"^(?:the|for|of)\s+", "", s.strip(" \"'“”()[]-–,;:."), flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" \"'“”-–,;:.")
    if not s or len(s) > 60 or not re.search(r"[A-Za-z]", s):
        return None
    return s


# ---------- clause classifiers ----------

_PRICE = re.compile(rf"₹(?P<amt>{NUM})\s*(?:/\s*{UNIT}\b|per\s+{UNIT}\b|each\b)", re.I)
_RANGE = re.compile(rf"(?P<lo>{NUM})\s*(?:-|–|—|to)\s*(?P<hi>{NUM})(?:\s*{UNIT})?\s*(?::|at|@|-|–|is|=)?\s*₹(?P<amt>{NUM})", re.I)
_OPEN = re.compile(
    rf"(?:(?P<plus>{NUM})(?:\s*{UNIT})?\s*(?:\+|and\s+above|or\s+more|and\s+over|and\s+more)|"
    rf"(?:above|over|more\s+than|beyond)\s+(?P<above>{NUM}))(?:\s*{UNIT})?\s*(?::|at|@|-|–|is|=)?\s*₹(?P<amt>{NUM})", re.I)
_NEG = re.compile(
    r"(?i)\bno\b|\bshall\s+not\b|\bwill\s+not\b|\bnot\s+(?:be\s+)?(?:charged|levied|billed|payable|permitted|allowed|applicable)\b|"
    r"\bfree\b|\bwaived\b|\bprohibited\b|\bforbidden\b|\bwithout\b|\binclusive\s+of\b|\b(?:is|are)\s+included\b|\bincludes\b")


def _int(s: str) -> int:
    return int(s.replace(",", ""))


def _is_sla(lc: str) -> bool:
    return ("credit" in lc) and bool(re.search(r"uptime|availability|\bsla\b", lc))


def _is_discount(lc: str) -> bool:
    return "discount" in lc or bool(re.search(r"\d\s*%\s*off\b", lc))


def _is_fee(c: str, lc: str) -> bool:
    return bool(
        re.search(rf"\b(?:{_FEE_ALT})\b\s*{FEE_NOUN}", lc)
        or re.search(rf"\bfree\s+(?:of\s+charge\s+)?(?:{_FEE_ALT})\b", lc)
        or re.search(rf"\b(?:{_FEE_ALT})\b[^.]{{0,25}}\b(?:is|are)\s+(?:free|included|complimentary)", lc)
        or re.search(rf"\binclusive\s+of\b[^.]{{0,40}}\b(?:{_FEE_ALT})\b", lc)
        or re.search(rf"\b[a-z][a-z-]*\s+{FEE_NOUN}\b[^₹]{{0,40}}₹", lc)
    )


def _gst(c: str) -> Decimal | None:
    kinds: dict[str, Decimal] = {}
    pat_a = re.compile(r"\b(CGST|SGST|IGST|GST|VAT|tax)\b\D{0,60}?(\d+(?:\.\d+)?)\s*%", re.I)
    pat_b = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(CGST|SGST|IGST|GST|VAT|tax)\b", re.I)
    for m in pat_a.finditer(c):
        kinds.setdefault(m.group(1).upper(), Decimal(m.group(2)))
    for m in pat_b.finditer(c):
        kinds.setdefault(m.group(2).upper(), Decimal(m.group(1)))
    for k in ("GST", "IGST", "VAT", "TAX"):
        if k in kinds:
            return kinds[k]
    if "CGST" in kinds and "SGST" in kinds:
        return kinds["CGST"] + kinds["SGST"]
    return None


def _sla(c: str, src: SourceRef) -> SlaTerm | None:
    up = (re.search(r"(?i)(?:below|under|less\s+than|lower\s+than)\s*(\d+(?:\.\d+)?)\s*%", c)
          or re.search(r"(?i)(\d+(?:\.\d+)?)\s*%\s*(?:monthly\s+)?(?:uptime|availability)", c))
    cr = (re.search(r"(?i)credits?\s*[:\-]?\s*(?:of|equal\s+to|equivalent\s+to)?\s*(\d+(?:\.\d+)?)\s*%", c)
          or re.search(r"(?i)(\d+(?:\.\d+)?)\s*%\s*(?:service\s+|sla\s+)?credit", c))
    if not (up and cr):
        return None
    return SlaTerm(min_uptime_percent=Decimal(up.group(1)), credit_percent=Decimal(cr.group(1)), source=src)


def _fees(c: str, src: SourceRef) -> list[FeeRule]:
    rules: list[FeeRule] = []
    allowed_names: set[str] = set()
    for m in re.finditer(rf"\b(?P<name>[a-z][a-z-]*)\s+{FEE_NOUN}\b[^₹.]{{0,40}}?₹(?P<amt>{NUM})", c, re.I):
        name = m.group("name").lower()
        if name in STOP:
            continue
        allowed_names.add(name)
        rules.append(FeeRule(name=f"{name} charge", allowed=True, max_amount=parse_amount(m.group("amt")), source=src))
    if _NEG.search(c):
        for w in re.findall(rf"\b(?:{_FEE_ALT})\b", c.lower()):
            if w not in allowed_names and all(r.name != f"{w} charge" for r in rules):
                rules.append(FeeRule(name=f"{w} charge", allowed=False, source=src))
    return rules


def _tier_heading_item(c: str) -> str | None:
    m = (re.search(r"(?i)tier(?:ed)?\s+(?:pricing|price|rates?|slabs?)\s+(?:for|of|on)\s+(?P<item>[^:;₹]+?)\s*(?::|;|$|–|-)", c)
         or re.search(r"(?i)(?P<item>[^:;₹]+?)\s*[:\-–]?\s*tier(?:ed)?\s+(?:pricing|price|rates?)", c))
    return clean_item(m.group("item")) if m else None


def _tiers_in(c: str) -> tuple[list[Tier], int | None]:
    tiers: list[Tier] = []
    first: int | None = None
    for m in _RANGE.finditer(c):
        tiers.append(Tier(from_qty=_int(m.group("lo")), to_qty=_int(m.group("hi")), unit_price=parse_amount(m.group("amt"))))
        first = m.start() if first is None else min(first, m.start())
    for m in _OPEN.finditer(c):
        lo = _int(m.group("plus")) if m.group("plus") else _int(m.group("above")) + 1
        tiers.append(Tier(from_qty=lo, to_qty=None, unit_price=parse_amount(m.group("amt"))))
        first = m.start() if first is None else min(first, m.start())
    return tiers, first


def _discount(c: str, src: SourceRef, known_items: list[str]) -> VolumeDiscount | None:
    pct = re.search(r"(\d+(?:\.\d+)?)\s*%", c)
    if not pct:
        return None
    strict = re.search(r"(?i)(?:above|over|exceeding|exceeds?|more\s+than|greater\s+than|beyond|in\s+excess\s+of)\s+(" + NUM + ")", c)
    incl = (re.search(r"(?i)(" + NUM + r")\s*" + UNIT + r"?\s*(?:or\s+more|and\s+above|or\s+above|and\s+over|or\s+higher|\+)", c)
            or re.search(r"(?i)(?:at\s+least|minimum\s+of|minimum|min\.?|not\s+less\s+than|from)\s+(" + NUM + ")", c))
    if strict:
        qty, inclusive = _int(strict.group(1)), False
    elif incl:
        qty, inclusive = _int(incl.group(1)), True
    else:
        return None
    lc = re.sub(r"[^a-z0-9]+", " ", c.lower())
    names_unknown_item = re.search(r"\b(?:on|for|of|to)\s+(?:the\s+)?[A-Z][A-Za-z0-9]", c)
    item = next((i for i in sorted(known_items, key=len, reverse=True)
                 if f" {re.sub(r'[^a-z0-9]+', ' ', i.lower()).strip()} " in f" {lc} "), None)
    if item is None and names_unknown_item:
        return None  # scoped to an item we could not identify: better unparsed than wrongly applied to everything
    return VolumeDiscount(item=item, min_qty=qty, inclusive=inclusive, percent=Decimal(pct.group(1)), source=src)


# ---------- the extractor ----------

class RulesExtractor(Extractor):
    name = "rules"

    def extract_contract(self, text: str) -> ContractTerms:
        t = ContractTerms()
        if m := re.search(r"(?im)^\s*(?:vendor|supplier|seller|service\s+provider)\s*[:\-]\s*(.+?)\s*$", text):
            t.vendor = m.group(1)
        if m := re.search(r"\b(\d{2}/\d{2}/\d{4})\b", text):
            t.contract_date = m.group(1)

        tier_acc: dict[str, TieredPricing] = {}
        tier_item: str | None = None
        tier_start: int | None = None  # where the heading line of the current tier block begins
        discounts: list[tuple[str, SourceRef]] = []

        for clause, start, end in split_clauses(text):
            c, lc, src = prep(clause), prep(clause).lower(), _src(clause, start, end)
            gst = _gst(c)
            if gst is not None and t.gst_percent is None:
                t.gst_percent = gst

            if _is_sla(lc):
                tier_item = None
                if t.sla is None and (sla := _sla(c, src)):
                    t.sla = sla
                elif re.search(r"₹|%", c):
                    t.unparsed.append(clause)
                continue
            if _is_discount(lc):
                tier_item = None
                discounts.append((c, src))
                continue
            if _is_fee(c, lc):
                tier_item = None
                rules = _fees(c, src)
                t.fee_rules += rules
                if not rules and re.search(r"₹|%", c):
                    t.unparsed.append(clause)
                continue

            tiers, first = _tiers_in(c)
            heading = _tier_heading_item(c)
            if tiers or (heading and re.search(r"(?i)tier|slab", c)):
                item = heading or (clean_item(c[:first]) if first else None) or tier_item
                if item:
                    tier_item = item
                    if not tiers:
                        tier_start = start  # a heading with no rows yet: the term's source will begin here
                    else:
                        head = start if tier_start is None else tier_start
                        acc = tier_acc.setdefault(item, TieredPricing(item=item, tiers=[], source=_src(text[head:end], head, end)))
                        tier_start = None
                        acc.tiers += tiers
                        if acc.source and acc.source.start is not None and end > (acc.source.end or 0):
                            acc.source = _src(text[acc.source.start:end], acc.source.start, end)
                else:
                    t.unparsed.append(clause)
                continue
            tier_item = None

            prices = list(_PRICE.finditer(c))
            if prices:
                prev = 0
                for m in prices:
                    item = clean_item(c[prev:m.start()])
                    prev = m.end()
                    if item:
                        t.prices.append(PriceTerm(item=item, unit_price=parse_amount(m.group("amt")), source=src))
                    else:
                        t.unparsed.append(clause)
                continue

            if gst is None and re.search(r"₹|\d\s*%", c):
                t.unparsed.append(clause)

        for acc in tier_acc.values():
            acc.tiers.sort(key=lambda x: x.from_qty)
            t.tiered.append(acc)

        known = [p.item for p in t.prices] + [x.item for x in t.tiered]
        for c, src in discounts:
            if d := _discount(c, src, known):
                t.volume_discounts.append(d)
            elif re.search(r"₹|%", c):  # a bare heading like "Volume discount." is not worth flagging
                t.unparsed.append(src.text)
        return t

    # ---------- invoice ----------

    _MONEY = r"\(?-?₹?\s?-?\d[\d,]*(?:\.\d+)?\)?"
    _LINE = re.compile(
        rf"^\s*(?:(?P<sr>\d{{1,3}})[.)]?\s+)?(?P<desc>[A-Za-z(].*?)\s+(?P<qty>-?{NUM})\s*(?:units?|nos\.?|pcs\.?|pieces)?"
        rf"\s+(?:[@x×]\s*)?(?P<rate>{_MONEY})\s+(?P<amt>{_MONEY})\s*$", re.I)
    _FEE_LINE = re.compile(
        rf"^\s*(?:\d{{1,3}}[.)]\s+)?(?P<desc>[A-Za-z][^\d₹]*?(?:{FEE_NOUN}|credit))\s*[:\-]?\s*(?P<amt>{_MONEY})\s*$", re.I)
    _SUMMARY = re.compile(
        r"(?i)^\s*(?:sub\s*-?\s*total|grand\s+total|total|gst|igst|cgst|sgst|vat|tax|round(?:ing)?[\s-]*off|"
        r"amount\s+in\s+words|balance|uptime|availability)\b")

    @staticmethod
    def _last_number(s: str) -> Decimal | None:
        s = re.sub(r"\d+(?:\.\d+)?\s*%", " ", s)
        nums = re.findall(r"-?\d[\d,]*(?:\.\d+)?", s)
        return parse_amount(nums[-1]) if nums else None

    def extract_invoice(self, text: str) -> Invoice:
        inv = Invoice(lines=[])
        if m := re.search(r"(?im)^\s*(?:vendor|supplier|seller|from)\s*[:\-]\s*(.+?)\s*$", text):
            inv.vendor = m.group(1)
        if m := re.search(r"(?i)invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]*)", text):
            inv.invoice_no = m.group(1)
        if m := (re.search(r"(?i)date[d]?\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})", text) or re.search(r"\b(\d{2}/\d{2}/\d{4})\b", text)):
            inv.invoice_date = m.group(1)
        if m := re.search(r"(?i)(?:uptime|availability)[^\d\n]{0,40}(\d+(?:\.\d+)?)\s*%", text):
            inv.reported_uptime_percent = Decimal(m.group(1))

        tax_amt, tax_pct, seen_tax = Decimal(0), Decimal(0), False
        for clause, start, end in split_clauses(text):
            c = prep(clause).replace("|", "  ").strip()
            if self._SUMMARY.match(c):
                lc = c.lower()
                amt = self._last_number(c)
                if re.match(r"\s*sub\s*-?\s*total", lc):
                    inv.subtotal = amt
                elif re.match(r"\s*(?:gst|igst|cgst|sgst|vat|tax)\b", lc):
                    if amt is not None:
                        seen_tax, tax_amt = True, tax_amt + amt
                        if pm := re.search(r"(\d+(?:\.\d+)?)\s*%", c):
                            tax_pct += Decimal(pm.group(1))
                elif re.match(r"\s*(?:grand\s+total|total)", lc):
                    inv.grand_total = amt
                continue
            m = self._LINE.match(c)
            if m:
                desc, qty, rate, amt = m.group("desc").strip(), m.group("qty"), m.group("rate"), m.group("amt")
                inv.lines.append(InvoiceLine(
                    id=len(inv.lines) + 1, description=desc, qty=parse_amount(qty), unit_price=parse_amount(rate),
                    line_total=parse_amount(amt), is_fee=bool(re.search(rf"(?i){FEE_NOUN}\b", desc)),
                    source=_src(clause, start, end)))
                continue
            m = self._FEE_LINE.match(c)
            if m:
                amt = parse_amount(m.group("amt"))
                inv.lines.append(InvoiceLine(
                    id=len(inv.lines) + 1, description=m.group("desc").strip(), qty=Decimal(1), unit_price=amt,
                    line_total=amt, is_fee=bool(re.search(rf"(?i){FEE_NOUN}\b", m.group("desc"))),
                    source=_src(clause, start, end)))
        if seen_tax:
            inv.tax_amount = tax_amt
            inv.tax_percent = tax_pct or None
        return inv
