from decimal import Decimal as D

import pytest

from app.audit.money import close, format_inr, parse_amount, pct_str, q, unit_close


def test_q_rounds_half_up_not_bankers_or_float():
    assert q(D("2.675")) == D("2.68")
    assert q(D("2.665")) == D("2.67")
    assert q(D("0.005")) == D("0.01")
    assert q(1) == D("1.00")


@pytest.mark.parametrize("value,expected", [
    (0, "₹0.00"),
    (999, "₹999.00"),
    (1000, "₹1,000.00"),
    (12450, "₹12,450.00"),
    (124500, "₹1,24,500.00"),
    (12450000, "₹1,24,50,000.00"),
    (D("1234567.5"), "₹12,34,567.50"),
    (-2000, "-₹2,000.00"),
])
def test_format_inr_indian_grouping(value, expected):
    assert format_inr(value) == expected


def test_format_inr_no_paise():
    assert format_inr(D("124500.60"), decimals=0) == "₹1,24,501"


@pytest.mark.parametrize("text,expected", [
    ("₹1,24,500.50", D("124500.50")),
    ("Rs. 500/-", D("500")),
    ("INR 2,000", D("2000")),
    ("(2,000.00)", D("-2000.00")),
    ("-₹300", D("-300")),
    ("1,10,035.00", D("110035.00")),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


def test_parse_amount_rejects_garbage():
    with pytest.raises(ValueError):
        parse_amount("abc")


def test_tolerances():
    assert close(D("10.00"), D("10.01"))
    assert not close(D("10.00"), D("10.02"))
    assert unit_close(D("87.49"), D("87.49125"))
    assert not unit_close(D("87.49"), D("87.50"))


def test_pct_str():
    assert pct_str(D("18.00")) == "18"
    assert pct_str(D("99.5")) == "99.5"
    assert pct_str(D("100")) == "100"
