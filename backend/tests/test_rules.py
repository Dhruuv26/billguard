"""Rule-based extractor tests: several phrasings per clause type, invoice parsing, and the sample end to end."""
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.audit.engine import audit
from app.extraction.rules import RulesExtractor, split_clauses
from app.schemas import FindingType as T

EX = RulesExtractor()
SAMPLES = Path(__file__).resolve().parent.parent / "data" / "samples"


def c(text):
    return EX.extract_contract(text)


# ---------------------------------------------------------------- flat price

@pytest.mark.parametrize("text", [
    "Widget A: ₹500 per unit.",
    "Widget A - Rs. 500/unit",
    "The price of Widget A is ₹500 per unit.",
    "Unit price for Widget A shall be INR 500 per piece.",
    "1. Widget A ₹500/- each",
    "Widget A shall cost Rs 500 per unit",
])
def test_flat_price_phrasings(text):
    t = c(text)
    assert [(p.item, p.unit_price) for p in t.prices] == [("Widget A", D(500))]


def test_several_prices_in_one_sentence():
    t = c("Widget A ₹500 per unit, Widget B ₹300 per unit and Cable 5m ₹45.50 each.")
    assert [(p.item, p.unit_price) for p in t.prices] == [("Widget A", D(500)), ("Widget B", D(300)), ("Cable 5m", D("45.50"))]


def test_indian_grouping_in_price():
    assert c("Server rack: ₹1,24,500 per unit.").prices[0].unit_price == D(124500)


# ---------------------------------------------------------------- volume discount

@pytest.mark.parametrize("text,qty,inclusive", [
    ("A discount of 10% applies on orders above 100 units.", 100, False),
    ("10% discount for quantities exceeding 100 units.", 100, False),
    ("Orders of more than 100 units get 10% off.", 100, False),
    ("10% discount on orders of 100 units or more.", 100, True),
    ("10% discount for a minimum of 100 units.", 100, True),
    ("10% discount applies from 1,000 units.", 1000, True),
])
def test_volume_discount_phrasings(text, qty, inclusive):
    d = c("Widget A: ₹500 per unit.\n" + text).volume_discounts
    assert len(d) == 1
    assert (d[0].min_qty, d[0].inclusive, d[0].percent) == (qty, inclusive, D(10))


def test_discount_is_scoped_to_a_named_item_else_global():
    t = c("Widget A: ₹500 per unit. Widget B: ₹300 per unit. 5% discount on Widget B above 50 units. 2% discount on all orders above 500 units.")
    assert [(d.item, d.percent) for d in t.volume_discounts] == [("Widget B", D(5)), (None, D(2))]


# ---------------------------------------------------------------- tiered

def test_tiers_on_separate_lines():
    t = c("Tiered pricing for Widget A:\n- 1-100 units: ₹500\n- 101-500 units: ₹450\n- 501 and above: ₹400")
    assert t.prices == []
    tp = t.tiered[0]
    assert tp.item == "Widget A"
    assert [(x.from_qty, x.to_qty, x.unit_price) for x in tp.tiers] == [(1, 100, D(500)), (101, 500, D(450)), (501, None, D(400))]


def test_tiers_in_one_sentence_with_above_syntax():
    t = c("Widget A tiered pricing: 1 to 100 units at ₹500, 101-500 units at ₹450, above 500 units at ₹400.")
    assert [(x.from_qty, x.to_qty) for x in t.tiered[0].tiers] == [(1, 100), (101, 500), (501, None)]


# ---------------------------------------------------------------- fees

def test_forbidden_fee_lists():
    t = c("No handling, freight or packaging charges shall be levied.")
    assert {(r.name, r.allowed) for r in t.fee_rules} == {("handling charge", False), ("freight charge", False), ("packaging charge", False)}


@pytest.mark.parametrize("text", [
    "Delivery is free of charge.", "Free delivery on all orders.", "Prices are inclusive of delivery.",
])
def test_free_or_included_means_not_chargeable(text):
    assert [(r.name, r.allowed) for r in c(text).fee_rules] == [("delivery charge", False)]


@pytest.mark.parametrize("text", [
    "A one-time installation fee of ₹5,000 is payable.",
    "Installation charges not exceeding ₹5,000 are permitted.",
    "Installation Charge: ₹5000",
])
def test_allowed_fee_with_cap(text):
    r = c(text).fee_rules
    assert [(x.name, x.allowed, x.max_amount) for x in r] == [("installation charge", True, D(5000))]


def test_no_fees_other_than_one_allowed_fee():
    r = c("No fees other than a one-time installation fee of ₹5,000 shall apply.").fee_rules
    assert [(x.name, x.allowed) for x in r] == [("installation charge", True)]


def test_delivery_not_included_is_not_read_as_forbidding_delivery():
    assert c("Widget A: ₹500 per unit; delivery not included.").fee_rules == []


# ---------------------------------------------------------------- GST

@pytest.mark.parametrize("text,rate", [
    ("GST at 18% shall be charged extra.", 18),
    ("All prices are exclusive of GST @ 18%.", 18),
    ("Tax: 12%", 12),
    ("Prices are subject to 5% GST.", 5),
    ("CGST 9% and SGST 9% apply.", 18),
    ("IGST at 28%.", 28),
])
def test_gst_phrasings(text, rate):
    assert c(text).gst_percent == D(rate)


# ---------------------------------------------------------------- SLA

@pytest.mark.parametrize("text", [
    "If monthly uptime falls below 99.5%, the Buyer receives a credit of 5% of the monthly charges.",
    "Uptime under 99.5% entitles the Customer to a 5% service credit.",
    "Should availability drop below 99.5%, a credit of 5% shall be applied.",
])
def test_sla_phrasings(text):
    s = c(text).sla
    assert (s.min_uptime_percent, s.credit_percent) == (D("99.5"), D(5))


# ---------------------------------------------------------------- misc

def test_unrecognised_money_clause_is_reported_not_dropped():
    t = c("Late payment attracts interest of 2% per month on the outstanding balance.")
    assert len(t.unparsed) == 1


def test_headings_are_not_flagged_as_unparsed():
    assert c("2. Volume discount.\n3. Fees.\n4. Tax.").unparsed == []


def test_vendor_and_date():
    t = c("Vendor: Sharma Industrial Supplies Pvt Ltd\nDate: 01/04/2026")
    assert (t.vendor, t.contract_date) == ("Sharma Industrial Supplies Pvt Ltd", "01/04/2026")


def test_clause_offsets_point_at_the_original_text():
    text = "1. Pricing. Widget A: Rs. 500 per unit. Widget B: Rs. 300 per unit."
    for clause, s, e in split_clauses(text):
        assert text[s:e] == clause
    t = c(text)
    assert [text[p.source.start:p.source.end] for p in t.prices] == ["Widget A: Rs. 500 per unit.", "Widget B: Rs. 300 per unit."]


def test_rs_abbreviation_does_not_split_sentences():
    assert [x[0] for x in split_clauses("Widget A: Rs. 500 per unit. Next sentence.")] == ["Widget A: Rs. 500 per unit.", "Next sentence."]


# ---------------------------------------------------------------- invoice

INVOICE = """TAX INVOICE
Vendor: Sharma Industrial Supplies Pvt Ltd
Invoice No: INV-2026-0412
Date: 15/11/2026
Sr  Description      Qty   Rate      Amount
1   Widget A         120   ₹500.00   ₹60,000.00
2   Cable 5m         1,000 45.50     45,500.00
3   Handling Charge  1     250.00    250.00
4   SLA Credit       1     -2,000.00 -2,000.00
Freight Charge: 400.00
Subtotal                          1,04,150.00
CGST @ 9%                         9,373.50
SGST @ 9%                         9,373.50
Grand Total                       1,22,897.00
Uptime for the month: 99.1%
"""


def test_invoice_header_lines_and_summary():
    inv = EX.extract_invoice(INVOICE)
    assert (inv.vendor, inv.invoice_no, inv.invoice_date) == ("Sharma Industrial Supplies Pvt Ltd", "INV-2026-0412", "15/11/2026")
    assert [(l.id, l.description, l.qty, l.unit_price, l.line_total, l.is_fee) for l in inv.lines] == [
        (1, "Widget A", D(120), D(500), D(60000), False),
        (2, "Cable 5m", D(1000), D("45.50"), D("45500.00"), False),
        (3, "Handling Charge", D(1), D(250), D(250), True),
        (4, "SLA Credit", D(1), D(-2000), D(-2000), False),
        (5, "Freight Charge", D(1), D(400), D(400), True),
    ]
    assert (inv.subtotal, inv.tax_amount, inv.tax_percent, inv.grand_total) == (D("104150.00"), D("18747.00"), D(18), D("122897.00"))
    assert inv.reported_uptime_percent == D("99.1")


def test_invoice_line_source_is_the_original_text():
    inv = EX.extract_invoice(INVOICE)
    assert inv.lines[0].source.text.startswith("1   Widget A") and INVOICE[inv.lines[0].source.start:inv.lines[0].source.end] == inv.lines[0].source.text


def test_pipe_free_invoice_without_serial_numbers():
    inv = EX.extract_invoice("Widget A 120 500.00 60,000.00\nGST 18% 10,800.00")
    assert inv.lines[0].description == "Widget A" and inv.tax_amount == D("10800.00")


# ---------------------------------------------------------------- sample, end to end

def test_sample_pair_end_to_end():
    contract = EX.extract_contract((SAMPLES / "sample_contract.txt").read_text(encoding="utf-8"))
    invoice = EX.extract_invoice((SAMPLES / "sample_invoice.txt").read_text(encoding="utf-8"))
    assert contract.unparsed == []
    res = audit(contract, invoice, backend=EX.name)
    got = {(f.type, f.line_id): f.overcharge for f in res.findings}
    assert got == {
        (T.DISCOUNT_MISSED, 1): D("6000.00"),
        (T.PRICE_MISMATCH, 2): D("1500.00"),
        (T.DUPLICATE_LINE, 3): D("16500.00"),
        (T.UNAUTHORIZED_FEE, 4): D("250.00"),
        (T.SLA_CREDIT_MISSING, None): D("3825.00"),
    }
    assert (res.findings_total, res.gst_on_overcharges, res.total_overcharge) == (D("28075.00"), D("5053.50"), D("33128.50"))


# ---------------------------------------------------------------- regressions found by the synthetic evaluation

def test_tier_heading_item_may_contain_digits():
    t = c("Tiered pricing for Packaging Tape 48mm:\n- 1-50 units: INR 56\n- 51-500 units: INR 51.50\n- above 500 units: INR 47.50")
    assert t.tiered[0].item == "Packaging Tape 48mm" and len(t.tiered[0].tiers) == 3


def test_open_ended_tier_with_unit_word_before_and_above():
    t = c("Tiered pricing for Widget A:\n- 1-100 units: ₹8\n- 101-300 units: ₹7.50\n- 301 units and above: ₹7")
    assert [(x.from_qty, x.to_qty) for x in t.tiered[0].tiers] == [(1, 100), (101, 300), (301, None)]


def test_supplied_at_phrasing():
    assert [(p.item, p.unit_price) for p in c("Cotton Waste Cloth shall be supplied at Rs. 61 per kg.").prices] == [("Cotton Waste Cloth", D(61))]


def test_per_cent_is_read_as_percent():
    assert c("Goods and Services Tax shall be payable at the prevailing rate of 18 per cent.").gst_percent == D(18)
    s = c("Service credits: 2% of the monthly fee if availability is less than 99 per cent.").sla
    assert (s.min_uptime_percent, s.credit_percent) == (D(99), D(2))


def test_negative_amount_after_rs():
    inv = EX.extract_invoice("1 SLA Credit 1 nos Rs. -2,500.00 Rs. -2,500.00")
    assert inv.lines[0].line_total == D("-2500.00")


def test_discount_naming_an_unknown_item_is_not_applied_globally():
    t = c("Widget A: ₹500 per unit.\nOrders for Gadget Z above 50 units get 15% off.")
    assert t.volume_discounts == [] and len(t.unparsed) == 1


def test_discount_findings_point_at_the_discount_clause_not_the_price_clause():
    contract = EX.extract_contract((SAMPLES / "sample_contract.txt").read_text(encoding="utf-8"))
    invoice = EX.extract_invoice((SAMPLES / "sample_invoice.txt").read_text(encoding="utf-8"))
    res = audit(contract, invoice)
    missed = next(f for f in res.findings if f.type == T.DISCOUNT_MISSED)
    assert "10% applies" in missed.contract_source.text and "per unit" not in missed.contract_source.text
    price = next(f for f in res.findings if f.type == T.PRICE_MISMATCH)
    assert price.contract_source.text.startswith("Widget B")
