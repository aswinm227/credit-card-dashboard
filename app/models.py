import warnings
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import UniqueConstraint
from sqlalchemy.exc import SAWarning

from .extensions import db

warnings.filterwarnings("ignore", message="Dialect sqlite.*does \\*not\\* support Decimal", category=SAWarning)

ZERO = Decimal("0")
Money = db.Numeric(14, 2)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Setting(db.Model):
    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")


class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)


class BankProfile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    parser_code = db.Column(db.String(30), nullable=False, default="generic")
    sender_rules = db.Column(db.Text, default="")      # comma separated: address or @domain
    subject_keywords = db.Column(db.Text, default="")  # comma separated
    filename_patterns = db.Column(db.Text, default="")  # comma separated, * wildcard
    password_mode = db.Column(db.String(10), default="none")  # none | fixed | template
    password_enc = db.Column(db.Text, default="")
    password_template = db.Column(db.String(200), default="")
    password_vars_enc = db.Column(db.Text, default="")  # encrypted JSON: name, dob, pan, mobile
    parser_config = db.Column(db.Text, default="")      # JSON: extra label regexes
    enabled = db.Column(db.Boolean, default=True, nullable=False)
    cards = db.relationship("Card", backref="bank", cascade="all, delete-orphan")


class Card(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    bank_id = db.Column(db.Integer, db.ForeignKey("bank_profile.id"), nullable=False)
    display_name = db.Column(db.String(80), nullable=False)
    holder_name = db.Column(db.String(80), default="")
    last4 = db.Column(db.String(4), nullable=False)
    card_type = db.Column(db.String(30), default="")
    email_rule = db.Column(db.String(200), default="")
    active = db.Column(db.Boolean, default=True, nullable=False)
    statements = db.relationship("Statement", backref="card")


class Statement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    bank_id = db.Column(db.Integer, db.ForeignKey("bank_profile.id"))
    card_id = db.Column(db.Integer, db.ForeignKey("card.id"))
    gmail_message_id = db.Column(db.String(64))
    filename = db.Column(db.String(200), default="")
    file_path = db.Column(db.String(500), default="")
    file_sha256 = db.Column(db.String(64), index=True)
    decrypted = db.Column(db.Boolean, default=False)
    statement_date = db.Column(db.Date)
    period_start = db.Column(db.Date)
    period_end = db.Column(db.Date)
    due_date = db.Column(db.Date)
    total_due = db.Column(Money)
    min_due = db.Column(Money)
    previous_balance = db.Column(Money)
    payments_received = db.Column(Money)
    purchases = db.Column(Money)
    fees = db.Column(Money)
    interest = db.Column(Money)
    gst = db.Column(Money)
    credit_limit = db.Column(Money)
    available_limit = db.Column(Money)
    confidence = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(10), default="review", index=True)  # imported | review
    review_reason = db.Column(db.String(300), default="")
    scheduled = db.Column(db.Boolean, default=False)
    manually_edited = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    bank_ref = db.relationship("BankProfile", foreign_keys=[bank_id])
    transactions = db.relationship("Transaction", backref="statement", cascade="all, delete-orphan")
    payments = db.relationship("Payment", backref="statement", cascade="all, delete-orphan",
                               order_by="Payment.paid_on")

    @property
    def paid_amount(self) -> Decimal:
        return sum((p.amount for p in self.payments if not p.voided), ZERO)

    @property
    def balance(self) -> Decimal:
        return max((self.total_due or ZERO) - self.paid_amount, ZERO)

    @property
    def display_status(self) -> str:
        if self.status == "review":
            return "review"
        if (self.total_due or ZERO) <= 0 or self.balance <= 0:
            return "paid"
        if self.due_date and self.due_date < date.today():
            return "overdue"
        if self.scheduled:
            return "scheduled"
        if self.paid_amount > 0:
            return "partial"
        if self.due_date and (self.due_date - date.today()).days <= 7:
            return "due_soon"
        return "pending"

    @property
    def days_left(self):
        return (self.due_date - date.today()).days if self.due_date else None


class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    statement_id = db.Column(db.Integer, db.ForeignKey("statement.id"), nullable=False, index=True)
    txn_date = db.Column(db.Date)
    description = db.Column(db.String(300), default="")
    merchant = db.Column(db.String(100), default="")
    amount = db.Column(Money, nullable=False)
    is_credit = db.Column(db.Boolean, default=False)
    category = db.Column(db.String(40), default="Other")
    currency = db.Column(db.String(3), default="INR")
    emi_info = db.Column(db.String(100), default="")
    fingerprint = db.Column(db.String(40), nullable=False)
    __table_args__ = (UniqueConstraint("statement_id", "fingerprint", name="uq_txn_fingerprint"),)


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    statement_id = db.Column(db.Integer, db.ForeignKey("statement.id"), nullable=False, index=True)
    paid_on = db.Column(db.Date, nullable=False)
    amount = db.Column(Money, nullable=False)
    reference = db.Column(db.String(100), default="")
    notes = db.Column(db.String(300), default="")
    voided = db.Column(db.Boolean, default=False, nullable=False)


class ProcessedAttachment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(200), unique=True, nullable=False)  # messageId:attachmentPartId
    result = db.Column(db.String(20), default="")
    statement_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utcnow)


class SyncLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    started_at = db.Column(db.DateTime, default=utcnow)
    finished_at = db.Column(db.DateTime)
    trigger = db.Column(db.String(10), default="manual")
    status = db.Column(db.String(10), default="running")  # running | success | partial | failed
    emails_checked = db.Column(db.Integer, default=0)
    imported = db.Column(db.Integer, default=0)
    review = db.Column(db.Integer, default=0)
    failed = db.Column(db.Integer, default=0)
    message = db.Column(db.String(500), default="")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, default=utcnow)
    action = db.Column(db.String(40))
    statement_id = db.Column(db.Integer)
    detail = db.Column(db.String(500), default="")
