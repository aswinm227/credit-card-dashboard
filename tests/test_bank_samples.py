"""Regression tests built from real ICICI / IDFC FIRST / SBI Card / Axis statements.

The fixtures in tests/fixtures are the text pdfplumber extracts from those statements, trimmed to the
summary and transaction sections with the cardholder's name, address and ID numbers removed.
"""
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.parsers import detect_parser
from app.parsers.base_parser import parse_date

FIX = Path(__file__).parent / "fixtures"


def parsed(name: str):
    text = (FIX / name).read_text()
    cls = detect_parser(text)
    return cls, cls().parse(text)


def txns(res):
    return [(t["txn_date"], "CR" if t["is_credit"] else "DR", t["amount"]) for t in res.transactions]


def test_icici_amazon_pay():
    cls, r = parsed("icici_amazon.txt")
    f = r.fields
    assert cls.code == "icici" and not r.problems and r.confidence == 1.0
    assert f["total_due"] == D("0.00") and f["min_due"] == D("0.00")
    assert f["statement_date"] == date(2026, 8, 12) and f["due_date"] == date(2026, 8, 30)
    assert (f["period_start"], f["period_end"]) == (date(2026, 7, 13), date(2026, 8, 12))
    assert f["credit_limit"] == D("100000.00") and f["available_limit"] == D("100000.00")
    assert f["previous_balance"] == D("441.24") and f["payments_received"] == D("441.24")
    assert f["last4"] == "1111"
    assert txns(r) == [(date(2026, 7, 27), "CR", D("441.24"))]


def test_idfc_first():
    cls, r = parsed("idfc_first.txt")
    f = r.fields
    assert cls.code == "idfc" and not r.problems and r.confidence == 1.0
    assert f["total_due"] == D("5668.14") and f["min_due"] == D("5361.00")
    assert f["due_date"] == date(2026, 12, 27) and f["statement_date"] == date(2026, 12, 12)
    assert (f["period_start"], f["period_end"]) == (date(2026, 11, 13), date(2026, 12, 12))
    assert f["previous_balance"] == D("11222.25") and f["payments_received"] == D("11222.25")
    assert f["purchases"] == D("314.00") and f["last4"] == "2222"
    assert f["interest"] == D("70.27") and f["gst"] == D("12.64")
    assert txns(r) == [
        (date(2026, 11, 11), "DR", D("70.27")), (date(2026, 11, 13), "DR", D("6.32")),
        (date(2026, 11, 13), "DR", D("6.32")), (date(2026, 11, 11), "DR", D("5271.23")),
        (date(2026, 11, 29), "DR", D("314.00")), (date(2026, 11, 27), "CR", D("11222.25"))]
    # the merchant name is on the line above the date for EMI rows, and gets its amortization suffix
    assert r.transactions[0]["description"] == "AMAZON - Interest Amount Amortization - <12/12>"
    assert r.transactions[0]["emi_info"].startswith("Amortization")
    assert r.transactions[4]["description"] == "EXAMPLE STORE"
    assert sum(t["amount"] for t in r.transactions if not t["is_credit"]) == D("5668.14")


def test_sbi_card():
    cls, r = parsed("sbi_card.txt")
    f = r.fields
    assert cls.code == "sbi" and not r.problems and r.confidence == 1.0
    assert f["total_due"] == D("3580.00") and f["min_due"] == D("3481.00")  # min due shares a line with the CKYC no.
    assert f["statement_date"] == date(2026, 12, 8) and f["due_date"] == date(2026, 12, 28)
    assert (f["period_start"], f["period_end"]) == (date(2026, 11, 9), date(2026, 12, 8))
    assert f["credit_limit"] == D("114000.00") and f["available_limit"] == D("88971.30")
    assert f["previous_balance"] == D("27596.44") and f["payments_received"] == D("3240.00")
    assert f["purchases"] == D("301.00")
    assert f["interest"] == D("314.63") and f["gst"] == D("56.63") and f["fees"] == D("0.00")
    assert f["last4"] == "89"  # SBI only prints the last two digits
    assert txns(r) == [
        (date(2026, 12, 8), "DR", D("3224.49")), (date(2026, 12, 8), "DR", D("314.63")),
        (date(2026, 12, 8), "DR", D("56.63")), (date(2026, 11, 22), "DR", D("2.00")),
        (date(2026, 11, 29), "CR", D("2.00")), (date(2026, 12, 3), "DR", D("299.00")),
        (date(2026, 11, 28), "CR", D("3238.00"))]
    assert r.transactions[0]["emi_info"].startswith("EMI 11/18")


def test_axis_ace():
    cls, r = parsed("axis_ace.txt")
    f = r.fields
    assert cls.code == "axis" and not r.problems and r.confidence == 1.0
    assert f["total_due"] == D("4916.41") and f["min_due"] == D("100.00")
    assert f["due_date"] == date(2026, 12, 30) and f["statement_date"] == date(2026, 12, 10)
    assert (f["period_start"], f["period_end"]) == (date(2026, 11, 12), date(2026, 12, 10))
    assert f["credit_limit"] == D("155000.00") and f["available_limit"] == D("150083.59")
    assert f["previous_balance"] == D("9503.60") and f["purchases"] == D("5047.41")
    assert f["payments_received"] == D("9634.60") and f["last4"] == "3333"
    assert len(r.transactions) == 10
    # the amount is the first Dr/Cr value; the trailing "0.00 Dr" is the cashback column
    assert (date(2026, 11, 10), "CR", D("2.00")) in txns(r)
    assert (date(2026, 11, 29), "DR", D("2922.00")) in txns(r)
    assert (date(2026, 12, 6), "CR", D("129.00")) in txns(r)
    assert sum(t["amount"] for t in r.transactions if not t["is_credit"]) == f["purchases"]
    assert sum(t["amount"] for t in r.transactions if t["is_credit"]) == f["payments_received"]


def test_dr_cr_signs_on_due_amounts():
    from app.parsers import AxisParser
    text = (FIX / "axis_ace.txt").read_text().replace("4,916.41 Dr 100.00 Dr", "4,916.41 Cr 100.00 Dr", 1)
    assert AxisParser().parse(text).fields["total_due"] == D("-4916.41")


@pytest.mark.parametrize("raw, expected", [
    ("August 12, 2026", date(2026, 8, 12)), ("Aug 12 2026", date(2026, 8, 12)),
    ("27/Dec/2026", date(2026, 12, 27)), ("13/Nov/26", date(2026, 11, 13)),
    ("08 Dec 2026", date(2026, 12, 8)), ("11 Nov 26", date(2026, 11, 11)),
])
def test_new_date_formats(raw, expected):
    assert parse_date(raw) == expected


def test_detect_parser_ignores_passing_mentions_of_other_banks():
    text = ((FIX / "icici_amazon.txt").read_text() + "\nFor RuPay/American Express/ Visa/Mastercard\n")
    assert detect_parser(text).code == "icici"


def test_identify_card_matches_trailing_two_digits(app):
    from app.extensions import db
    from app.models import BankProfile, Card
    from app.services.statement_service import identify_card
    bank = BankProfile(name="SBI Card", parser_code="sbi")
    db.session.add(bank)
    db.session.flush()
    card = Card(bank_id=bank.id, display_name="SBI", last4="4567")
    db.session.add(card)
    db.session.commit()
    assert identify_card(bank, "67", "", "") is card
    assert identify_card(bank, "99", "", "") is None


def test_doubled_glyphs_are_removed():
    import io

    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    from app.services import pdf_service
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for _ in range(2):  # fake bold: the same text drawn twice at the same spot
        c.drawString(72, 720, "STATEMENT DATE")
    c.save()
    text, _ = pdf_service.extract_text(buf.getvalue(), ocr=False)
    assert "STATEMENT DATE" in text and "SSTT" not in text
