"""Helpers shared by the bank-specific parsers (ICICI, IDFC FIRST, SBI Card, Axis)."""
import re
from decimal import Decimal

from .base_parser import DATE_RE, ParseResult, parse_amount, parse_date

# An amount that always has two decimals, e.g. 301.00, 5,271.23 or 1,14,000.00 (Indian grouping).
# Requiring the decimals keeps card numbers, reference numbers and reward points from matching.
MONEY = r"(?<![\d,])(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}(?!\d)"
# Optional currency marker in front of an amount. Banks print the rupee sign as a backtick, a rupee
# glyph, "Rs." or, for some embedded fonts, a plain letter "r" glued to the digits.
CUR = r"(?:[`₹]|Rs\.?|INR|r(?=\d))?[ \t]*"
AMOUNT = rf"{CUR}({MONEY})"

CHARGE_FIELDS = ("interest", "fees", "gst")
ALL_FIELDS = ("total_due", "min_due", "previous_balance", "payments_received", "purchases", "fees",
              "interest", "gst", "credit_limit", "available_limit", "statement_date", "due_date",
              "period_start", "period_end", "last4")

_GST_RE = re.compile(r"\b[ICS]GST\b|\bGST\b", re.I)
_INTEREST_RE = re.compile(r"\binterest\b|finance\s+charge", re.I)
_FEE_RE = re.compile(r"\bfee\b|\bfees\b", re.I)
_REVERSAL_RE = re.compile(r"reversal|waiver|waived|refund", re.I)
_EMI_RE = re.compile(r"(Amortization[^\n]*|\bEMI\b[^\n]*)", re.I)


def dec(s: str) -> Decimal:
    return parse_amount(s)  # type: ignore[return-value]


def signed(value: str, suffix: str | None) -> Decimal:
    """A due amount followed by Dr/DR (money owed) or Cr/CR (credit balance, shown negative)."""
    v = dec(value)
    return -v if (suffix or "").lower() == "cr" else v


def blank_result() -> ParseResult:
    res = ParseResult()
    res.fields = dict.fromkeys(ALL_FIELDS)
    return res


def first_date(s: str):
    m = re.search(DATE_RE, s)
    return parse_date(m.group(1)) if m else None


def lines_of(text: str) -> list[str]:
    return [ln.replace("\xa0", " ").rstrip() for ln in text.replace("\r", "").splitlines()]


def money_after(lines: list[str], label: str, window: int = 4, start: int = 0):
    """First two-decimal amount found on the label's line (after the label) or the next lines."""
    pat = re.compile(label, re.I)
    for i in range(start, len(lines)):
        m = pat.search(lines[i])
        if not m:
            continue
        chunk = [lines[i][m.end():]] + lines[i + 1:i + window]
        for part in chunk:
            hit = re.search(MONEY, part)
            if hit:
                return dec(hit.group(0)), i
    return None, -1


def emi_info(desc: str) -> str:
    m = _EMI_RE.search(desc)
    return m.group(1).strip()[:100] if m else ""


def make_txn(date_, desc: str, amount: Decimal, is_credit: bool) -> dict:
    desc = re.sub(r"\s+", " ", desc).strip()
    return {"txn_date": date_, "description": desc[:300], "amount": amount, "is_credit": is_credit,
            "currency": "INR", "emi_info": emi_info(desc)}


def derive_charges(txns: list) -> dict:
    """Interest, fees and GST are not summarised separately by most banks; they appear as
    ordinary debit rows. Sum the ones that are clearly identifiable by description."""
    out = {"interest": Decimal("0.00"), "fees": Decimal("0.00"), "gst": Decimal("0.00")}
    for t in txns:
        if t["is_credit"] or _REVERSAL_RE.search(t["description"]):
            continue
        d = t["description"]
        if _GST_RE.search(d):
            out["gst"] += t["amount"]
        elif _INTEREST_RE.search(d):
            out["interest"] += t["amount"]
        elif _FEE_RE.search(d):
            out["fees"] += t["amount"]
    return out
