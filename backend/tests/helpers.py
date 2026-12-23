from decimal import Decimal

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


def line(id, desc, qty, rate, total=None, fee=False):
    total = D(qty) * D(rate) if total is None else D(total)
    return InvoiceLine(id=id, description=desc, qty=D(qty), unit_price=D(rate), line_total=total, is_fee=fee)


def inv(lines, **kw):
    return Invoice(lines=lines, **{k: (D(v) if isinstance(v, (int, str)) else v) for k, v in kw.items()})


def contract(prices=(("Widget A", 500),), discounts=(), tiers=(), fees=(), gst=None, sla=None):
    return ContractTerms(
        prices=[PriceTerm(item=i, unit_price=D(p)) for i, p in prices],
        volume_discounts=list(discounts),
        tiered=list(tiers),
        fee_rules=list(fees),
        gst_percent=None if gst is None else D(gst),
        sla=sla,
    )


def disc(pct, min_qty=100, inclusive=False, item=None):
    return VolumeDiscount(item=item, min_qty=min_qty, inclusive=inclusive, percent=D(pct))


def tiered(item, *tiers):
    return TieredPricing(item=item, tiers=[Tier(from_qty=a, to_qty=b, unit_price=D(p)) for a, b, p in tiers])


def fee(name, allowed=True, cap=None):
    return FeeRule(name=name, allowed=allowed, max_amount=None if cap is None else D(cap))


def sla(min_up="99.5", credit="5", applies_to=None):
    return SlaTerm(min_uptime_percent=D(min_up), credit_percent=D(credit), applies_to=applies_to)
