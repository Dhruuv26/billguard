from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from ..audit.engine import audit
from ..disputes import polish
from ..disputes.email import draft
from ..exports.csv import findings_csv
from ..exports.pdf import report_pdf
from ..extraction import router as extraction
from ..parsing.loader import ParsedDoc, ParseError, load_document
from ..parsing.ocr import ocr_available
from ..schemas import AuditRequest, AuditResult
from .errors import ApiError
from .models import DisputeRequest, DisputeResponse, ExtractResponse, SampleInfo, SampleResponse

api = APIRouter(prefix="/api")
MAX_LINES = 500


def _settings(request: Request):
    return request.app.state.settings


def _read_doc(request: Request, role: str, upload: UploadFile | None, text: str | None) -> ParsedDoc:
    s = _settings(request)
    if upload is not None and upload.filename:
        data = upload.file.read(s.max_upload_bytes + 1)
        if len(data) > s.max_upload_bytes:
            raise ApiError("too_large", f"The {role} file is over {s.max_upload_mb} MB.", 413)
        try:
            return load_document(data, role, max_pdf_pages=s.max_pdf_pages, max_ocr_pages=s.max_ocr_pages)
        except ParseError as e:  # say which file it was
            raise ParseError(e.code, f"{role.capitalize()}: {e.message}", e.status) from e
    if text and text.strip():
        if len(text.encode("utf-8")) > s.max_upload_bytes:
            raise ApiError("too_large", f"The pasted {role} text is over {s.max_upload_mb} MB.", 413)
        return ParsedDoc(text, "text")
    raise ApiError("missing_document", f"Add the {role}: upload a file or paste its text.", 422)


@api.get("/health")
def health(request: Request):
    s = _settings(request)
    return {"status": "ok", "version": "0.5.0", "ocr": ocr_available(),
            "backends": {"rules": True, "ai": any(n in extraction.FACTORIES for n in extraction.AI_ORDER)},
            "ai_backends": extraction.ai_backends(),  # [{name, label, external}]: external means the text is sent to a third party
            "limits": {"max_upload_mb": s.max_upload_mb, "max_pdf_pages": s.max_pdf_pages}}


@api.post("/extract", response_model=ExtractResponse)
def extract_route(
    request: Request,
    mode: Annotated[str, Form()] = "rules",
    contract: Annotated[UploadFile | None, File()] = None,
    invoice: Annotated[UploadFile | None, File()] = None,
    contract_text: Annotated[str | None, Form()] = None,
    invoice_text: Annotated[str | None, Form()] = None,
):
    if mode not in ("rules", "ai"):
        raise ApiError("invalid_mode", "mode must be 'rules' or 'ai'.", 422)
    c = _read_doc(request, "contract", contract, contract_text)
    i = _read_doc(request, "invoice", invoice, invoice_text)
    out = extraction.extract(mode, c.text, i.text)
    return ExtractResponse(
        contract=out.contract, invoice=out.invoice, contract_text=c.text, invoice_text=i.text,
        extraction_backend=out.backend, extraction_label=out.label, fell_back=out.fell_back,
        warnings=[*c.warnings, *i.warnings, *out.warnings], parse={"contract": c.method, "invoice": i.method})


def _manifest(request: Request) -> list[dict]:
    return json.loads((_settings(request).samples_dir / "manifest.json").read_text(encoding="utf-8"))


@api.get("/samples", response_model=list[SampleInfo])
def samples(request: Request):
    return [{k: m[k] for k in ("id", "title", "blurb")} for m in _manifest(request)]


@api.get("/samples/{sample_id}", response_model=SampleResponse)
def sample(sample_id: str, request: Request):
    meta = next((m for m in _manifest(request) if m["id"] == sample_id), None)
    if meta is None:
        raise ApiError("not_found", "No such sample.", 404)
    d = _settings(request).samples_dir
    ctext = (d / meta["contract"]).read_text(encoding="utf-8")
    itext = (d / meta["invoice"]).read_text(encoding="utf-8")
    out = extraction.extract("rules", ctext, itext)
    return SampleResponse(
        id=meta["id"], title=meta["title"], blurb=meta["blurb"], contract=out.contract, invoice=out.invoice,
        contract_text=ctext, invoice_text=itext, extraction_backend=out.backend, extraction_label=out.label, parse={"contract": "text", "invoice": "text"})


def _checked(req: AuditRequest) -> AuditRequest:
    if len(req.invoice.lines) > MAX_LINES:
        raise ApiError("too_many_lines", f"An invoice can have at most {MAX_LINES} lines.", 422)
    return req


@api.post("/audit", response_model=AuditResult)
def audit_route(req: AuditRequest, backend: str = "", fell_back: bool = False):
    # extraction_backend / fell_back are echoed so the UI can show how the terms were read
    return audit(_checked(req).contract, req.invoice, backend=backend, fell_back=fell_back)


@api.post("/dispute-email", response_model=DisputeResponse)
def dispute(req: DisputeRequest):
    result = audit(_checked(req).contract, req.invoice)
    if not result.findings:
        raise ApiError("nothing_to_dispute", "No discrepancies were found, so there is nothing to dispute.", 422)
    subject, text = draft(result, vendor=req.invoice.vendor or req.contract.vendor, invoice_no=req.invoice.invoice_no,
                          invoice_date=req.invoice.invoice_date, contract_date=req.contract.contract_date,
                          buyer=req.buyer, sender=req.sender)
    warnings: list[str] = []
    polished = False
    if req.polish:
        reply, backend = extraction.complete_text(polish.SYSTEM, polish.build_prompt(text))
        if reply is None:
            warnings.append("AI polishing isn't available right now, so this is the standard wording.")
        elif polish.faithful(text, reply.strip()):
            text, polished = reply.strip(), True
        else:
            warnings.append("The AI rewrite changed numbers or added details, so it was discarded. This is the standard wording.")
    return DisputeResponse(subject=subject, body=text, total_overcharge=str(result.total_overcharge), polished=polished, warnings=warnings)


@api.post("/export/csv")
def export_csv(req: AuditRequest):
    result = audit(_checked(req).contract, req.invoice)
    return Response(findings_csv(result), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="billguard-findings.csv"'})


@api.post("/export/pdf")
def export_pdf(req: AuditRequest):
    result = audit(_checked(req).contract, req.invoice)
    data = report_pdf(result, vendor=req.invoice.vendor or req.contract.vendor, invoice_no=req.invoice.invoice_no,
                      invoice_date=req.invoice.invoice_date)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="billguard-report.pdf"'})
