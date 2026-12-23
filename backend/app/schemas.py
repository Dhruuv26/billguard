"""Pydantic models shared by the extraction, audit and API layers.

Money is always Decimal (never float). JSON serialisation turns Decimals into strings.
"""
from __future__ import annotations

from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class ClauseType(str, Enum):
    FLAT_PRICE = "flat_price"
    VOLUME_DISCOUNT = "volume_discount"
    TIERED = "tiered"
    FEE_RULE = "fee_rule"
    TAX = "tax"
    SLA_CREDIT = "sla_credit"


class SourceRef(BaseModel):
    """Exact snippet of the parsed text a term or line came from (for highlighting)."""

    text: str
    start: int | None = None
    end: int | None = None


# ---------- contract side ----------

class PriceTerm(BaseModel):
    item: str
    unit_price: Decimal
    source: SourceRef | None = None


class VolumeDiscount(BaseModel):
    item: str | None = None  # None = applies to every item
    min_qty: int
    inclusive: bool = False  # False: "above 100" (qty > 100). True: "100 or more" (qty >= 100)
    percent: Decimal
    source: SourceRef | None = None


class Tier(BaseModel):
    from_qty: int
    to_qty: int | None = None  # None = open-ended
    unit_price: Decimal


class TieredPricing(BaseModel):
    """The tier that the line quantity falls in sets the unit price for ALL units on that line."""

    item: str
    tiers: list[Tier]
    source: SourceRef | None = None


class FeeRule(BaseModel):
    name: str  # e.g. "handling charge"
    allowed: bool
    max_amount: Decimal | None = None  # cap on the billed fee amount, if allowed
    source: SourceRef | None = None


class SlaTerm(BaseModel):
    min_uptime_percent: Decimal  # e.g. 99.5
    credit_percent: Decimal  # % of the charges credited back
    applies_to: str | None = None  # None = all non-fee lines
    source: SourceRef | None = None


class ContractTerms(BaseModel):
    vendor: str | None = None
    contract_date: str | None = None  # DD/MM/YYYY
    prices: list[PriceTerm] = Field(default_factory=list)
    volume_discounts: list[VolumeDiscount] = Field(default_factory=list)
    tiered: list[TieredPricing] = Field(default_factory=list)
    fee_rules: list[FeeRule] = Field(default_factory=list)
    gst_percent: Decimal | None = None
    sla: SlaTerm | None = None
    unparsed: list[str] = Field(default_factory=list)  # clauses with money/% the extractor did not understand


# ---------- invoice side ----------

class InvoiceLine(BaseModel):
    id: int
    description: str
    qty: Decimal
    unit_price: Decimal
    line_total: Decimal
    is_fee: bool = False
    source: SourceRef | None = None


class Invoice(BaseModel):
    vendor: str | None = None
    invoice_no: str | None = None
    invoice_date: str | None = None  # DD/MM/YYYY
    lines: list[InvoiceLine]
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_percent: Decimal | None = None
    grand_total: Decimal | None = None
    reported_uptime_percent: Decimal | None = None


# ---------- audit output ----------

class FindingType(str, Enum):
    PRICE_MISMATCH = "price_mismatch"
    DISCOUNT_MISSED = "discount_missed"
    DISCOUNT_WRONG = "discount_wrong"
    UNAUTHORIZED_FEE = "unauthorized_fee"
    EXCESS_FEE = "excess_fee"
    DUPLICATE_LINE = "duplicate_line"
    ARITHMETIC_ERROR = "arithmetic_error"
    TAX_ERROR = "tax_error"
    SLA_CREDIT_MISSING = "sla_credit_missing"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Finding(BaseModel):
    type: FindingType
    severity: Severity
    line_id: int | None  # None for invoice-level findings (totals, tax, SLA)
    expected: Decimal
    billed: Decimal
    overcharge: Decimal  # rupees, never negative
    explanation: str
    contract_source: SourceRef | None = None
    invoice_source: SourceRef | None = None


class AuditRequest(BaseModel):
    contract: ContractTerms  # possibly edited by the user on the review screen
    invoice: Invoice


class AuditResult(BaseModel):
    findings: list[Finding]
    findings_total: Decimal  # sum of finding overcharges, before GST on them
    gst_on_overcharges: Decimal  # GST that was also paid on the overbilled amounts
    total_overcharge: Decimal  # findings_total + gst_on_overcharges (the hero number)
    notes: list[str] = Field(default_factory=list)  # skipped checks, underbilling, unmatched items
    extraction_backend: str = ""
    fell_back: bool = False
