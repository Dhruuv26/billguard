"""Checks that an LLM only COPIED numbers, never invented them.

Every number the model returns must appear in the source text, as digits ("1,24,500") or in words ("ten percent",
"five lakh"). A term whose numbers are not in the text is dropped by the caller. This is what keeps an LLM from
quietly changing a price: it may extract, it may not make things up.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ..schemas import SourceRef
from .rules import split_clauses

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_SCALE = {"thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "crore": 10_000_000, "crores": 10_000_000}


def word_numbers(text: str) -> set[Decimal]:
    """'five lakh fifty thousand' -> 550000, 'twenty five' -> 25, 'one hundred and five' -> 105."""
    out: set[Decimal] = set()
    total = cur = 0
    used = False
    for w in re.findall(r"[a-z]+|[^a-z\s-]", text.lower()):  # any punctuation or digit ends a number phrase
        if w in _ONES:
            cur += _ONES[w]; used = True
        elif w in _TENS:
            cur += _TENS[w]; used = True
        elif w == "hundred":
            cur = (cur or 1) * 100; used = True
        elif w in _SCALE:
            total += (cur or 1) * _SCALE[w]; cur = 0; used = True
        elif w == "and" and used:
            continue
        else:
            if used:
                out.add(Decimal(total + cur))
            total = cur = 0
            used = False
    if used:
        out.add(Decimal(total + cur))
    return out


def number_tokens(text: str) -> set[Decimal]:
    out: set[Decimal] = set()
    for m in _NUM.finditer(text):
        try:
            out.add(Decimal(m.group().replace(",", "")))
        except InvalidOperation:
            pass
    return out | word_numbers(text)


def present(value: Decimal, tokens: set[Decimal], slack: int = 0) -> bool:
    """Is |value| one of the numbers in the text? `slack` allows +/-N for derived bounds ("above 500" -> 501)."""
    v = abs(value)
    return any((v + k) in tokens for k in range(-slack, slack + 1))


def locate(quote: str | None, text: str) -> SourceRef | None:
    """Find the model's quoted sentence in the text so the UI can highlight it. Whitespace-insensitive."""
    q = (quote or "").strip()
    if len(q) < 4:
        return None
    i = text.find(q)
    if i >= 0:
        return SourceRef(text=q, start=i, end=i + len(q))
    m = re.search(r"\s+".join(re.escape(w) for w in q.split()), text, re.I)
    return SourceRef(text=m.group(), start=m.start(), end=m.end()) if m else None


def row_has_numbers(text: str, values: list[Decimal]) -> bool:
    """Do all these numbers appear together on ONE line of the text? Catches numbers lifted from different rows."""
    return any(all(present(v, toks) for v in values) for toks in (number_tokens(line) for line in text.splitlines()))


def clause_at(text: str, ref: SourceRef | None) -> str | None:
    """The whole sentence that contains a located quote, or None if the quote could not be located."""
    if ref is None or ref.start is None:
        return None
    for clause, s, e in split_clauses(text):
        if s <= ref.start < e or (s < (ref.end or 0) <= e):
            return clause
    return ref.text


def clause_tokens(text: str, ref: SourceRef | None) -> set[Decimal] | None:
    """Numbers in the sentence that holds a quoted source, or None if the quote could not be located."""
    clause = clause_at(text, ref)
    return None if clause is None else number_tokens(clause)
