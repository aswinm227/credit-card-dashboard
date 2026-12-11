import math
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from ..extensions import db
from ..models import ZERO, BankProfile, Card, Payment, Statement, SyncLog, Transaction
from ..security.auth import safe_next
from ..services import categorizer, reports, statement_service, sync_service
from ..services.util import audit, to_date, to_decimal

bp = Blueprint("main", __name__)
PER_PAGE = 10
STATUS_LABEL = {"paid": "Paid", "pending": "Pending", "due_soon": "Due soon", "overdue": "Overdue",
                "partial": "Partially paid", "scheduled": "Payment scheduled", "review": "Needs review"}


def _period_range(period: str):
    t = date.today()
    first = t.replace(day=1)
    if period == "last_month":
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if period == "last_3":
        return (first - timedelta(days=62)).replace(day=1), t
    if period == "year":
        return t.replace(month=1, day=1), t
    if period == "all":
        return None, None
    return first, t


def query_statements(args, period: str | None = None):
    q = Statement.query.filter_by(status="imported").all()
    if period:
        lo, hi = _period_range(period)
        if lo:
            q = [s for s in q if s.statement_date and lo <= s.statement_date <= hi]
    term = (args.get("q") or "").strip().lower()
    if term:
        q = [s for s in q if term in f"{s.bank_ref.name if s.bank_ref else ''} {s.card.display_name if s.card else ''} "
                                      f"{s.card.last4 if s.card else ''}".lower()]
    if args.get("bank_id", type=int):
        q = [s for s in q if s.bank_id == args.get("bank_id", type=int)]
    if args.get("card_id", type=int):
        q = [s for s in q if s.card_id == args.get("card_id", type=int)]
    if args.get("status"):
        q = [s for s in q if s.display_status == args["status"]]
    if args.get("year", type=int):
        q = [s for s in q if s.statement_date and s.statement_date.year == args.get("year", type=int)]
    if args.get("month", type=int):
        q = [s for s in q if s.statement_date and s.statement_date.month == args.get("month", type=int)]
    sort = args.get("sort", "date")
    keys = {"date": lambda s: s.statement_date or date.min, "due": lambda s: s.due_date or date.max,
            "amount": lambda s: s.total_due or ZERO, "bank": lambda s: (s.bank_ref.name if s.bank_ref else "")}
    q.sort(key=keys.get(sort, keys["date"]), reverse=args.get("dir", "desc") == "desc")
    page = max(args.get("page", 1, type=int), 1)
    pages = max(math.ceil(len(q) / PER_PAGE), 1)
    page = min(page, pages)
    return q[(page - 1) * PER_PAGE: page * PER_PAGE], page, pages, len(q)


@bp.route("/")
def dashboard():
    period = request.args.get("period", "this_month")
    open_bills = [s for s in Statement.query.filter_by(status="imported").all()
                  if s.display_status not in ("paid",) and s.total_due and s.total_due > 0]
    today = date.today()
    cards = Card.query.filter_by(active=True).all()
    latest = {}
    for c in cards:
        sts = [s for s in c.statements if s.status == "imported" and s.statement_date]
        latest[c.id] = max(sts, key=lambda s: s.statement_date) if sts else None
    lo, hi = _period_range(period)
    period_total = sum((s.total_due or ZERO for s in Statement.query.filter_by(status="imported")
                        if s.statement_date and (not lo or lo <= s.statement_date <= hi)), ZERO)
    stats = {
        "outstanding": sum((s.balance for s in open_bills), ZERO),
        "min_due": sum(((s.min_due or ZERO) for s in open_bills if s.paid_amount < (s.min_due or ZERO)), ZERO),
        "cards": len(cards), "unpaid": len(open_bills),
        "due_soon": sum(1 for s in open_bills if s.due_date and 0 <= (s.due_date - today).days <= 7),
        "overdue": sum(1 for s in open_bills if s.due_date and s.due_date < today),
        "period_total": period_total,
    }
    rows, page, pages, total = query_statements(request.args, period)
    last = SyncLog.query.order_by(SyncLog.id.desc()).first()
    from .. import scheduler
    return render_template(
        "dashboard.html", stats=stats, cards=cards, latest=latest, rows=rows, page=page, pages=pages,
        total=total, period=period, last_sync=last, next_sync=scheduler.next_run("gmail_sync"),
        review_count=Statement.query.filter_by(status="review").count(), labels=STATUS_LABEL,
        syncing=sync_service.is_running(), args=request.args)


# ---------------------------------------------------------------- sync
@bp.post("/sync/run")
def sync_run():
    import threading

    from flask import current_app

    if sync_service.is_running():
        flash("A sync is already running.", "warning")
    else:
        app = current_app._get_current_object()

        def job():
            with app.app_context():
                sync_service.run_sync("manual")

        threading.Thread(target=job, daemon=True).start()
        flash("Sync started. This page shows progress.", "info")
    return redirect(safe_next(request.form.get("next"), url_for("main.dashboard")))


@bp.get("/sync/status")
def sync_status():
    last = SyncLog.query.order_by(SyncLog.id.desc()).first()
    return jsonify(running=sync_service.is_running(), status=last.status if last else None,
                   message=last.message if last else "")


# ---------------------------------------------------------------- statements
@bp.route("/statements")
def history():
    rows, page, pages, total = query_statements(request.args)
    return render_template("statements.html", rows=rows, page=page, pages=pages, total=total, args=request.args,
                           banks=BankProfile.query.all(), cards=Card.query.all(), labels=STATUS_LABEL,
                           years=sorted({s.statement_date.year for s in Statement.query if s.statement_date}))


@bp.route("/statements/<int:sid>")
def detail(sid: int):
    st = db.get_or_404(Statement, sid)
    return render_template("statement_detail.html", st=st, banks=BankProfile.query.all(),
                           cards=Card.query.filter_by(active=True).all(), cats=categorizer.category_names(),
                           labels=STATUS_LABEL, today=date.today())


@bp.get("/statements/<int:sid>/pdf")
def pdf(sid: int):
    st = db.get_or_404(Statement, sid)
    path = Path(st.file_path)
    if not st.file_path or not path.is_file():
        abort(404)
    return send_file(path, mimetype="application/pdf", download_name=st.filename)


FIELDS_D = ["statement_date", "due_date", "period_start", "period_end"]
FIELDS_M = ["total_due", "min_due", "previous_balance", "payments_received", "purchases", "fees", "interest",
            "gst", "credit_limit", "available_limit"]


@bp.post("/statements/<int:sid>/edit")
def edit(sid: int):
    st = db.get_or_404(Statement, sid)
    changes = []
    for f in FIELDS_D:
        new = to_date(request.form.get(f))
        if new != getattr(st, f):
            changes.append(f)
            setattr(st, f, new)
    for f in FIELDS_M:
        new = to_decimal(request.form.get(f))
        if new != getattr(st, f):
            changes.append(f)
            setattr(st, f, new)
    if request.form.get("bank_id", type=int):
        st.bank_id = request.form.get("bank_id", type=int)
    st.card_id = request.form.get("card_id", type=int) or None
    st.manually_edited = True
    db.session.commit()
    audit("edit", st.id, "fields: " + ", ".join(changes))
    if request.form.get("action") == "approve":
        errs = statement_service.validate_for_approval(st)
        if errs:
            flash("Cannot approve yet: " + "; ".join(errs) + ".", "danger")
        else:
            st.status, st.review_reason = "imported", ""
            db.session.commit()
            audit("approve", st.id)
            flash("Statement approved and imported.", "success")
            return redirect(url_for("main.review"))
    else:
        flash("Changes saved.", "success")
    return redirect(url_for("main.detail", sid=sid))


@bp.post("/statements/<int:sid>/retry")
def retry(sid: int):
    st = db.get_or_404(Statement, sid)
    pw = request.form.get("password", "")
    out = statement_service.reprocess(
        st, bank_id=request.form.get("bank_id", type=int), card_id=request.form.get("card_id", type=int),
        extra_passwords=[pw] if pw else [])
    flash("Re-processed: imported." if out.result == "imported" else
          f"Re-processed, still needs review: {st.review_reason}", "success" if out.result == "imported" else "warning")
    return redirect(url_for("main.detail", sid=sid))


@bp.post("/statements/<int:sid>/delete")
def delete(sid: int):
    st = db.get_or_404(Statement, sid)
    detail_txt = f"{st.filename} total={st.total_due}"
    p = Path(st.file_path) if st.file_path else None
    db.session.delete(st)
    db.session.commit()
    if p and p.is_file() and not Statement.query.filter_by(file_path=str(p)).first():
        p.unlink()
    audit("delete", sid, detail_txt)
    flash("Statement deleted.", "success")
    return redirect(url_for("main.history"))


@bp.post("/statements/<int:sid>/pay")
def pay(sid: int):
    st = db.get_or_404(Statement, sid)
    amount = to_decimal(request.form.get("amount"))
    paid_on = to_date(request.form.get("paid_on")) or date.today()
    if amount is None or amount <= 0:
        flash("Enter a payment amount greater than zero.", "danger")
        return redirect(safe_next(request.form.get("next"), url_for("main.detail", sid=sid)))
    st.payments.append(Payment(paid_on=paid_on, amount=amount, reference=request.form.get("reference", "")[:100],
                               notes=request.form.get("notes", "")[:300]))
    st.scheduled = False
    db.session.commit()
    audit("payment", sid, f"amount={amount}")
    flash("Payment recorded.", "success")
    return redirect(safe_next(request.form.get("next"), url_for("main.detail", sid=sid)))


@bp.post("/statements/<int:sid>/unpay")
def unpay(sid: int):
    st = db.get_or_404(Statement, sid)
    for p in st.payments:
        p.voided = True
    st.scheduled = False
    db.session.commit()
    audit("unpay", sid)
    flash("Marked as unpaid. Payment history is kept (voided).", "success")
    return redirect(safe_next(request.form.get("next"), url_for("main.detail", sid=sid)))


@bp.post("/statements/<int:sid>/schedule")
def schedule(sid: int):
    st = db.get_or_404(Statement, sid)
    st.scheduled = not st.scheduled
    db.session.commit()
    flash("Payment scheduled." if st.scheduled else "Schedule cleared.", "success")
    return redirect(url_for("main.detail", sid=sid))


@bp.post("/transactions/<int:tid>/edit")
def txn_edit(tid: int):
    t = db.get_or_404(Transaction, tid)
    t.category = request.form.get("category", t.category)[:40]
    t.description = request.form.get("description", t.description)[:300]
    amt = to_decimal(request.form.get("amount"))
    if amt is not None and amt >= 0:
        t.amount = amt
    t.is_credit = request.form.get("is_credit") == "1"
    db.session.commit()
    audit("txn_edit", t.statement_id, f"txn={t.id}")
    return redirect(url_for("main.detail", sid=t.statement_id) + "#transactions")


# ---------------------------------------------------------------- review queue
@bp.route("/review")
def review():
    items = Statement.query.filter_by(status="review").order_by(Statement.id.desc()).all()
    return render_template("review.html", items=items)


# ---------------------------------------------------------------- reports
def _flt():
    return dict(year=request.args.get("year", type=int), month=request.args.get("month", type=int),
                bank_id=request.args.get("bank_id", type=int), card_id=request.args.get("card_id", type=int),
                category=request.args.get("category") or None)


@bp.route("/reports")
def reports_page():
    return render_template("reports.html", banks=BankProfile.query.all(), cards=Card.query.all(),
                           cats=categorizer.category_names(), args=request.args,
                           years=sorted({s.statement_date.year for s in Statement.query if s.statement_date}))


@bp.get("/reports/data")
def reports_data():
    return jsonify(reports.report_data(**_flt()))


@bp.get("/reports/export.csv")
def reports_csv():
    kind = request.args.get("kind", "transactions")
    body = reports.statements_csv(**_flt()) if kind == "statements" else reports.transactions_csv(**_flt())
    return Response(body, mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={kind}.csv"})


@bp.get("/reports/export.pdf")
def reports_pdf():
    return Response(reports.report_pdf(**_flt()), mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=credit-card-report.pdf"})


__all__ = ["bp", "Decimal"]
