"""Decimal money helpers: rounding to paise, comparison tolerances, Indian formatting."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

PAISE = Decimal("0.01")
TOL = Decimal("0.01")  # two money amounts closer than this are "equal"
PRICE_TOL = Decimal("0.005")  # unit prices are quoted to the paisa, so allow half a paisa


def D(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q(value) -> Decimal:
    """Round to paise, half-up (2.675 -> 2.68, unlike float round())."""
    return D(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def close(a, b, tol: Decimal = TOL) -> bool:
    return abs(D(a) - D(b)) <= tol


def unit_close(a, b) -> bool:
    return close(a, b, PRICE_TOL)


def parse_amount(text: str) -> Decimal:
    """'₹1,24,500.50', 'Rs. 500/-', '(2,000.00)', '-₹300' -> Decimal."""
    s = text.strip()
    neg = s.startswith("(") or "-" in s.replace("/-", "")
    s = re.sub(r"(?i)rs\.?|inr|₹|/-|[,\s()\-]", "", s)
    try:
        value = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"not an amount: {text!r}") from None
    return -value if neg else value


def format_inr(value, decimals: int = 2) -> str:
    """Indian digit grouping: 12450000 -> ₹1,24,50,000.00"""
    v = D(value).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    neg = v < 0
    s = f"{abs(v):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    out = "₹" + whole + (f".{frac}" if decimals else "")
    return f"-{out}" if neg else out


def pct_str(value) -> str:
    """Decimal('18.00') -> '18', Decimal('99.5') -> '99.5'"""
    return format(D(value).normalize(), "f")
