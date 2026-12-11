import csv
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..models import ZERO, Payment, Statement


def _f(v) -> float:
    return float(v or 0)


def _months(sts):
    return sorted({f"{s.statement_date:%Y-%m}" for s in sts if s.statement_date})


def filtered(year=None, month=None, bank_id=None, card_id=None, category=None):
    q = Statement.query.filter_by(status="imported")
    if bank_id:
        q = q.filter(Statement.bank_id == bank_id)
    if card_id:
        q = q.filter(Statement.card_id == card_id)
    sts = [s for s in q.all() if s.statement_date
           and (not year or s.statement_date.year == year)
           and (not month or s.statement_date.month == month)]
    txns = []
    for s in sts:
        for t in s.transactions:
            if not category or t.category == category:
                txns.append(t)
    return sts, txns


def report_data(**flt) -> dict:
    sts, txns = filtered(**flt)
    debits = [t for t in txns if not t.is_credit]
    monthly = defaultdict(Decimal)
    outstanding = defaultdict(Decimal)
    fees = defaultdict(Decimal)
    interest = defaultdict(Decimal)
    for s in sts:
        m = f"{s.statement_date:%Y-%m}"
        monthly[m] += s.total_due or ZERO
        outstanding[m] += s.balance
        fees[m] += s.fees or ZERO
        interest[m] += s.interest or ZERO
    by_bank, by_card, by_cat, txn_month = (defaultdict(Decimal) for _ in range(4))
    for t in debits:
        s = t.statement
        by_bank[s.bank_ref.name if s.bank_ref else "Unknown"] += t.amount
        by_card[f"{s.card.display_name} ••{s.card.last4}" if s.card else "Unknown"] += t.amount
        by_cat[t.category or "Other"] += t.amount
        if t.txn_date:
            txn_month[f"{t.txn_date:%Y-%m}"] += t.amount
    this_year = date.today().year
    ytd = sum((t.amount for t in debits if t.txn_date and t.txn_date.year == this_year), ZERO)
    sids = [s.id for s in sts]
    pays = Payment.query.filter(Payment.statement_id.in_(sids), Payment.voided.is_(False)).order_by(
        Payment.paid_on.desc()).all() if sids else []
    months = _months(sts)
    def series(d): return [_f(d.get(m)) for m in months]
    return {
        "months": months,
        "monthly_bills": series(monthly), "outstanding": series(outstanding),
        "fees": series(fees), "interest": series(interest),
        "txn_months": sorted(txn_month), "txn_month_values": [_f(txn_month[m]) for m in sorted(txn_month)],
        "bank": {"labels": list(by_bank), "values": [_f(v) for v in by_bank.values()]},
        "card": {"labels": list(by_card), "values": [_f(v) for v in by_card.values()]},
        "category": {"labels": list(by_cat), "values": [_f(v) for v in by_cat.values()]},
        "ytd": _f(ytd),
        "payments": [{"date": p.paid_on.isoformat(), "amount": _f(p.amount), "ref": p.reference,
                      "card": p.statement.card.display_name if p.statement.card else ""} for p in pays[:50]],
    }


def transactions_csv(**flt) -> str:
    _, txns = filtered(**flt)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "bank", "card", "description", "merchant", "category", "type", "amount_inr"])
    for t in sorted(txns, key=lambda x: x.txn_date or date.min):
        s = t.statement
        w.writerow([t.txn_date, s.bank_ref.name if s.bank_ref else "", s.card.display_name if s.card else "",
                    _safe(t.description), _safe(t.merchant), t.category, "credit" if t.is_credit else "debit", t.amount])
    return buf.getvalue()


def statements_csv(**flt) -> str:
    sts, _ = filtered(**flt)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["bank", "card", "statement_date", "due_date", "total_due", "min_due", "paid", "balance", "status"])
    for s in sorted(sts, key=lambda x: x.statement_date):
        w.writerow([s.bank_ref.name if s.bank_ref else "", s.card.display_name if s.card else "",
                    s.statement_date, s.due_date, s.total_due, s.min_due, s.paid_amount, s.balance, s.display_status])
    return buf.getvalue()


def _safe(v: str) -> str:
    """Neutralise spreadsheet formula injection in exported text."""
    return "'" + v if v and v[0] in "=+-@" else v


def report_pdf(**flt) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    d = report_data(**flt)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Credit card report")
    st = getSampleStyleSheet()
    el = [Paragraph("Credit card report", st["Title"]), Paragraph(f"Generated {date.today():%d %b %Y}", st["Normal"]),
          Spacer(1, 12), Paragraph(f"Year-to-date spending: Rs. {d['ytd']:,.2f}", st["Heading3"])]

    def table(title, rows, head):
        el.append(Paragraph(title, st["Heading2"]))
        t = Table([head] + rows, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17383a")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), .25, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        el.extend([t, Spacer(1, 10)])

    table("Monthly bills", [[m, f"{v:,.2f}", f"{o:,.2f}"] for m, v, o in
                            zip(d["months"], d["monthly_bills"], d["outstanding"], strict=False)], ["Month", "Billed (Rs.)", "Outstanding (Rs.)"])
    for key, title in (("bank", "Spending by bank"), ("card", "Spending by card"), ("category", "Spending by category")):
        table(title, [[a, f"{b:,.2f}"] for a, b in zip(d[key]["labels"], d[key]["values"], strict=False)], ["Name", "Amount (Rs.)"])
    doc.build(el)
    return buf.getvalue()
