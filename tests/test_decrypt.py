"""Unlocking encrypted statements, including PDFs with damaged document-level objects."""
import io

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import DecodedStreamObject, NameObject

from app.services import pdf_service

canvas = pytest.importorskip("reportlab.pdfgen.canvas")


def _plain_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "Total Amount Due 100.00 Payment Due Date 30/12/2026 statement text padding for length")
    c.save()
    return buf.getvalue()


def _encrypted(password="secret", break_metadata=False) -> bytes:
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(_plain_pdf())))
    if break_metadata:
        meta = DecodedStreamObject()
        meta.set_data(b"<x:xmpmeta>" + b"A" * 300 + b"</x:xmpmeta>")
        meta[NameObject("/Type")] = NameObject("/Metadata")
        meta[NameObject("/Subtype")] = NameObject("/XML")
        w._root_object[NameObject("/Metadata")] = w._add_object(meta)
    w.encrypt(password)
    out = io.BytesIO()
    w.write(out)
    raw = out.getvalue()
    if break_metadata:  # the metadata object is written last: damage its endstream marker
        i = raw.rfind(b"endstream")
        raw = raw[:i] + b"endstrXXX" + raw[i + 9:]
    return raw


def _text(data: bytes) -> str:
    return pdf_service.extract_text(data, ocr=False)[0]


def test_normal_encrypted_pdf_unlocks():
    plain = pdf_service.decrypt(_encrypted(), ["wrong", "secret"])
    assert plain and not pdf_service.is_encrypted(plain) and "Total Amount Due 100.00" in _text(plain)


def test_wrong_password_returns_none():
    assert pdf_service.decrypt(_encrypted(), ["nope"]) is None


def test_unencrypted_pdf_passes_through():
    data = _plain_pdf()
    assert pdf_service.decrypt(data, []) == data


def test_damaged_stream_no_longer_breaks_unlock():
    data = _encrypted(break_metadata=True)
    with pytest.raises(PdfReadError):  # this is the failure seen in the traceback
        PdfWriter(clone_from=_unlocked_reader(data))
    plain = pdf_service.decrypt(data, ["secret"])
    assert plain and "Total Amount Due 100.00" in _text(plain)


def _unlocked_reader(data: bytes) -> PdfReader:
    r = PdfReader(io.BytesIO(data))
    assert r.decrypt("secret")
    return r


def test_pikepdf_is_the_last_resort(monkeypatch):
    pytest.importorskip("pikepdf")

    def boom(_reader):
        raise PdfReadError("damaged")

    monkeypatch.setattr(pdf_service, "_clone_full", boom)
    monkeypatch.setattr(pdf_service, "_clone_pages", boom)
    plain = pdf_service.decrypt(_encrypted(), ["secret"])
    assert plain and "Total Amount Due 100.00" in _text(plain)


def test_all_methods_failing_gives_a_clear_error_not_a_crash(monkeypatch):
    def boom(*_a):
        raise PdfReadError("damaged")

    monkeypatch.setattr(pdf_service, "_clone_full", boom)
    monkeypatch.setattr(pdf_service, "_clone_pages", boom)
    monkeypatch.setattr(pdf_service, "_resave_pikepdf", boom)
    with pytest.raises(pdf_service.PdfError, match="damaged"):
        pdf_service.decrypt(_encrypted(), ["secret"])


def test_bank_test_route_survives_damaged_pdf(logged, app):
    from app.extensions import db
    from app.models import BankProfile
    from app.security import crypto

    b = BankProfile(name="Test Bank", parser_code="generic", password_mode="fixed",
                    password_enc=crypto.encrypt("secret"))
    db.session.add(b)
    db.session.commit()
    r = logged.post(f"/settings/banks/{b.id}/test", content_type="multipart/form-data",
                    data={"pdf": (io.BytesIO(_encrypted(break_metadata=True)), "stmt.pdf")})
    assert r.status_code == 200  # was a 500 (PdfReadError) before the fallbacks
    assert b"did not unlock" not in r.data and b"damaged" not in r.data.lower()


def test_pipeline_records_review_reason_instead_of_crashing(app, monkeypatch):
    from app.extensions import db
    from app.models import BankProfile
    from app.security import crypto
    from app.services import statement_service as ss

    def boom(*_a):
        raise PdfReadError("damaged")

    monkeypatch.setattr(pdf_service, "_clone_full", boom)
    monkeypatch.setattr(pdf_service, "_clone_pages", boom)
    monkeypatch.setattr(pdf_service, "_resave_pikepdf", boom)
    b = BankProfile(name="Test Bank", parser_code="generic", password_mode="fixed",
                    password_enc=crypto.encrypt("secret"))
    db.session.add(b)
    db.session.commit()
    out = ss.process_pdf(_encrypted(), "stmt.pdf", bank=b)
    assert out.result == "review" and "decryption failed" in out.statement.review_reason.lower()
