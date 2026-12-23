"""Turn an uploaded file (bytes, never written to disk) into plain text.

Detection is by content, not by file extension: PDF, PNG/JPEG, or text.
A PDF with almost no text layer is treated as a scan and OCRed.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from .ocr import ocr_available, ocr_image


class ParseError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class ParsedDoc:
    text: str
    method: str  # text | pdf-text | pdf-ocr | image-ocr
    warnings: list[str] = field(default_factory=list)


def sniff(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff"):
        return "image"
    if b"\x00" in data[:4096]:
        return "binary"
    return "text"


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


_BLOCK_START = re.compile(r"^\s*(?:[-•*|]|\d{1,2}(?:\.\d{1,2})*[.)]?\s)")


def unwrap(text: str) -> str:
    """Re-join sentences that a PDF wrapped across lines (contracts only; invoices are tabular).

    A line continues the previous one if it is indented and not a bullet/table row, or if the previous
    line is long (looks wrapped) and does not end a sentence.
    """
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if out and line.strip() and not _BLOCK_START.match(line):
            prev = out[-1]
            indented = len(line) - len(line.lstrip()) >= 3
            long_open = len(prev) >= 85 and (not prev.endswith((".", ";", ":")) or prev.endswith("Rs."))
            if prev.strip() and not prev.lstrip().startswith("|") and (indented or long_open):
                out[-1] = prev + " " + line.strip()
                continue
        out.append(line)
    return "\n".join(out)


def _pdf(data: bytes, role: str, max_pages: int, max_ocr_pages: int) -> ParsedDoc:
    import pdfplumber

    warnings: list[str] = []
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise ParseError("corrupt_pdf", "That PDF could not be opened. Is it damaged or password protected?") from exc
    with pdf:
        if len(pdf.pages) > max_pages:
            raise ParseError("too_many_pages", f"The PDF has {len(pdf.pages)} pages; the limit is {max_pages}.", 413)
        pages = pdf.pages
        texts = [(p.extract_text(layout=False) or "") for p in pages]
        total = sum(len(t.strip()) for t in texts)
        if total >= 40 * len(pages):
            text, method = "\n".join(texts), "pdf-text"
        else:
            if not ocr_available():
                raise ParseError("ocr_unavailable", "This PDF looks like a scan, and OCR is not available on this server. "
                                 "Upload a text PDF or a .txt file, or paste the text.")
            if len(pages) > max_ocr_pages:
                warnings.append(f"Only the first {max_ocr_pages} pages were read (OCR limit).")
            text = "\n".join(ocr_image(p.to_image(resolution=200).original) for p in pages[:max_ocr_pages])
            method = "pdf-ocr"
            warnings.append("Scanned document read with OCR: check the numbers on the review screen.")
    return ParsedDoc(unwrap(text) if role == "contract" else text, method, warnings)


def load_document(data: bytes, role: str, *, max_pdf_pages: int = 20, max_ocr_pages: int = 5) -> ParsedDoc:
    """role: 'contract' or 'invoice'."""
    if not data:
        raise ParseError("empty_document", "That file is empty.")
    kind = sniff(data)
    if kind == "binary":
        raise ParseError("unsupported_type", "Unsupported file type. Use a PDF, a PNG/JPEG image, or a text file.", 415)
    if kind == "pdf":
        doc = _pdf(data, role, max_pdf_pages, max_ocr_pages)
    elif kind == "image":
        if not ocr_available():
            raise ParseError("ocr_unavailable", "OCR is not available on this server, so images cannot be read. "
                             "Upload a text PDF or paste the text.")
        try:
            from PIL import Image

            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as exc:  # noqa: BLE001
            raise ParseError("corrupt_image", "That image could not be opened.") from exc
        text = ocr_image(image)
        doc = ParsedDoc(unwrap(text) if role == "contract" else text, "image-ocr",
                        ["Photo or scan read with OCR: check the numbers on the review screen."])
    else:
        text = decode_text(data)
        doc = ParsedDoc(text, "text")
    if not doc.text.strip():
        raise ParseError("empty_document", "No text could be read from that file.")
    return doc
