from __future__ import annotations

from pydantic import BaseModel, Field

from ..schemas import AuditRequest, ContractTerms, Invoice


class ExtractResponse(BaseModel):
    contract: ContractTerms
    invoice: Invoice
    contract_text: str  # the exact text extraction ran on; source offsets index into it
    invoice_text: str
    extraction_backend: str
    extraction_label: str = "Rules"
    fell_back: bool = False
    warnings: list[str] = Field(default_factory=list)
    parse: dict[str, str] = Field(default_factory=dict)  # how each file was read: text | pdf-text | pdf-ocr | image-ocr


class SampleInfo(BaseModel):
    id: str
    title: str
    blurb: str


class SampleResponse(ExtractResponse):
    id: str
    title: str
    blurb: str


class DisputeRequest(AuditRequest):
    buyer: str | None = None
    sender: str | None = None
    polish: bool = False


class DisputeResponse(BaseModel):
    subject: str
    body: str
    total_overcharge: str
    polished: bool = False
    warnings: list[str] = Field(default_factory=list)
