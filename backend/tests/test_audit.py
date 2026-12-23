"""Audit engine tests: every check, plus the edge cases that usually break money code."""
from decimal import Decimal as D

import pytest

from app.audit.checks import Ctx
from app.audit.engine import audit
from app.schemas import FindingType as T
from app.schemas import PriceTerm, Severity, SourceRef

from .helpers import contract, disc, fee, inv, line, sla, tiered


def kinds(res):
    return [f.type for f in res.findings]


def one(res, type_):
    hits = [f for f in res.findings if f.type == type_]
    assert len(hits) == 1, f"expected exactly one {type_}, got {kinds(res)}"
    return hits[0]


# ---------------------------------------------------------------- flat price

def test_correct_price_is_clean():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500)]))
    assert res.findings == []
    assert res.total_overcharge == D("0.00")


def test_unit_price_mismatch():
    res = audit(contract(), inv([line(1, "Widget A", 10, 550)]))
    f = one(res, T.PRICE_MISMATCH)
    assert (f.expected, f.billed, f.overcharge, f.line_id) == (D("5000.00"), D("5500.00"), D("500.00"), 1)
    assert "₹550.00" in f.explanation and "₹500.00" in f.explanation


def test_underbilling_is_a_note_not_an_overcharge():
    res = audit(contract(), inv([line(1, "Widget A", 10, 450)]))
    assert res.findings == []
    assert any("In your favour" in n for n in res.notes)


def test_item_not_in_contract_is_a_note():
    res = audit(contract(), inv([line(1, "Gadget Z", 5, 100)]))
    assert res.findings == []
    assert any("matches no item" in n for n in res.notes)


def test_description_with_extra_words_still_matches():
    res = audit(contract(), inv([line(1, "Widget A (blue, boxed)", 10, 550)]))
    assert kinds(res) == [T.PRICE_MISMATCH]


def test_longest_contract_name_wins():
    c = contract(prices=(("Widget A", 500), ("Widget A Pro", 700)))
    assert audit(c, inv([line(1, "Widget A Pro", 2, 700)])).findings == []
    assert kinds(audit(c, inv([line(1, "Widget A Pro", 2, 500)]))) == []  # underbilled vs 700, in favour


# ---------------------------------------------------------------- volume discount

def test_discount_missed():
    res = audit(contract(discounts=[disc(10)]), inv([line(1, "Widget A", 120, 500)]))
    f = one(res, T.DISCOUNT_MISSED)
    assert (f.expected, f.billed, f.overcharge) == (D("54000.00"), D("60000.00"), D("6000.00"))


def test_discount_applied_correctly():
    res = audit(contract(discounts=[disc(10)]), inv([line(1, "Widget A", 120, 450)]))
    assert res.findings == []


def test_exactly_at_threshold_strict_means_no_discount_owed():
    res = audit(contract(discounts=[disc(10, 100, inclusive=False)]), inv([line(1, "Widget A", 100, 500)]))
    assert res.findings == []


def test_exactly_at_threshold_strict_discount_given_anyway_is_in_your_favour():
    res = audit(contract(discounts=[disc(10, 100)]), inv([line(1, "Widget A", 100, 450)]))
    assert res.findings == []
    assert any("In your favour" in n for n in res.notes)


def test_one_above_threshold_strict_discount_owed():
    res = audit(contract(discounts=[disc(10, 100)]), inv([line(1, "Widget A", 101, 500)]))
    assert one(res, T.DISCOUNT_MISSED).overcharge == D("5050.00")


def test_exactly_at_threshold_inclusive_discount_owed():
    res = audit(contract(discounts=[disc(10, 100, inclusive=True)]), inv([line(1, "Widget A", 100, 500)]))
    assert one(res, T.DISCOUNT_MISSED).overcharge == D("5000.00")


def test_one_below_threshold_inclusive_no_discount():
    res = audit(contract(discounts=[disc(10, 100, inclusive=True)]), inv([line(1, "Widget A", 99, 500)]))
    assert res.findings == []


def test_partial_discount_is_discount_wrong():
    res = audit(contract(discounts=[disc(10)]), inv([line(1, "Widget A", 120, 475)]))
    f = one(res, T.DISCOUNT_WRONG)
    assert (f.expected, f.billed, f.overcharge) == (D("54000.00"), D("57000.00"), D("3000.00"))
    assert "5%" in f.explanation


def test_price_above_contract_even_with_discount_is_price_mismatch():
    res = audit(contract(discounts=[disc(10)]), inv([line(1, "Widget A", 120, 520)]))
    f = one(res, T.PRICE_MISMATCH)
    assert f.overcharge == D("8400.00")


def test_item_scoped_discount_does_not_apply_to_other_items():
    c = contract(prices=(("Widget A", 500), ("Widget B", 300)), discounts=[disc(10, item="Widget A")])
    assert audit(c, inv([line(1, "Widget B", 200, 300)])).findings == []


def test_highest_applicable_discount_wins():
    c = contract(discounts=[disc(5, 50), disc(10, 100)])
    assert audit(c, inv([line(1, "Widget A", 120, 450)])).findings == []
    assert kinds(audit(c, inv([line(1, "Widget A", 120, 475)]))) == [T.DISCOUNT_WRONG]


def test_rounding_within_half_a_paisa_passes():
    # 99.99 less 12.5% = 87.49125; vendor rounds the unit price to 87.49
    c = contract(prices=(("Widget A", "99.99"),), discounts=[disc("12.5", 10)])
    res = audit(c, inv([line(1, "Widget A", 11, "87.49", total="962.39")]))
    assert res.findings == []


def test_rounding_beyond_half_a_paisa_is_flagged_with_exact_paise():
    c = contract(prices=(("Widget A", "99.99"),), discounts=[disc("12.5", 10)])
    res = audit(c, inv([line(1, "Widget A", 11, "87.50", total="962.50")]))
    f = one(res, T.DISCOUNT_WRONG)
    assert f.expected == D("962.40") and f.overcharge == D("0.10")  # 11 x 87.49125 = 962.40375


# ---------------------------------------------------------------- tiered

TIERS = [tiered("Widget A", (1, 100, 500), (101, 500, 450), (501, None, 400))]


@pytest.mark.parametrize("qty,rate", [(1, 500), (100, 500), (101, 450), (500, 450), (501, 400), (5000, 400)])
def test_tier_boundaries_correct(qty, rate):
    assert audit(contract(prices=(), tiers=TIERS), inv([line(1, "Widget A", qty, rate)])).findings == []


def test_wrong_tier_price_at_boundary():
    res = audit(contract(prices=(), tiers=TIERS), inv([line(1, "Widget A", 101, 500)]))
    assert one(res, T.PRICE_MISMATCH).overcharge == D("5050.00")


def test_old_tier_price_in_top_tier():
    res = audit(contract(prices=(), tiers=TIERS), inv([line(1, "Widget A", 600, 450)]))
    assert one(res, T.PRICE_MISMATCH).overcharge == D("30000.00")


def test_quantity_in_tier_gap_is_a_note():
    t = [tiered("Widget A", (1, 10, 500), (20, None, 400))]
    res = audit(contract(prices=(), tiers=t), inv([line(1, "Widget A", 15, 500)]))
    assert res.findings == [] and any("no tier" in n for n in res.notes)


def test_volume_discount_stacks_on_tier_price():
    c = contract(prices=(), tiers=TIERS, discounts=[disc(10, 100)])
    assert audit(c, inv([line(1, "Widget A", 150, 405)])).findings == []
    assert kinds(audit(c, inv([line(1, "Widget A", 150, 450)]))) == [T.DISCOUNT_MISSED]


# ---------------------------------------------------------------- fees

def test_forbidden_fee():
    c = contract(fees=[fee("handling charge", allowed=False)])
    res = audit(c, inv([line(1, "Widget A", 10, 500), line(2, "Handling Charge", 1, 250, fee=True)]))
    f = one(res, T.UNAUTHORIZED_FEE)
    assert (f.expected, f.billed, f.overcharge, f.line_id) == (D("0.00"), D("250.00"), D("250.00"), 2)


def test_fee_under_and_exactly_at_cap_is_fine():
    c = contract(prices=(), fees=[fee("installation charge", cap=5000)])
    assert audit(c, inv([line(1, "Installation Charge", 1, 4000, fee=True)])).findings == []
    assert audit(c, inv([line(1, "Installation Charge", 1, 5000, fee=True)])).findings == []


def test_fee_over_cap_flags_only_the_excess():
    c = contract(prices=(), fees=[fee("installation charge", cap=5000)])
    f = one(audit(c, inv([line(1, "Installation Charge", 1, 6000, fee=True)])), T.EXCESS_FEE)
    assert (f.expected, f.billed, f.overcharge) == (D("5000.00"), D("6000.00"), D("1000.00"))


def test_allowed_fee_without_cap_is_fine():
    c = contract(prices=(), fees=[fee("freight charge")])
    assert audit(c, inv([line(1, "Freight Charge", 1, 9999, fee=True)])).findings == []


def test_fee_not_listed_in_contract_is_unauthorized():
    res = audit(contract(), inv([line(1, "Freight Charge", 1, 400, fee=True)]))
    assert "does not list" in one(res, T.UNAUTHORIZED_FEE).explanation


def test_fee_rule_matches_words_inside_longer_description():
    c = contract(fees=[fee("handling charge", allowed=False)])
    res = audit(c, inv([line(1, "Handling & Packing Charges", 1, 100, fee=True)]))
    assert kinds(res) == [T.UNAUTHORIZED_FEE]


def test_fee_looking_line_that_is_a_contract_item_is_price_checked_not_fee_checked():
    c = contract(prices=(("Service Charge", 1000),))
    res = audit(c, inv([line(1, "Service Charge", 1, 1200, fee=True)]))
    assert kinds(res) == [T.PRICE_MISMATCH]


# ---------------------------------------------------------------- duplicates

def test_duplicate_line():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500), line(2, "Widget A", 10, 500)]))
    f = one(res, T.DUPLICATE_LINE)
    assert f.line_id == 2 and f.overcharge == D("5000.00")


def test_duplicate_is_not_double_counted_with_price_error():
    res = audit(contract(), inv([line(1, "Widget A", 10, 550), line(2, "Widget A", 10, 550)]))
    assert sorted(kinds(res), key=str) == sorted([T.PRICE_MISMATCH, T.DUPLICATE_LINE], key=str)
    assert res.findings_total == D("6000.00")  # 500 price error on line 1 + 5,500 duplicate; nothing twice


def test_same_item_different_quantity_is_not_a_duplicate():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500), line(2, "Widget A", 11, 500)]))
    assert res.findings == []


def test_identical_zero_amount_lines_are_not_duplicates():
    res = audit(contract(), inv([line(1, "Widget A", 0, 500), line(2, "Widget A", 0, 500)]))
    assert res.findings == []


# ---------------------------------------------------------------- arithmetic

def test_line_total_inflated():
    f = one(audit(contract(), inv([line(1, "Widget A", 10, 500, total=5200)])), T.ARITHMETIC_ERROR)
    assert (f.expected, f.billed, f.overcharge) == (D("5000.00"), D("5200.00"), D("200.00"))


def test_line_total_lower_than_qty_times_rate_is_a_note():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500, total=4900)]))
    assert res.findings == [] and any("In your favour" in n for n in res.notes)


def test_zero_quantity_with_nonzero_total():
    res = audit(contract(), inv([line(1, "Widget A", 0, 500, total=500)]))
    f = one(res, T.ARITHMETIC_ERROR)
    assert f.expected == D("0.00") and f.overcharge == D("500.00")
    assert kinds(res) == [T.ARITHMETIC_ERROR]  # no price finding on a zero-quantity line


def test_zero_quantity_zero_total_is_clean():
    assert audit(contract(), inv([line(1, "Widget A", 0, 500)])).findings == []


def test_line_total_rounds_half_up():
    c = contract(prices=(("Widget A", "33.33"),))
    # 2.5 x 33.33 = 83.325 -> 83.33
    assert audit(c, inv([line(1, "Widget A", "2.5", "33.33", total="83.33")])).findings == []


def test_subtotal_inflated():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500)], subtotal=5300))
    f = one(res, T.ARITHMETIC_ERROR)
    assert f.line_id is None and f.overcharge == D("300.00")


def test_grand_total_inflated():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], subtotal=5000, tax_amount=900, grand_total=6000))
    f = one(res, T.ARITHMETIC_ERROR)
    assert (f.expected, f.billed, f.overcharge) == (D("5900.00"), D("6000.00"), D("100.00"))


# ---------------------------------------------------------------- GST

def test_correct_gst_is_clean():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], tax_percent=18, tax_amount=900))
    assert res.findings == []


def test_wrong_gst_rate():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], tax_percent=28, tax_amount=1400))
    f = one(res, T.TAX_ERROR)
    assert f.overcharge == D("500.00") and "28%" in f.explanation and "18%" in f.explanation


def test_gst_miscalculated_at_right_rate():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], tax_percent=18, tax_amount=950))
    assert one(res, T.TAX_ERROR).overcharge == D("50.00")


def test_without_contract_gst_invoice_rate_is_checked_for_arithmetic():
    res = audit(contract(), inv([line(1, "Widget A", 10, 500)], tax_percent=18, tax_amount=1000))
    assert one(res, T.TAX_ERROR).overcharge == D("100.00")


def test_tax_undercharged_is_a_note():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], tax_percent=18, tax_amount=800))
    assert res.findings == [] and any("In your favour" in n for n in res.notes)


def test_gst_rounding_to_paise():
    c = contract(prices=(("Widget A", "1234.56"),), gst=18)  # 18% of 1234.56 = 222.2208
    base = [line(1, "Widget A", 1, "1234.56")]
    assert audit(c, inv(base, tax_amount="222.22")).findings == []
    assert audit(c, inv(base, tax_amount="222.23")).findings == []  # within a paisa
    assert one(audit(c, inv(base, tax_amount="222.24")), T.TAX_ERROR).overcharge == D("0.02")


# ---------------------------------------------------------------- SLA

SLA_LINE = [line(1, "Widget A", 100, 500)]  # 50,000 of charges -> 5% credit = 2,500


def test_sla_credit_missing():
    res = audit(contract(sla=sla()), inv(SLA_LINE, reported_uptime_percent="99.1"))
    f = one(res, T.SLA_CREDIT_MISSING)
    assert (f.expected, f.billed, f.overcharge, f.line_id) == (D("2500.00"), D("0.00"), D("2500.00"), None)


def test_uptime_exactly_at_threshold_owes_no_credit():
    assert audit(contract(sla=sla()), inv(SLA_LINE, reported_uptime_percent="99.5")).findings == []


def test_uptime_above_threshold_owes_no_credit():
    assert audit(contract(sla=sla()), inv(SLA_LINE, reported_uptime_percent="99.9")).findings == []


def test_sla_credit_applied_correctly():
    lines = SLA_LINE + [line(2, "SLA Credit", 1, -2500, total=-2500)]
    assert audit(contract(sla=sla()), inv(lines, reported_uptime_percent="99.1")).findings == []


def test_sla_partial_credit_flags_the_shortfall():
    lines = SLA_LINE + [line(2, "SLA Credit", 1, -1000, total=-1000)]
    f = one(audit(contract(sla=sla()), inv(lines, reported_uptime_percent="99.1")), T.SLA_CREDIT_MISSING)
    assert (f.expected, f.billed, f.overcharge) == (D("2500.00"), D("1000.00"), D("1500.00"))


def test_sla_without_uptime_data_is_a_note():
    res = audit(contract(sla=sla()), inv(SLA_LINE))
    assert res.findings == [] and any("no uptime figure" in n for n in res.notes)


def test_sla_credit_base_excludes_unlisted_fee_lines():
    c = contract(sla=sla(), fees=[fee("handling charge")])
    lines = SLA_LINE + [line(2, "Handling Charge", 1, 1000, fee=True)]
    f = one(audit(c, inv(lines, reported_uptime_percent="99.1")), T.SLA_CREDIT_MISSING)
    assert f.expected == D("2500.00")


def test_sla_applies_to_a_specific_item_only():
    c = contract(prices=(("Widget A", 500), ("Hosting", 1000)), sla=sla(applies_to="Hosting"))
    lines = [line(1, "Widget A", 100, 500), line(2, "Hosting", 10, 1000)]
    f = one(audit(c, inv(lines, reported_uptime_percent="98")), T.SLA_CREDIT_MISSING)
    assert f.expected == D("500.00")  # 5% of 10,000, not of 60,000


# ---------------------------------------------------------------- totals, severity, plumbing

def test_gst_is_added_on_overbilled_amounts():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 550)], tax_percent=18, tax_amount=990))
    assert (res.findings_total, res.gst_on_overcharges, res.total_overcharge) == (D("500.00"), D("90.00"), D("590.00"))


def test_no_gst_on_overcharges_when_invoice_has_no_tax():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 550)]))
    assert res.gst_on_overcharges == D("0.00") and res.total_overcharge == D("500.00")


def test_tax_errors_are_not_taxed_again():
    res = audit(contract(gst=18), inv([line(1, "Widget A", 10, 500)], tax_percent=28, tax_amount=1400))
    assert res.gst_on_overcharges == D("0.00") and res.total_overcharge == D("500.00")


def test_findings_sorted_biggest_first():
    res = audit(contract(), inv([line(1, "Widget A", 10, 510), line(2, "Widget A", 10, 600)]))
    assert [f.line_id for f in res.findings] == [2, 1]


@pytest.mark.parametrize("amount,expected", [
    ("1000", Severity.HIGH), ("999.99", Severity.MEDIUM), ("200", Severity.MEDIUM),
    ("199.99", Severity.LOW), ("0.01", Severity.LOW),
])
def test_severity_is_share_of_invoice(amount, expected):
    ctx = Ctx(contract(), inv([line(1, "Widget A", 20, 500)]))  # invoice base = 10,000
    assert ctx.severity(D(amount)) == expected


def test_sources_are_passed_through_for_highlighting():
    c = contract()
    c.prices[0] = PriceTerm(item="Widget A", unit_price=D(500), source=SourceRef(text="Widget A: ₹500 per unit.", start=0, end=24))
    ln = line(1, "Widget A", 10, 550)
    ln.source = SourceRef(text="1 Widget A 10 550.00 5,500.00", start=10, end=40)
    f = one(audit(c, inv([ln])), T.PRICE_MISMATCH)
    assert f.contract_source.text == "Widget A: ₹500 per unit." and f.invoice_source.text.startswith("1 Widget A")


def test_result_serialises_money_as_strings():
    res = audit(contract(), inv([line(1, "Widget A", 10, 550)]), backend="rules")
    assert '"overcharge":"500.00"' in res.model_dump_json()
    assert res.extraction_backend == "rules" and res.fell_back is False
