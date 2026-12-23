import io
import json
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartParser

from app.config import Settings
from app.exports.csv import safe
from app.extraction import router
from app.extraction.base import Extractor
from app.main import create_app
from app.schemas import ContractTerms, Invoice
from synth.generate import _pdf, generate_case

from .test_parsing import SAMPLES


@pytest.fixture()
def client():
    return TestClient(create_app(Settings(rate_limit_per_min=0)))


def sample(client, sid="overbilled-supplier"):
    return client.get(f"/api/samples/{sid}").json()


def audit_body(s):
    return {"contract": s["contract"], "invoice": s["invoice"]}


# ---------------------------------------------------------------- basics

def test_health(client):
    j = client.get("/api/health").json()
    assert j["status"] == "ok" and j["backends"]["rules"] is True and "ocr" in j


def test_api_responses_are_not_cacheable_and_errors_have_one_shape(client):
    r = client.get("/api/samples/nope")
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"
    assert r.json() == {"error": {"code": "not_found", "message": "No such sample."}}


def test_samples_list_and_each_sample_audits_as_designed(client):
    ids = [s["id"] for s in client.get("/api/samples").json()]
    assert ids == ["overbilled-supplier", "tiers-fees-gst", "clean-invoice"]
    expected = {"overbilled-supplier": ("33128.50", 5), "tiers-fees-gst": ("9700.80", 3), "clean-invoice": ("0.00", 0)}
    for sid, (total, n) in expected.items():
        s = sample(client, sid)
        assert s["contract"]["unparsed"] == [] and s["extraction_backend"] == "rules"
        res = client.post("/api/audit", json=audit_body(s)).json()
        assert (res["total_overcharge"], len(res["findings"])) == (total, n), sid


# ---------------------------------------------------------------- extract

def files_of(sid="overbilled-supplier"):
    m = {"overbilled-supplier": ("sample_contract.txt", "sample_invoice.txt")}[sid]
    return {"contract": ("c.txt", (SAMPLES / m[0]).read_bytes(), "text/plain"),
            "invoice": ("i.txt", (SAMPLES / m[1]).read_bytes(), "text/plain")}


def test_extract_from_uploaded_files_equals_the_sample(client):
    r = client.post("/api/extract", files=files_of(), data={"mode": "rules"})
    assert r.status_code == 200
    j = r.json()
    assert j["parse"] == {"contract": "text", "invoice": "text"} and j["fell_back"] is False
    assert j["contract"] == sample(client)["contract"] and j["invoice"] == sample(client)["invoice"]


def test_extract_from_pasted_text(client):
    s = sample(client)
    r = client.post("/api/extract", data={"contract_text": s["contract_text"], "invoice_text": s["invoice_text"]})
    assert r.status_code == 200 and r.json()["invoice"] == s["invoice"]


def test_extract_pdf_uploads(client, tmp_path):
    case = generate_case(5)
    out = {}
    for role, text in (("contract", case.contract_text), ("invoice", case.invoice_text)):
        p = tmp_path / f"{role}.pdf"
        _pdf(text, p)
        out[role] = (f"{role}.pdf", p.read_bytes(), "application/pdf")
    r = client.post("/api/extract", files=out)
    assert r.status_code == 200 and r.json()["parse"] == {"contract": "pdf-text", "invoice": "pdf-text"}
    audited = client.post("/api/audit", json={"contract": r.json()["contract"], "invoice": r.json()["invoice"]}).json()
    assert {(f["type"], f["line_id"]) for f in audited["findings"]} == {(e["type"], e["line_id"]) for e in case.errors}


@pytest.mark.parametrize("files,data,status,code", [
    ({}, {}, 422, "missing_document"),
    ({"contract": ("c.txt", b"x", "text/plain")}, {}, 422, "missing_document"),
    ({"contract": ("c.bin", b"\x00\x01\x02\x03", "application/octet-stream"), "invoice": ("i.txt", b"x", "text/plain")}, {}, 415, "unsupported_type"),
    ({"contract": ("c.txt", b"", "text/plain"), "invoice": ("i.txt", b"x", "text/plain")}, {}, 422, "empty_document"),
])
def test_extract_rejects_bad_input_with_clear_errors(client, files, data, status, code):
    r = client.post("/api/extract", files=files or None, data=data or None)
    assert r.status_code == status and r.json()["error"]["code"] == code


def test_parse_errors_name_the_file_that_failed(client):
    r = client.post("/api/extract", files={"contract": ("c.txt", b"ok text", "text/plain"), "invoice": ("i.bin", b"\x00\x01\x02", "x/y")})
    assert r.status_code == 415 and r.json()["error"]["message"].startswith("Invoice: Unsupported file type")


def test_extract_rejects_unknown_mode(client):
    r = client.post("/api/extract", data={"mode": "magic", "contract_text": "a", "invoice_text": "b"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_mode"


def test_oversize_file_is_refused():
    c = TestClient(create_app(Settings(max_upload_mb=1, rate_limit_per_min=0)))
    r = c.post("/api/extract", files={"contract": ("c.txt", b"a" * (1024 * 1024 + 1), "text/plain"), "invoice": ("i.txt", b"x", "text/plain")})
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_large"


def test_huge_request_is_refused_before_parsing():
    c = TestClient(create_app(Settings(max_upload_mb=1, rate_limit_per_min=0)))
    r = c.post("/api/extract", files={"contract": ("c.txt", b"a" * 3_000_000, "text/plain"), "invoice": ("i.txt", b"x", "text/plain")})
    assert r.status_code == 413


def test_uploads_are_kept_in_memory_not_spooled_to_disk():
    create_app(Settings(max_upload_mb=5))
    assert MultiPartParser.spool_max_size > 5 * 1024 * 1024


# ---------------------------------------------------------------- AI mode and fallback

def test_ai_mode_without_a_backend_falls_back_to_rules(client):
    s = sample(client)
    r = client.post("/api/extract", data={"mode": "ai", "contract_text": s["contract_text"], "invoice_text": s["invoice_text"]}).json()
    assert r["extraction_backend"] == "rules" and r["fell_back"] is True
    assert any("rule-based" in w for w in r["warnings"])
    assert r["contract"] == s["contract"]


class _Boom(Extractor):
    name = "boom"

    def extract_contract(self, text):
        raise TimeoutError("rate limited")

    def extract_invoice(self, text):
        raise TimeoutError


class _Fake(Extractor):
    name = "fake"

    def extract_contract(self, text):
        return ContractTerms(vendor="Fake Vendor")

    def extract_invoice(self, text):
        return Invoice(lines=[])


def test_failing_ai_backend_never_breaks_the_request(client, monkeypatch):
    monkeypatch.setitem(router.FACTORIES, "hosted", _Boom)
    s = sample(client)
    r = client.post("/api/extract", data={"mode": "ai", "contract_text": s["contract_text"], "invoice_text": s["invoice_text"]})
    j = r.json()
    assert r.status_code == 200 and j["fell_back"] is True and j["extraction_backend"] == "rules"
    assert any("hosted" in w and "TimeoutError" in w for w in j["warnings"])
    assert j["invoice"] == s["invoice"]


def test_working_ai_backend_is_used(client, monkeypatch):
    monkeypatch.setitem(router.FACTORIES, "hosted", _Fake)
    j = client.post("/api/extract", data={"mode": "ai", "contract_text": "a", "invoice_text": "b"}).json()
    assert j["extraction_backend"] == "hosted" and j["fell_back"] is False and j["contract"]["vendor"] == "Fake Vendor"


# ---------------------------------------------------------------- audit, dispute, export

def test_audit_endpoint_is_deterministic_and_echoes_backend(client):
    s = sample(client)
    a = client.post("/api/audit?backend=rules", json=audit_body(s)).json()
    b = client.post("/api/audit?backend=rules", json=audit_body(s)).json()
    assert a == b and a["extraction_backend"] == "rules" and a["findings_total"] == "28075.00"


def test_user_edits_on_the_review_screen_change_the_result(client):
    s = sample(client)
    s["contract"]["prices"][1]["unit_price"] = "330"  # fixed the extracted contract price for Widget B
    res = client.post("/api/audit", json=audit_body(s)).json()
    assert "price_mismatch" not in {f["type"] for f in res["findings"]}


def test_audit_rejects_unreasonably_long_invoices(client):
    s = sample(client)
    s["invoice"]["lines"] = [s["invoice"]["lines"][0] | {"id": i} for i in range(1, 502)]
    r = client.post("/api/audit", json=audit_body(s))
    assert r.status_code == 422 and r.json()["error"]["code"] == "too_many_lines"


def test_audit_validation_error_shape(client):
    r = client.post("/api/audit", json={"contract": {}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"


def test_dispute_email(client):
    s = sample(client)
    j = client.post("/api/dispute-email", json={**audit_body(s), "buyer": "Horizon Healthcare LLP", "sender": "Priya"}).json()
    assert "₹33,128.50" in j["subject"] and "INV-2026-0412" in j["subject"]
    for needle in ("Sharma Industrial Supplies Pvt Ltd", "1. Line 3", "₹16,500.00", "within 7 days", "Priya", "Horizon Healthcare LLP",
                   "₹5,053.50 of GST", "agreement dated 01/04/2026"):
        assert needle in j["body"], needle
    assert j["total_overcharge"] == "33128.50" and j["polished"] is False and j["warnings"] == []


def test_dispute_polish_request_is_honest_about_missing_backend(client):
    j = client.post("/api/dispute-email", json={**audit_body(sample(client)), "polish": True}).json()
    assert j["polished"] is False and j["warnings"]


def test_nothing_to_dispute_on_a_clean_invoice(client):
    r = client.post("/api/dispute-email", json=audit_body(sample(client, "clean-invoice")))
    assert r.status_code == 422 and r.json()["error"]["code"] == "nothing_to_dispute"


def test_csv_export(client):
    r = client.post("/api/export/csv", json=audit_body(sample(client)))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = r.text.splitlines()
    assert rows[0].startswith("line,type,severity,expected_inr,billed_inr,overcharge_inr")
    assert any("discount_missed" in x and "6000.00" in x for x in rows)
    assert rows[-1].endswith("33128.50")


@pytest.mark.parametrize("text", ["=HYPERLINK(\"http://x\")", "+1+1", "-2+3", "@SUM(A1)"])
def test_csv_cells_cannot_inject_formulas(text):
    assert safe(text).startswith("'") and safe("Line 1: fine") == "Line 1: fine"


def test_pdf_export(client):
    import pdfplumber
    r = client.post("/api/export/pdf", json=audit_body(sample(client)))
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "Found 5 problems" in text and "33,128.50" in text and "₹" in text


def test_pdf_export_for_a_clean_invoice(client):
    r = client.post("/api/export/pdf", json=audit_body(sample(client, "clean-invoice")))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


# ---------------------------------------------------------------- limits

def test_rate_limit_returns_429_with_retry_after():
    c = TestClient(create_app(Settings(rate_limit_per_min=3)))
    body = {"contract_text": "a", "invoice_text": "b"}
    codes = [c.post("/api/extract", data=body).status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    r = c.post("/api/extract", data=body)
    assert r.headers["retry-after"] == "60" and r.json()["error"]["code"] == "rate_limited"
    assert c.get("/api/health").status_code == 200  # GETs are not limited


def test_static_frontend_is_served_when_configured(tmp_path):
    (tmp_path / "index.html").write_text("<h1>BillGuard</h1>", encoding="utf-8")
    c = TestClient(create_app(Settings(static_dir=str(tmp_path), rate_limit_per_min=0)))
    assert "BillGuard" in c.get("/").text and c.get("/api/health").status_code == 200


def test_contract_terms_json_round_trip_keeps_money_exact(client):
    s = sample(client)
    assert D(s["invoice"]["subtotal"]) == D("93250.00")
    assert json.loads(json.dumps(s))["invoice"]["lines"][0]["line_total"] == "60000.00"
