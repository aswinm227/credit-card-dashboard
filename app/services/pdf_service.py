import io
import logging

import pdfplumber
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

log = logging.getLogger(__name__)


class PdfError(Exception):
    pass


def validate_pdf(data: bytes, max_bytes: int) -> None:
    if len(data) > max_bytes:
        raise PdfError("File is larger than the allowed limit")
    if not data.lstrip()[:5] == b"%PDF-":
        raise PdfError("File is not a PDF")
    try:
        PdfReader(io.BytesIO(data))
    except (PyPdfError, ValueError, OSError) as exc:
        raise PdfError("PDF is corrupted or unreadable") from exc


def is_encrypted(data: bytes) -> bool:
    return PdfReader(io.BytesIO(data)).is_encrypted


def decrypt(data: bytes, passwords: list[str]) -> bytes | None:
    """Return an unencrypted copy of the PDF, or None if no password works."""
    reader = PdfReader(io.BytesIO(data))
    if not reader.is_encrypted:
        return data
    for pw in dict.fromkeys(p for p in passwords if p):
        try:
            ok = reader.decrypt(pw)
        except (PyPdfError, ValueError, NotImplementedError):
            continue
        if ok:
            writer = PdfWriter(clone_from=reader)
            out = io.BytesIO()
            writer.write(out)
            return out.getvalue()
    return None


def extract_text(data: bytes, ocr: bool = True) -> tuple[str, bool]:
    """Returns (text, used_ocr). Never logs document content."""
    text = ""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception:  # noqa: BLE001 - pdfplumber raises many types
        log.warning("Text extraction failed")
    if len(text.strip()) >= 80 or not ocr:
        return text, False
    try:
        import pytesseract
        from pdf2image import convert_from_bytes

        pages = convert_from_bytes(data, dpi=200, first_page=1, last_page=8)
        return "\n".join(pytesseract.image_to_string(p) for p in pages), True
    except Exception:  # noqa: BLE001
        log.warning("OCR failed or Tesseract/poppler is not installed")
        return text, False
