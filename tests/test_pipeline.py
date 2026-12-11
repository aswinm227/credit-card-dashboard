import json
from decimal import Decimal

from app.extensions import db
from app.models import BankProfile, Card, Statement, Transaction
from app.security import crypto
from app.services import passwords, pdf_service, statement_service

from .conftest import HDFC_LINES, ICICI_LINES, make_pdf

PW = "RAHU0102"


def test_template_password_rendering(hdfc):
    assert passwords.candidates(hdfc, ["1234"]) == [PW]
    assert passwords.render_template("{name4}{mobile4}", {"name": "Al Bo"}) is None  # missing value


def test_fixed_password_is_encrypted_at_rest(app):
    b = BankProfile(name="X", password_mode="fixed", password_enc=crypto.encrypt("s3cret"))
    assert "s3cret" not in b.password_enc and passwords.candidates(b) == ["s3cret"]


def test_pdf_decrypt_and_wrong_password():
    data = make_pdf(HDFC_LINES, "pw123")
    assert pdf_service.is_encrypted(data)
    assert pdf_service.decrypt(data, ["bad"]) is None
    plain = pdf_service.decrypt(data, ["bad", "pw123"])
    text, ocr = pdf_service.extract_text(plain, ocr=False)
    assert "Total Dues" in text and not ocr


def test_validate_pdf_rejects_non_pdf(app):
    import pytest
    with pytest.raises(pdf_service.PdfError):
        pdf_service.validate_pdf(b"MZ not a pdf", 1000)
    with pytest.raises(pdf_service.PdfError):
        pdf_service.validate_pdf(make_pdf(["x"]), 10)


def test_full_import_encrypted_statement(hdfc):
    out = statement_service.process_pdf(make_pdf(HDFC_LINES, PW), "Stmt 2025?.pdf",
                                        sender="alerts@hdfcbank.net", subject="Your credit card statement")
    st = out.statement
    assert out.result == "imported", st.review_reason
    assert st.card.last4 == "1234" and st.total_due == Decimal("12345.67")
    assert st.decrypted and len(st.transactions) == 5
    cats = {t.description: t.category for t in st.transactions}
    assert cats["SWIGGY BANGALORE"] == "Food and Dining" and cats["HPCL PETROL PUMP"] == "Fuel"
    assert cats["LAPTOP EMI 3/12"] == "EMI"
    assert "?" not in st.file_path.split("/")[-1]  # filename sanitised


def test_duplicate_pdf_not_imported_twice(hdfc):
    data = make_pdf(HDFC_LINES, PW)
    a = statement_service.process_pdf(data, "a.pdf", sender="x@hdfcbank.net", subject="statement")
    b = statement_service.process_pdf(data, "a.pdf", sender="x@hdfcbank.net", subject="statement")
    assert b.result == "duplicate" and b.statement.id == a.statement.id
    assert Statement.query.count() == 1


def test_duplicate_suspicion_for_same_content(hdfc):
    statement_service.process_pdf(make_pdf(HDFC_LINES, PW), "a.pdf", sender="x@hdfcbank.net", subject="statement")
    out = statement_service.process_pdf(make_pdf(HDFC_LINES + [" "], PW), "b.pdf", sender="x@hdfcbank.net", subject="statement")
    assert out.result == "review" and "Duplicate suspicion" in out.statement.review_reason


def test_wrong_password_goes_to_review_then_manual_retry(app, hdfc):
    hdfc.password_template = "{name4}{mobile4}"  # unusable rule
    db.session.commit()
    out = statement_service.process_pdf(make_pdf(HDFC_LINES, PW), "a.pdf", sender="x@hdfcbank.net", subject="statement")
    assert out.result == "review" and "Password not configured" in out.statement.review_reason
    hdfc.password_template = "WRONG"
    db.session.commit()
    again = statement_service.reprocess(out.statement, extra_passwords=["nope"])
    assert "decryption failed" in again.statement.review_reason
    final = statement_service.reprocess(out.statement, extra_passwords=[PW])
    assert final.result == "imported" and final.statement.total_due == Decimal("12345.67")


def test_unknown_bank_and_unknown_card_flagged(app):
    out = statement_service.process_pdf(make_pdf(ICICI_LINES), "s.pdf", sender="a@b.com", subject="hello")
    assert out.result == "review" and "Unknown bank" in out.statement.review_reason
    b = BankProfile(name="ICICI", parser_code="icici", sender_rules="icicibank.com")
    db.session.add(b)
    db.session.commit()
    out = statement_service.process_pdf(make_pdf(ICICI_LINES + ["x"]), "t.pdf", sender="n@icicibank.com", subject="")
    assert "Unknown card" in out.statement.review_reason
    db.session.add(Card(bank_id=b.id, display_name="Coral", last4="9876"))
    db.session.commit()
    out = statement_service.reprocess(out.statement)
    assert out.result == "imported" and out.statement.card.display_name == "Coral"


def test_approval_validation(app, hdfc):
    st = Statement(status="review")
    assert statement_service.validate_for_approval(st)
    st.card_id, st.total_due = hdfc.cards[0].id, Decimal("0")
    assert statement_service.validate_for_approval(st) == []


def test_transaction_fingerprint_unique(hdfc):
    out = statement_service.process_pdf(make_pdf(HDFC_LINES + ["12/11/2025 SWIGGY BANGALORE 450.00"], PW), "d.pdf",
                                        sender="x@hdfcbank.net", subject="statement")
    fps = [t.fingerprint for t in out.statement.transactions]
    assert len(fps) == len(set(fps)) and Transaction.query.count() == 6


__all__ = ["json"]


def test_ocr_fallback_on_scanned_pdf(app, hdfc):
    import shutil

    import pytest
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        pytest.skip("Tesseract/poppler not installed")
    import io

    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1650, 700), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=44)
    for i, line in enumerate(["HDFC Bank Credit Card Statement", "Statement Date 05/12/2025",
                              "Total Amount Due Rs. 4,321.00", "Minimum Amount Due Rs. 216.00",
                              "Payment Due Date 25/12/2025", "Card No 4375 25XX XXXX 1234"]):
        d.text((40, 30 + i * 100), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "PDF", resolution=200)
    out = statement_service.process_pdf(buf.getvalue(), "scan.pdf", sender="a@hdfcbank.net", subject="statement")
    st = out.statement
    assert st.total_due == Decimal("4321.00"), st.review_reason
    assert "OCR used" in st.review_reason and out.result == "review"  # OCR output is always flagged for verification
