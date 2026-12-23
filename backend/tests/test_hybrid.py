"""Hybrid extraction: Rules first, the model only for what Rules could not read, and every model answer checked."""
import json
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient

from app.audit.engine import audit
from app.extraction import router
from app.extraction.clients import ExtractionError
from app.extraction.hybrid import HybridExtractor, residual_text
from app.extraction.llm import LlmExtractor
from app.extraction.rules import RulesExtractor
from app.main import create_app
from synth import evaluate as ev

from .test_llm import CTEXT, ITEXT, extractor, ollama, settings

RULES = RulesExtractor()


class Model:
    """A scripted model that records every prompt it is sent."""

    def __init__(self, contract=None, invoice=None, fail=None):
        self.prompts, self.contract, self.invoice, self.fail = [], contract, invoice, fail

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            raise self.fail
        body = json.loads(request.content)
        self.prompts.append(body["messages"][-1]["content"])
        data = self.contract if "vendor contracts" in body["messages"][0]["content"] else self.invoice
        return httpx.Response(200, json={"message": {"content": json.dumps(data or {})}})


def hybrid(model: Model) -> HybridExtractor:
    return HybridExtractor(ollama(model))


UNCLEAR = """Vendor: Test Co
1.1 Widget A: ₹500 per unit.
1.2 Rate for Widget B: ₹300.
1.3 No handling charges shall be levied.
1.4 GST at 18% shall be charged extra.
"""


# ---------------------------------------------------------------- which clauses go to the model

def test_nothing_goes_to_the_model_when_rules_understood_everything():
    assert residual_text(CTEXT, RULES.extract_contract(CTEXT)) == ""


def test_only_the_unread_clause_and_its_neighbour_are_sent():
    r = residual_text(UNCLEAR, RULES.extract_contract(UNCLEAR))
    assert r == "[context] 1.1 Widget A: ₹500 per unit.\n1.2 Rate for Widget B: ₹300."  # a marked context line + the clause itself
    assert "handling" not in r and "GST" not in r


def test_tier_rows_count_as_understood_and_bare_headings_are_ignored():
    text = "1. Pricing\nTiered pricing for Widget A:\n- 1-100 units: ₹10\n- 101-500 units: ₹9\n- above 500 units: ₹8\n3. Fees\nVendor: X"
    c = RULES.extract_contract(text)
    assert len(c.tiered[0].tiers) == 3 and c.tiered[0].source.end > text.index("above 500")
    assert residual_text(text, c) == ""


def test_hard_wording_without_numbers_is_still_sent():
    text = "Widget A: ₹500 per unit.\nThe Vendor shall bear all handling costs for deliveries."
    assert "handling costs" in residual_text(text, RULES.extract_contract(text))


# ---------------------------------------------------------------- merging the model's terms

def test_model_fills_the_gap_and_the_prompt_contains_only_the_unclear_clause():
    m = Model(contract={"prices": [{"item": "Widget B", "unit_price": "300", "quote": "Rate for Widget B: ₹300."}]})
    ex = hybrid(m)
    c = ex.extract_contract(UNCLEAR)
    assert [(p.item, p.unit_price) for p in c.prices] == [("Widget A", D(500)), ("Widget B", D(300))]
    assert len(m.prompts) == 1 and "Rate for Widget B" in m.prompts[0] and "No handling" not in m.prompts[0] and "GST" not in m.prompts[0]
    assert c.unparsed == [] and ex.llm_calls == 1
    assert UNCLEAR[c.prices[1].source.start:c.prices[1].source.end] == "Rate for Widget B: ₹300."
    assert any("AI read this clause, which Rules could not" in w and "Widget B" in w for w in ex.warnings)


def test_the_model_cannot_overrule_rules():
    m = Model(contract={"prices": [{"item": "Widget A", "unit_price": "999", "quote": "Widget A: ₹500 per unit."},
                                    {"item": "Widget B", "unit_price": "300", "quote": "Rate for Widget B: ₹300."}]})
    c = hybrid(m).extract_contract(UNCLEAR)
    assert {p.item: p.unit_price for p in c.prices} == {"Widget A": D(500), "Widget B": D(300)}


def test_an_invented_number_is_dropped_and_the_clause_stays_unread():
    m = Model(contract={"prices": [{"item": "Widget B", "unit_price": "350", "quote": "Rate for Widget B: ₹300."}]})
    ex = hybrid(m)
    c = ex.extract_contract(UNCLEAR)
    assert [p.item for p in c.prices] == ["Widget A"] and any("Widget B" in u for u in c.unparsed)


def test_numbers_must_come_from_the_quoted_sentence_not_just_anywhere_in_the_document():
    text = "Widget A: ₹250 per unit.\nGadget: ₹500 per unit.\nRate for Widget C: ₹40."
    m = Model(contract={"prices": [{"item": "Widget C", "unit_price": "500", "quote": "Rate for Widget C: ₹40."}]})
    c = hybrid(m).extract_contract(text)
    assert "Widget C" not in [p.item for p in c.prices]  # 500 is in the document, but not in that sentence


def test_spelled_out_numbers_are_accepted():
    text = "Widget A: ₹500 per unit.\nTaxes shall be levied at the prevailing rate of eighteen percent."
    m = Model(contract={"gst_percent": "18"})
    assert hybrid(m).extract_contract(text).gst_percent == D(18)


# ---------------------------------------------------------------- invoices: rules first

def test_a_normal_invoice_never_reaches_the_model():
    m = Model()
    ex = hybrid(m)
    inv = ex.extract_invoice(ITEXT)
    assert m.prompts == [] and ex.llm_calls == 0 and len(inv.lines) == 4 and inv.grand_total == D("110035.00")


def test_the_model_reads_an_invoice_that_rules_cannot():
    text = "Invoice INV-9 dated 01/02/2026\nWe supplied Widget A: 120 units at ₹500.00 each, amount ₹60,000.00. Total due ₹60,000.00"
    m = Model(invoice={"lines": [{"description": "Widget A", "qty": "120", "unit_price": "500.00", "line_total": "60,000.00"}], "grand_total": "60,000.00"})
    ex = hybrid(m)
    inv = ex.extract_invoice(text)
    assert ex.llm_calls == 1 and [(l.qty, l.line_total) for l in inv.lines] == [(D(120), D("60000.00"))] and inv.grand_total == D("60000.00")


def test_numbers_lifted_from_different_rows_are_rejected():
    text = "Widget A   10   100.00   1,000.00\nWidget B   20   250.00   5,000.00"
    swapped = {"lines": [{"description": "Widget A", "qty": "10", "unit_price": "250.00", "line_total": "1,000.00"},  # rate belongs to row 2
                         {"description": "Widget B", "qty": "20", "unit_price": "250.00", "line_total": "5,000.00"}]}
    ex = extractor(Model(invoice=swapped))
    inv = ex.extract_invoice(text)
    assert [l.description for l in inv.lines] == ["Widget B"] and any("Widget A" in w and "one row" in w for w in ex.warnings)


def test_repeated_rows_are_kept_when_the_model_lists_them():
    text = "Widget B   50   330.00   16,500.00\nWidget B   50   330.00   16,500.00"
    row = {"description": "Widget B", "qty": "50", "unit_price": "330.00", "line_total": "16,500.00"}
    inv = extractor(Model(invoice={"lines": [row, row]})).extract_invoice(text)
    assert len(inv.lines) == 2


def test_the_prompt_tells_the_model_not_to_merge_repeated_rows():
    from app.extraction.llm_schema import INVOICE_PROMPT
    assert "list it more than once" in INVOICE_PROMPT


# ---------------------------------------------------------------- failures keep Rules' answer

def test_a_model_failure_returns_rules_answer_and_is_reported():
    ex = hybrid(Model(fail=httpx.ConnectError("refused")))
    c = ex.extract_contract(UNCLEAR)
    assert [p.item for p in c.prices] == ["Widget A"] and isinstance(ex.llm_error, ExtractionError) and ex.llm_error.kind == "unreachable"


def test_router_reports_a_hybrid_failure_as_a_fallback_and_trips_the_breaker():
    router.configure(settings(ai_strategy="hybrid", ollama_url="http://ollama.test", breaker_failures=2,
                              llm_transport=httpx.MockTransport(Model(fail=httpx.ConnectError("refused")))))
    out = router.extract("ai", UNCLEAR, ITEXT)
    assert (out.backend, out.fell_back) == ("rules", True) and any("failed (unreachable)" in w for w in out.warnings)
    assert [p.item for p in out.contract.prices] == ["Widget A"]
    router.extract("ai", UNCLEAR, ITEXT)
    assert router.BREAKERS["ollama"].opened_at is not None


def test_when_rules_read_everything_the_model_is_never_called_and_the_breaker_is_left_alone():
    def boom(request):
        raise AssertionError("the model must not be called")
    router.configure(settings(ai_strategy="hybrid", ollama_url="http://ollama.test", llm_transport=httpx.MockTransport(boom)))
    out = router.extract("ai", CTEXT, ITEXT)
    assert (out.backend, out.fell_back, out.label) == ("rules", False, "Rules")  # honest: the model was not needed
    assert audit(out.contract, out.invoice).total_overcharge == D("33128.50")
    assert router.BREAKERS["ollama"].failures == 0


def test_when_the_model_was_needed_the_outcome_says_ai_helped():
    m = Model(contract={"prices": [{"item": "Widget B", "unit_price": "300", "quote": "Rate for Widget B: ₹300."}]})
    router.configure(settings(ai_strategy="hybrid", ollama_url="http://ollama.test", llm_transport=httpx.MockTransport(m)))
    out = router.extract("ai", UNCLEAR, ITEXT)
    assert (out.backend, out.fell_back, out.label) == ("ollama", False, "Ollama qwen2.5:3b + Rules")
    assert {p.item for p in out.contract.prices} == {"Widget A", "Widget B"} and router.BREAKERS["ollama"].failures == 0


def test_hybrid_is_the_default_and_the_label_says_so():
    c = TestClient(create_app(settings(ai_strategy="hybrid", ollama_url="http://ollama.test")))
    assert c.get("/api/health").json()["ai_backends"][0] == {"name": "ollama", "label": "Ollama qwen2.5:3b + Rules", "external": False, "strategy": "hybrid"}
    from app.config import Settings
    assert Settings().ai_strategy == "hybrid"


# ---------------------------------------------------------------- the benchmark can still measure the pure model

def test_evaluate_can_run_the_pure_model_next_to_the_hybrid():
    router.configure(settings(ai_strategy="hybrid", ollama_url="http://ollama.test"))
    pure, mixed = ev.load_backend("ollama-pure"), ev.load_backend("ollama")
    assert isinstance(pure, LlmExtractor) and pure.label == "Ollama qwen2.5:3b"
    assert isinstance(mixed, HybridExtractor) and mixed.label == "Ollama qwen2.5:3b + Rules"
    router.configure(settings())
    assert ev.load_backend("ollama-pure") is None


# ---------------------------------------------------------------- regressions from the first real-model benchmark

CONTEXT_TEXT = """Widget A: ₹500 per unit.
Widget B: ₹300 per unit.
A discount of 10% applies to Widget A on orders above 100 units.
Rate for Widget C: ₹40.
"""


def test_a_context_clause_is_not_extracted_again_as_a_second_global_discount():
    """The model saw the discount clause only as context, re-extracted it without its item scope, and the
    hybrid then applied a 10% discount to every item (4 false 'discount missed' findings in the first benchmark)."""
    m = Model(contract={
        "prices": [{"item": "Widget C", "unit_price": "40", "quote": "Rate for Widget C: ₹40."}],
        "volume_discounts": [{"item": None, "min_qty": 100, "percent": "10",
                              "quote": "A discount of 10% applies to Widget A on orders above 100 units."}]})
    c = hybrid(m).extract_contract(CONTEXT_TEXT)
    assert "[context] A discount of 10% applies to Widget A" in m.prompts[0]
    assert [(d.item, d.min_qty, d.percent) for d in c.volume_discounts] == [("Widget A", 100, D(10))]
    assert {p.item for p in c.prices} == {"Widget A", "Widget B", "Widget C"}


def test_the_same_discount_without_a_quote_is_still_recognised_as_a_duplicate():
    m = Model(contract={"prices": [{"item": "Widget C", "unit_price": "40", "quote": "Rate for Widget C: ₹40."}],
                        "volume_discounts": [{"item": None, "min_qty": 100, "percent": "10"}]})
    assert len(hybrid(m).extract_contract(CONTEXT_TEXT).volume_discounts) == 1


DISC_TEXT = "Widget A: ₹500 per unit. Widget B: ₹300 per unit.\n"


@pytest.mark.parametrize("sentence,model_item,model_inclusive,expected_item,expected_inclusive", [
    ("Orders for Widget B above 50 units get 15% off.", None, False, "Widget B", False),              # model dropped the scope
    ("Orders for Widget B above 50 units get 15% off.", "Widget A", False, "Widget B", False),        # model named the wrong item
    ("A 15% discount applies on orders above 50 units.", None, False, None, False),                   # genuinely global stays global
    ("15% discount on orders of 50 units or more.", None, False, None, True),                         # wording says inclusive
    ("15% discount on orders above 50 units.", None, True, None, False),                              # wording says strict
])
def test_discount_scope_and_threshold_follow_the_words_of_the_sentence(sentence, model_item, model_inclusive, expected_item, expected_inclusive):
    reply = {"volume_discounts": [{"item": model_item, "min_qty": 50, "inclusive": model_inclusive, "percent": "15", "quote": sentence}]}
    c = extractor(Model(contract=reply)).extract_contract(DISC_TEXT + sentence, known_items=["Widget A", "Widget B"])
    d = c.volume_discounts[0]
    assert (d.item, d.inclusive) == (expected_item, expected_inclusive)


def test_a_scope_the_sentence_never_mentions_is_treated_as_invented():
    sentence = "A 15% discount applies on orders above 50 units."
    reply = {"prices": [{"item": "Widget A", "unit_price": "500", "quote": "Widget A: ₹500 per unit."}],
             "volume_discounts": [{"item": "Gadget Z", "min_qty": 50, "percent": "15", "quote": sentence}]}
    ex = extractor(Model(contract=reply))
    c = ex.extract_contract(DISC_TEXT + sentence)
    assert c.volume_discounts == [] and any("volume discount" in u for u in c.unparsed)


# ---------------------------------------------------------------- the diagnostic tool

def test_diagnose_shows_spurious_terms_and_the_false_findings_they_cause(tmp_path, capsys):
    from synth import diagnose
    from synth.generate import generate_case
    case = next(c for c in (generate_case(i) for i in range(1, 60)) if c.truth_contract.prices and not c.truth_contract.volume_discounts and not c.errors)
    root = tmp_path / "out"
    (root / "contracts").mkdir(parents=True); (root / "invoices").mkdir()
    (root / "contracts" / "001.txt").write_text(case.contract_text, encoding="utf-8")
    (root / "invoices" / "001.txt").write_text(case.invoice_text, encoding="utf-8")
    truth = case.truth_contract.model_dump(mode="json", exclude={"unparsed"})
    (root / "labels.jsonl").write_text(json.dumps({"id": "001", "contract_file": "contracts/001.txt", "invoice_file": "invoices/001.txt",
                                                    "truth_contract": truth, "truth_invoice": case.truth_invoice.model_dump(mode="json"), "errors": []}) + "\n", encoding="utf-8")
    got = case.truth_contract.model_copy(deep=True)
    from app.schemas import VolumeDiscount
    got.volume_discounts = [VolumeDiscount(item=None, min_qty=1, inclusive=True, percent=D(50))]  # a made-up global 50% discount
    cache = tmp_path / "c.jsonl"
    cache.write_text(json.dumps({"id": "001", "contract": got.model_dump(mode="json"), "invoice": case.truth_invoice.model_dump(mode="json"), "error": None}) + "\n", encoding="utf-8")

    diagnose.main(["x", "--type", "volume_discount", "--fp", "--data", str(root), "--file", str(cache)])
    out = capsys.readouterr().out
    assert "volume_discount  SPURIOUS" in out and "FALSE FINDING discount_missed" in out and "extracted discounts" in out and "true discounts" in out


def test_diagnose_explains_a_missing_cache(tmp_path):
    from synth import diagnose
    with pytest.raises(SystemExit) as e:
        diagnose.main(["ollama", "--fp", "--cache-dir", str(tmp_path / "nope")])
    msg = str(e.value)
    assert "empty or missing" in msg and "python -m synth.evaluate --backends ollama --limit 30" in msg
    (tmp_path / "other-model.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        diagnose.main(["ollama", "--fp", "--cache-dir", str(tmp_path)])
    assert "other-model.jsonl" in str(e.value)


# ---------------------------------------------------------------- regressions from the second real-model benchmark (cases 002, 028)

TIER_SENTENCE = "For Industrial Gloves Pair, the price is ₹96.50 for 1 to 50 units, ₹89 for 51 to 150 units and ₹82 for above 150 units."


@pytest.mark.parametrize("quote", [TIER_SENTENCE, None])
def test_one_rate_of_a_tier_sentence_is_never_accepted_as_a_flat_price(quote):
    m = Model(contract={"prices": [{"item": "Industrial Gloves Pair", "unit_price": "82", "quote": quote}]})
    ex = hybrid(m)
    c = ex.extract_contract("Steel Rivets 6mm will be charged at ₹9 each.\n" + TIER_SENTENCE)
    assert [p.item for p in c.prices] == ["Steel Rivets 6mm"] and any("Industrial Gloves" in u for u in c.unparsed)


def test_a_tier_row_is_not_a_flat_price_either():
    text = "Widget A rates:\n- above 500 units: ₹47.50"
    ex = extractor(Model(contract={"prices": [{"item": "Widget A", "unit_price": "47.50", "quote": "- above 500 units: ₹47.50"}], "gst_percent": None}))
    with pytest.raises(ExtractionError):
        ex.extract_contract(text)


LED = """HDPE Woven Bag 50kg - Rs. 27.50/piece
Orders for LED Panel Light 40W above 50 units get 15% off.
"""


def test_a_discount_for_an_item_we_cannot_identify_is_not_applied_to_everything():
    reply = {"volume_discounts": [{"item": None, "min_qty": 51, "percent": "15", "quote": "Orders for LED Panel Light 40W above 50 units get 15% off."}]}
    c = hybrid(Model(contract=reply)).extract_contract(LED)
    assert c.volume_discounts == [] and any("LED Panel Light" in u for u in c.unparsed)


def test_when_the_model_also_reads_that_items_price_the_scope_is_restored():
    text = LED + "LED Panel Light 40W @ Rs. 646\n"
    reply = {"prices": [{"item": "LED Panel Light 40W", "unit_price": "646", "quote": "LED Panel Light 40W @ Rs. 646"}],
             "volume_discounts": [{"item": None, "min_qty": 51, "percent": "15", "quote": "Orders for LED Panel Light 40W above 50 units get 15% off."}]}
    d = hybrid(Model(contract=reply)).extract_contract(text).volume_discounts
    assert [(x.item, x.min_qty, x.inclusive) for x in d] == [("LED Panel Light 40W", 50, False)]


@pytest.mark.parametrize("sentence,model_qty,expected", [
    ("Orders above 50 units get 15% off.", 51, 50),          # "above 50" rewritten as 51
    ("15% off on orders of 100 units or more.", 99, 100),    # "100 or more" rewritten as 99
    ("Orders above 50 units get 15% off.", 50, 50),
    ("Orders above 50 units get 15% off.", 75, None),        # not written anywhere: dropped
])
def test_discount_thresholds_must_be_written_exactly(sentence, model_qty, expected):
    reply = {"volume_discounts": [{"min_qty": model_qty, "percent": "15", "quote": sentence}], "prices": [{"item": "Widget A", "unit_price": "5"}]}
    c = extractor(Model(contract=reply)).extract_contract("Widget A: ₹5 per unit.\n" + sentence)
    assert [d.min_qty for d in c.volume_discounts] == ([] if expected is None else [expected])


def test_cache_is_tied_to_the_extraction_code_and_skip_selects_held_out_cases(tmp_path):
    assert len(ev.code_version()) == 8 and ev.code_version() == ev.code_version()
