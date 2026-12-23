"""Tesseract OCR for scans and photos. Optional: the app works without it for text PDFs and .txt."""
from __future__ import annotations

import shutil


def ocr_available() -> bool:
    if shutil.which("tesseract") is None:
        return False
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return True


def ocr_image(image) -> str:
    """image: a PIL.Image. --psm 6 keeps table rows on one line, which the invoice parser needs."""
    import pytesseract
    from PIL import ImageOps

    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    return pytesseract.image_to_string(gray, config="--psm 6")
