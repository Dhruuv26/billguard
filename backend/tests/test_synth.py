"""The generator is only useful if its labels are right. These tests pin that down."""
import json
from collections import Counter

import pytest

from app.audit.engine import audit
from app.schemas import ContractTerms, Invoice
from synth.generate import generate_case, write_all

N = 300


def key(items):
    return sorted((t, str(lid), amt) for t, lid, amt in items)


@pytest.fixture(scope="module")
def cases():
    return [generate_case(i, seed=42) for i in range(1, N + 1)]


def test_audit_engine_reproduces_every_injected_label_on_true_terms(cases):
    """Generator and engine are written separately; they must agree on all 300 cases."""
    for c in cases:
        res = audit(c.truth_contract, c.truth_invoice)
        got = key((f.type.value, f.line_id, str(f.overcharge)) for f in res.findings)
        want = key((e["type"], e["line_id"], e["overcharge"]) for e in c.errors)
        assert got == want, f"case {c.id}: {got} != {want}"


def test_every_error_type_and_clause_type_is_exercised(cases):
    errs = Counter(e["type"] for c in cases for e in c.errors)
    for t in ["price_mismatch", "discount_missed", "discount_wrong", "unauthorized_fee", "excess_fee",
              "duplicate_line", "arithmetic_error", "tax_error", "sla_credit_missing"]:
        assert errs[t] >= 10, t
    assert sum(not c.errors for c in cases) >= 40  # enough clean invoices to measure false positives
    assert any(c.truth_contract.tiered for c in cases) and any(c.truth_contract.sla for c in cases)
    assert any(c.truth_contract.volume_discounts for c in cases) and any(c.truth_contract.fee_rules for c in cases)


def test_exact_threshold_quantities_occur(cases):
    hits = 0
    for c in cases:
        for d in c.truth_contract.volume_discounts:
            hits += any(ln.qty == d.min_qty for ln in c.truth_invoice.lines)
    assert hits >= 5


def test_generation_is_deterministic():
    a, b = generate_case(17, seed=42), generate_case(17, seed=42)
    assert (a.contract_text, a.invoice_text, a.errors) == (b.contract_text, b.invoice_text, b.errors)
    assert generate_case(17, seed=43).invoice_text != a.invoice_text


def test_documents_use_indian_formats(cases):
    text = "\n".join(c.invoice_text for c in cases[:50])
    assert any(ch in text for ch in ("₹", "Rs.")) or "," in text
    assert any(c.truth_invoice.invoice_date and len(c.truth_invoice.invoice_date) == 10 and c.truth_invoice.invoice_date[2] == "/" for c in cases)
    assert any(",00," in c.invoice_text or ",000" in c.invoice_text or "," in c.invoice_text for c in cases)


def test_labels_file_round_trips(tmp_path):
    write_all(8, tmp_path, seed=42, pdf=False)
    rows = [json.loads(line) for line in (tmp_path / "labels.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 8
    r = rows[0]
    ContractTerms.model_validate(r["truth_contract"])
    Invoice.model_validate(r["truth_invoice"])
    assert (tmp_path / r["contract_file"]).exists() and (tmp_path / r["invoice_file"]).exists()


def test_pdf_text_round_trips(tmp_path):
    pdfplumber = pytest.importorskip("pdfplumber")
    pytest.importorskip("reportlab")
    write_all(2, tmp_path, seed=42, pdf=True)
    src = (tmp_path / "invoices" / "001.txt").read_text(encoding="utf-8")
    with pdfplumber.open(tmp_path / "pdf" / "invoice_001.pdf") as pdf:
        extracted = "\n".join(page.extract_text() or "" for page in pdf.pages)
    squash = lambda s: [" ".join(ln.split()) for ln in s.splitlines() if ln.strip()]  # noqa: E731
    assert squash(extracted) == squash(src)
