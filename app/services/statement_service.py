"""Statement pipeline: validate -> identify bank -> decrypt -> extract -> parse -> card match -> store."""
import fnmatch
import hashlib
import logging
from dataclasses import dataclass
from decimal import Decimal

from flask import current_app

from ..extensions import db
from ..models import BankProfile, Card, Statement, Transaction
from ..parsers import detect_parser, get_parser
from ..parsers.base_parser import txn_fingerprint
from . import categorizer, passwords, pdf_service, settings
from .util import audit, parse_json, safe_filename, storage_dir

log = logging.getLogger(__name__)
AMOUNT_COLS = ["total_due", "min_due", "previous_balance", "payments_received", "purchases", "fees",
               "interest", "gst", "credit_limit", "available_limit"]
DATE_COLS = ["statement_date", "due_date", "period_start", "period_end"]


@dataclass
class Outcome:
    statement: Statement | None
    result: str  # imported | review | duplicate


def _split(raw: str) -> list[str]:
    return [x.strip().lower() for x in (raw or "").split(",") if x.strip()]


def identify_bank(sender: str, subject: str, filename: str) -> BankProfile | None:
    best, best_score = None, 0
    sender, subject, filename = sender.lower(), subject.lower(), filename.lower()
    for b in BankProfile.query.filter_by(enabled=True).all():
        score = 0
        if any(r in sender for r in _split(b.sender_rules)):
            score += 3
        if any(k in subject for k in _split(b.subject_keywords)):
            score += 2
        if any(fnmatch.fnmatch(filename, p) for p in _split(b.filename_patterns)):
            score += 2
        if score > best_score:
            best, best_score = b, score
    return best


def identify_card(bank: BankProfile | None, last4: str | None, sender: str, subject: str):
    if bank is None:
        return None
    cards = [c for c in bank.cards if c.active]
    if last4:
        hit = [c for c in cards if c.last4 == last4]
        if not hit and len(last4) < 4:  # some banks print only the last 2 digits of the card
            hit = [c for c in cards if (c.last4 or "").endswith(last4)]
        if len(hit) == 1:
            return hit[0]
    rule_hits = [c for c in cards if c.email_rule and c.email_rule.lower() in f"{sender} {subject}".lower()]
    if len(rule_hits) == 1:
        return rule_hits[0]
    if not last4 and len(cards) == 1:
        return cards[0]
    return None


def _save_file(data: bytes, sha: str, filename: str) -> str:
    path = storage_dir() / sha[:2] / f"{sha[:16]}_{safe_filename(filename)}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def _apply_parse(st: Statement, text: str, bank: BankProfile | None, sender: str, subject: str,
                 force_card_id: int | None = None) -> list[str]:
    reasons: list[str] = []
    cfg = parse_json(bank.parser_config, {}) if bank else {}
    parser_cls = get_parser(bank.parser_code) if bank and bank.parser_code != "generic" else detect_parser(text)
    res = parser_cls(cfg).parse(text)
    for col in AMOUNT_COLS + DATE_COLS:
        setattr(st, col, res.fields.get(col))
    st.confidence = res.confidence
    reasons += res.problems

    if bank is None:
        # try to recover the bank from the statement text itself
        if parser_cls.code != "generic":
            bank = BankProfile.query.filter_by(parser_code=parser_cls.code, enabled=True).first()
            if bank:
                st.bank_id = bank.id
        if bank is None:
            reasons.append("Unknown bank")
    card = db.session.get(Card, force_card_id) if force_card_id else identify_card(
        bank, res.fields.get("last4"), sender, subject)
    if card:
        st.card_id = card.id
    else:
        reasons.append("Unknown card")

    # replace transactions
    st.transactions.clear()
    seen: dict[str, int] = {}
    for t in res.transactions:
        base = txn_fingerprint(t, 0)
        n = seen.get(base, 0)
        seen[base] = n + 1
        st.transactions.append(Transaction(
            txn_date=t["txn_date"], description=t["description"], amount=t["amount"],
            is_credit=t["is_credit"], currency=t["currency"], emi_info=t["emi_info"],
            merchant=categorizer.merchant_of(t["description"]),
            category=categorizer.categorize(t["description"], t["emi_info"]),
            fingerprint=txn_fingerprint(t, n)))

    if st.card_id and st.statement_date and st.total_due is not None:
        dup = Statement.query.filter(
            Statement.id != (st.id or -1), Statement.card_id == st.card_id,
            Statement.statement_date == st.statement_date, Statement.total_due == st.total_due,
            Statement.status == "imported").first()
        if dup:
            reasons.append("Duplicate suspicion")
    return reasons


def _finish(st: Statement, reasons: list[str]) -> Outcome:
    st.review_reason = "; ".join(dict.fromkeys(reasons))[:300]
    st.status = "review" if reasons else "imported"
    db.session.commit()
    return Outcome(st, st.status)


def process_pdf(data: bytes, filename: str, *, sender: str = "", subject: str = "", message_id: str = "",
                bank: BankProfile | None = None, extra_passwords: list[str] | None = None) -> Outcome:
    sha = hashlib.sha256(data).hexdigest()
    existing = Statement.query.filter_by(file_sha256=sha).first()
    if existing:
        return Outcome(existing, "duplicate")
    try:
        pdf_service.validate_pdf(data, current_app.config["MAX_PDF_BYTES"])
    except pdf_service.PdfError as exc:
        st = Statement(filename=safe_filename(filename), file_sha256=sha, gmail_message_id=message_id,
                       file_path=_save_file(data, sha, filename))
        db.session.add(st)
        return _finish(st, [f"Invalid PDF: {exc}"])

    bank = bank or identify_bank(sender, subject, filename)
    st = Statement(filename=safe_filename(filename), file_sha256=sha, gmail_message_id=message_id,
                   bank_id=bank.id if bank else None)
    db.session.add(st)
    return _run(st, data, sender, subject, extra_passwords or [])


def _run(st: Statement, data: bytes, sender: str, subject: str, extra: list[str],
         force_card_id: int | None = None) -> Outcome:
    bank = db.session.get(BankProfile, st.bank_id) if st.bank_id else None
    last4s = [c.last4 for c in bank.cards if c.active] if bank else []
    reasons: list[str] = []
    plain = data
    if pdf_service.is_encrypted(data):
        pw = list(extra) + passwords.candidates(bank, last4s)
        if not pw:
            st.file_path = st.file_path or _save_file(data, st.file_sha256, st.filename)
            return _finish(st, ["Password not configured"])
        try:
            plain = pdf_service.decrypt(data, pw)
        except pdf_service.PdfError as exc:
            st.file_path = st.file_path or _save_file(data, st.file_sha256, st.filename)
            return _finish(st, [f"PDF decryption failed: {exc}"])
        if plain is None:
            st.file_path = st.file_path or _save_file(data, st.file_sha256, st.filename)
            return _finish(st, ["PDF decryption failed"])
        st.decrypted = True
    st.file_path = _save_file(plain, st.file_sha256, st.filename)
    text, used_ocr = pdf_service.extract_text(plain, settings.get_bool("ocr_enabled"))
    if len(text.strip()) < 40:
        return _finish(st, ["OCR extraction failed"])
    reasons += _apply_parse(st, text, bank, sender, subject, force_card_id)
    if used_ocr:
        reasons.append("OCR used - verify values")
    return _finish(st, reasons)


def reprocess(st: Statement, *, bank_id: int | None = None, card_id: int | None = None,
              extra_passwords: list[str] | None = None) -> Outcome:
    from pathlib import Path

    if bank_id:
        st.bank_id = bank_id
    if card_id:
        st.card_id = card_id
    path = Path(st.file_path) if st.file_path else None
    if path is None or not path.is_file():
        return _finish(st, ["Original file missing"])
    out = _run(st, path.read_bytes(), "", "", extra_passwords or [], card_id)
    audit("reprocess", st.id, f"result={out.result}")
    return out


def validate_for_approval(st: Statement) -> list[str]:
    errs = []
    if not st.card_id:
        errs.append("Select a card")
    if st.total_due is None:
        errs.append("Enter the total amount due")
    if st.due_date is None and (st.total_due or Decimal(0)) > 0:
        errs.append("Enter the payment due date")
    return errs
