from datetime import date
from decimal import Decimal

from app.parsers import detect_parser
from app.parsers.base_parser import parse_date

from .conftest import HDFC_LINES, ICICI_LINES


def test_table_layout_hdfc():
    text = "\n".join(HDFC_LINES)
    cls = detect_parser(text)
    assert cls.code == "hdfc"
    r = cls().parse(text)
    f = r.fields
    assert f["total_due"] == Decimal("12345.67") and f["min_due"] == Decimal("617.00")
    assert f["due_date"] == date(2025, 12, 25) and f["statement_date"] == date(2025, 12, 5)
    assert f["last4"] == "1234" and f["credit_limit"] == Decimal("200000.00")
    assert f["available_limit"] == Decimal("187654.33")
    assert f["period_start"] == date(2025, 11, 6)
    assert not r.problems and r.confidence >= 0.9


def test_inline_layout_icici():
    r = detect_parser("\n".join(ICICI_LINES))().parse("\n".join(ICICI_LINES))
    assert r.fields["total_due"] == Decimal("8200.00") and r.fields["last4"] == "9876"
    assert r.fields["due_date"] == date(2025, 12, 30)


def test_transactions_extracted_and_classified():
    r = detect_parser("\n".join(HDFC_LINES))().parse("\n".join(HDFC_LINES))
    assert len(r.transactions) == 5
    credits = [t for t in r.transactions if t["is_credit"]]
    assert len(credits) == 1 and credits[0]["amount"] == Decimal("5000.00")
    assert any(t["emi_info"] for t in r.transactions)


def test_missing_values_not_invented():
    r = detect_parser("Some random text with nothing useful")().parse("Some random text with nothing useful")
    assert r.fields["total_due"] is None and r.fields["due_date"] is None
    assert "Amount not detected" in r.problems and r.confidence < 0.5


def test_credit_balance_and_custom_labels():
    from app.parsers import GenericParser
    r = GenericParser({"total_due": [r"amount\s+to\s+pay"]}).parse("Amount to pay Rs. 100.00\nDue Date 01/01/2026")
    assert r.fields["total_due"] == Decimal("100.00")
    r = GenericParser().parse("Total Amount Due 500.00 Cr\nDue Date 01/01/2026")
    assert r.fields["total_due"] == Decimal("-500.00")


def test_date_formats():
    assert parse_date("05 Dec 2025") == date(2025, 12, 5)
    assert parse_date("05-12-25") == date(2025, 12, 5)
    assert parse_date("not a date") is None
