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
    """Return an unencrypted copy of the PDF, or None if no password works.

    Raises PdfError when the password is right but the file cannot be re-saved by any method.
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
    except (PyPdfError, ValueError, OSError) as exc:
        raise PdfError("PDF is corrupted or unreadable") from exc
    if not encrypted:
        return data
    for pw in dict.fromkeys(p for p in passwords if p):
        try:
            ok = reader.decrypt(pw)
        except (PyPdfError, ValueError, NotImplementedError):
            continue
        if ok:
            plain = _resave_unencrypted(reader, data, pw)
            if plain is None:
                raise PdfError("The PDF was unlocked but its internal structure is damaged and could not be "
                               "re-saved. Install the optional 'pikepdf' package, or unlock it in another tool first")
            return plain
    return None


def _clone_full(reader: PdfReader) -> bytes:
    writer = PdfWriter(clone_from=reader)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _clone_pages(reader: PdfReader) -> bytes:
    """Copy only the pages. Skips bookmarks, metadata and other document-level objects, which is
    where some banks' PDFs have damaged streams that make a full clone fail."""
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _resave_pikepdf(data: bytes, password: str) -> bytes:
    import pikepdf  # optional: qpdf is the most forgiving reader of damaged files

    with pikepdf.open(io.BytesIO(data), password=password) as pdf:
        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()


def _resave_unencrypted(reader: PdfReader, data: bytes, password: str) -> bytes | None:
    """Try progressively more forgiving ways to write an unencrypted copy."""
    for name, attempt in (("full copy", lambda: _clone_full(reader)),
                          ("pages only", lambda: _clone_pages(reader)),
                          ("pikepdf", lambda: _resave_pikepdf(data, password))):
        try:
            out = attempt()
            if out:
                return out
        except ImportError:
            log.info("Unlock method '%s' unavailable (package not installed)", name)
        except Exception as exc:  # noqa: BLE001 - pypdf/pikepdf raise many types on damaged files
            log.warning("Unlock method '%s' failed: %s", name, type(exc).__name__)
    return None


def _page_text(page) -> str:
    """Page text with doubled glyphs removed (some banks fake bold by drawing each letter twice,
    which otherwise reads as 'SSTTAATTEEMMEENNTT DDAATTEE')."""
    try:
        return page.dedupe_chars().extract_text() or ""
    except Exception:  # noqa: BLE001 - fall back to the plain page
        return page.extract_text() or ""


def extract_text(data: bytes, ocr: bool = True) -> tuple[str, bool]:
    """Returns (text, used_ocr). Never logs document content."""
    text = ""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join(_page_text(page) for page in pdf.pages)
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
