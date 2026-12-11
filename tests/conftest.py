import io

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app import create_app
from app.extensions import db
from app.models import Admin, BankProfile, Card
from app.security import auth as sec
from app.services import settings


def make_pdf(lines: list[str], password: str | None = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in lines:
        c.drawString(40, y, line)
        y -= 16
    c.save()
    data = buf.getvalue()
    if password:
        w = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
        w.encrypt(password)
        out = io.BytesIO()
        w.write(out)
        data = out.getvalue()
    return data


HDFC_LINES = [
    "HDFC Bank Credit Card Statement", "Card No: 4375 25XX XXXX 1234", "Statement Date 05/12/2025",
    "Billing Period 06 Nov 2025 - 05 Dec 2025", "Payment Due Date Total Dues Minimum Amount Due",
    "25/12/2025 12,345.67 617.00", "Credit Limit Rs. 200000.00", "Available Credit Limit Rs. 187654.33",
    "12/11/2025 SWIGGY BANGALORE 450.00", "15/11/2025 PAYMENT RECEIVED THANK YOU 5,000.00 Cr",
    "20/11/2025 AMAZON PAY INDIA 2,300.50", "22/11/2025 HPCL PETROL PUMP 1,500.00",
    "01/12/2025 LAPTOP EMI 3/12 4,000.00",
]
ICICI_LINES = [
    "ICICI Bank Credit Card Statement", "Card Number 4000 XXXX XXXX 9876", "Statement Date: 10/12/2025",
    "Total Amount Due: Rs. 8,200.00", "Minimum Amount Due: Rs. 410.00", "Payment Due Date: 30/12/2025",
    "05/12/2025 UBER INDIA 320.00",
]


@pytest.fixture()
def app(tmp_path):
    a = create_app({"TESTING": True, "INSTANCE_DIR": str(tmp_path / "inst"),
                    "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
                    "WTF_CSRF_ENABLED": False, "START_SCHEDULER": False})
    sec.reset_rate_limits()
    with a.app_context():
        yield a
        db.session.remove()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def admin(app):
    a = Admin(username="owner", password_hash=sec.hash_password("Str0ng!Passw0rd#"))
    db.session.add(a)
    settings.set_("setup_complete", "1")
    db.session.commit()
    return a


@pytest.fixture()
def logged(client, admin):
    with client.session_transaction() as s:
        s["uid"] = admin.id
    return client


@pytest.fixture()
def hdfc(app):
    b = BankProfile(name="HDFC Bank", parser_code="hdfc", sender_rules="hdfcbank.net",
                    subject_keywords="statement", password_mode="template", password_template="{name4|upper}{dob_ddmm}")
    import json

    from app.security import crypto
    b.password_vars_enc = crypto.encrypt(json.dumps({"name": "Rahul Sharma", "dob": "01021990"}))
    db.session.add(b)
    db.session.commit()
    c = Card(bank_id=b.id, display_name="Regalia", last4="1234")
    db.session.add(c)
    db.session.commit()
    return b
