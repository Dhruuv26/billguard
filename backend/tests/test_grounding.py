from decimal import Decimal as D

import pytest

from app.extraction.grounding import locate, number_tokens, present, word_numbers


def test_numbers_in_indian_formats_are_found():
    t = number_tokens("Rs. 1,24,500.50 per unit, 18% GST, qty 2,400")
    assert {D("124500.50"), D("18"), D("2400")} <= t
    assert present(D("124500.5"), t) and present(D("-2400"), t)  # negatives match their printed magnitude (credits)


def test_derived_bounds_need_slack():
    t = number_tokens("above 500 units")
    assert not present(D("501"), t) and present(D("501"), t, slack=1)


@pytest.mark.parametrize("text,expected", [
    ("ten percent", {10}), ("twenty five", {25}), ("twenty-five", {25}), ("one hundred and five", {105}),
    ("two thousand", {2000}), ("five lakh fifty thousand", {550000}), ("two crore", {20_000_000}),
    ("five lakh; ten per cent", {500000, 10}),  # punctuation ends a number phrase
    ("hello world", set()),
])
def test_number_words(text, expected):
    assert word_numbers(text) == {D(x) for x in expected}


def test_a_made_up_number_is_not_present():
    assert not present(D("350"), number_tokens("Widget B: Rs. 300 per unit."))


def test_locate_exact_and_whitespace_insensitive_and_missing():
    text = "1. Pricing\n1.1 Widget A: ₹500\n    per unit.\n"
    exact = locate("Widget A: ₹500", text)
    assert text[exact.start:exact.end] == "Widget A: ₹500"
    loose = locate("widget a: ₹500 per unit.", text)  # different case, wrapped across a line
    assert loose and "per unit." in text[loose.start:loose.end]
    assert locate("Widget Z: ₹9", text) is None and locate("", text) is None and locate("ab", text) is None
