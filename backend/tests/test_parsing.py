import io
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extraction.rules import RulesExtractor
from app.parsing.loader import ParseError, load_document, sniff, unwrap
from synth.evaluate import clause_keys, invoice_keys
from synth.generate import _pdf, generate_case

EX = RulesExtractor()
SAMPLES = Path(__file__).resolve().parent.parent / "data" / "samples"
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")


def pdf_bytes(text: str, tmp_path) -> bytes:
    p = tmp_path / "x.pdf"
    _pdf(text, p)
    return p.read_bytes()


def test_sniff_uses_content_not_extension():
    assert sniff(b"%PDF-1.7 ...") == "pdf"
    assert sniff(b"\x89PNG\r\n\x1a\n....") == "image"
    assert sniff(b"\xff\xd8\xff\xe0....") == "image"
    assert sniff("Widget ₹500".encode()) == "text"
    assert sniff(b"MZ\x90\x00\x03\x00\x00\x00") == "binary"


def test_text_files_decode_utf8_and_windows_1252():
    assert "₹500" in load_document("Price ₹500".encode(), "contract").text
    assert load_document(b"Price \x80500", "invoice").text.startswith("Price \u20ac")  # invalid UTF-8 falls back to cp1252


@pytest.mark.parametrize("data,code,status", [
    (b"", "empty_document", 422),
    (b"\x00\x01\x02binary", "unsupported_type", 415),
    (b"   \n  ", "empty_document", 422),
    (b"%PDF-1.4 not really a pdf", "corrupt_pdf", 422),
])
def test_bad_inputs_raise_clear_errors(data, code, status):
    with pytest.raises(ParseError) as e:
        load_document(data, "contract")
    assert (e.value.code, e.value.status) == (code, status)


def test_unwrap_rejoins_wrapped_sentences_but_keeps_list_rows():
    wrapped = ("1.1 Widget A shall be supplied at the rate of Rs. 500 per unit for all orders placed in the first\n"
               "    quarter.\n"
               "1.2 Tiered pricing for Widget B:\n"
               "    - 1-100 units: ₹10\n"
               "    - 101+ units: ₹9\n"
               "| Item | Price |\n"
               "| Widget C | ₹5 |")
    out = unwrap(wrapped).splitlines()
    assert out[0].endswith("first quarter.")
    assert out[1:] == ["1.2 Tiered pricing for Widget B:", "    - 1-100 units: ₹10", "    - 101+ units: ₹9",
                       "| Item | Price |", "| Widget C | ₹5 |"]


def test_text_pdf_matches_text_extraction_on_generated_cases(tmp_path):
    """Contracts wrap in the PDF; after unwrapping, rules must read them the same as from the .txt."""
    checked = 0
    for i in range(1, 31):
        case = generate_case(i)
        c_doc = load_document(pdf_bytes(case.contract_text, tmp_path), "contract")
        i_doc = load_document(pdf_bytes(case.invoice_text, tmp_path), "invoice")
        assert c_doc.method == i_doc.method == "pdf-text"
        want_c, got_c = clause_keys(EX.extract_contract(case.contract_text)), clause_keys(EX.extract_contract(c_doc.text))
        assert want_c == got_c, f"contract {case.id}"
        assert invoice_keys(EX.extract_invoice(case.invoice_text)) == invoice_keys(EX.extract_invoice(i_doc.text)), f"invoice {case.id}"
        checked += 1
    assert checked == 30


def test_pdf_page_limit(tmp_path):
    big = "\n".join(f"line {n}" for n in range(400))
    with pytest.raises(ParseError) as e:
        load_document(pdf_bytes(big, tmp_path), "invoice", max_pdf_pages=2)
    assert e.value.code == "too_many_pages" and e.value.status == 413


def _image_of(text: str) -> Image.Image:
    import matplotlib

    from synth.generate import Path as _P  # noqa: F401
    font = ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSansMono.ttf"), 26)
    lines = text.splitlines()
    img = Image.new("RGB", (1900, 40 * len(lines) + 40), "white")
    d = ImageDraw.Draw(img)
    for n, line in enumerate(lines):
        d.text((20, 20 + 40 * n), line, fill="black", font=font)
    return img


@needs_tesseract
def test_image_invoice_is_read_with_ocr():
    text = (SAMPLES / "clean_invoice.txt").read_text(encoding="utf-8")
    buf = io.BytesIO()
    _image_of(text).save(buf, "PNG")
    doc = load_document(buf.getvalue(), "invoice")
    assert doc.method == "image-ocr" and doc.warnings
    inv = EX.extract_invoice(doc.text)
    assert [(l.description, str(l.line_total)) for l in inv.lines] == [("A4 Copier Paper Ream", "38475.00"), ("Safety Helmet Yellow", "8600.00")]


@needs_tesseract
def test_scanned_pdf_falls_back_to_ocr():
    buf = io.BytesIO()
    _image_of((SAMPLES / "clean_invoice.txt").read_text(encoding="utf-8")).save(buf, "PDF")
    doc = load_document(buf.getvalue(), "invoice")
    assert doc.method == "pdf-ocr" and "38,475.00" in doc.text
