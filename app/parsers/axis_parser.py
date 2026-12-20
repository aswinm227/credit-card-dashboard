"""Axis Bank credit card statements (e.g. ACE).

Layout notes (as extracted by pdfplumber):
  Header row under "Total Payment Due | Minimum Payment Due | Statement Period | Payment Due Date |
  Statement Generation Date":
        4,916.41 Dr 100.00 Dr 12/11/2026 - 10/12/2026 30/12/2026 10/12/2026
  Summary row (Previous Balance - Payments - Credits + Purchase + Cash Advance + Other Debit&Charges = Total):
        9,503.60 Dr 9,501.60 133.00 5,047.41 0.00 0.00 4,916.41 Dr
  Transactions: "DATE  DETAILS  MERCHANT CATEGORY  AMOUNT (Rs.)  CASHBACK EARNED"
        10/11/2026 GOOGLE PLAY,MUMBAI MISC STORE 2.00 Cr 0.00 Dr
  The *first* Dr/Cr amount is the transaction; the second pair is the cashback column.
"""
import re

from .base_parser import DATE_RE, BaseParser, ParseResult, parse_date
from .common import AMOUNT, MONEY, blank_result, dec, derive_charges, lines_of, make_txn, signed

_DRCR = r"(Dr|Cr|DR|CR)"
_TXN = re.compile(rf"^\s*{DATE_RE}\s+(.+?)\s+({MONEY})\s*{_DRCR}(?:\s+({MONEY})\s*{_DRCR})?\s*$")


class AxisParser(BaseParser):
    code = "axis"
    bank_name = "Axis Bank"
    identifiers = ("axis bank",)

    def parse(self, text: str) -> ParseResult:
        res = blank_result()
        f = res.fields
        ls = lines_of(text)
        text = "\n".join(ls)

        m = re.search(r"Total\s+Payment\s+Due\s+Minimum\s+Payment\s+Due\s+Statement\s+Period\s+Payment\s+Due\s+Date\s+"
                      rf"Statement\s+Generation\s+Date\s*\n\s*({MONEY})\s*{_DRCR}?\s+({MONEY})\s*{_DRCR}?\s+{DATE_RE}"
                      rf"\s*[-–]\s*{DATE_RE}\s+{DATE_RE}\s+{DATE_RE}", text, re.I)
        if m:
            f["total_due"], f["min_due"] = signed(m.group(1), m.group(2)), signed(m.group(3), m.group(4))
            f["period_start"], f["period_end"] = parse_date(m.group(5)), parse_date(m.group(6))
            f["due_date"], f["statement_date"] = parse_date(m.group(7)), parse_date(m.group(8))
        else:
            m = re.search(r"Total\s+Payment\s+Due[ \t:]*" + AMOUNT + rf"[ \t]*{_DRCR}?", text, re.I)
            f["total_due"] = signed(m.group(1), m.group(2)) if m else None
            m = re.search(r"Minimum\s+Payment\s+Due[ \t:]*" + AMOUNT + rf"[ \t]*{_DRCR}?", text, re.I)
            f["min_due"] = signed(m.group(1), m.group(2)) if m else None
            m = re.search(r"Payment\s+Due\s+Date[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            f["due_date"] = parse_date(m.group(1)) if m else None
            m = re.search(r"Statement\s+Generation\s+Date[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            f["statement_date"] = parse_date(m.group(1)) if m else None
            m = re.search(DATE_RE + r"\s*[-–]\s*" + DATE_RE, text)
            if m:
                f["period_start"], f["period_end"] = parse_date(m.group(1)), parse_date(m.group(2))

        other_debits = None
        # small print from the neighbouring column can sit between the header and the values
        m = re.search(r"Previous\s+Balance\s*-\s*Payments\s*-\s*Credits[^\n]*\n(?:[^\n]*\n){0,2}?[ \t]*"
                      rf"({MONEY})\s*{_DRCR}?\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})", text, re.I)
        if m:
            prev, pay, cred, purch, _cash, other_debits = (dec(m.group(i)) for i in (1, 3, 4, 5, 6, 7))
            f["previous_balance"] = prev if (m.group(2) or "").lower() != "cr" else -prev
            f["payments_received"] = pay + cred  # payments plus credits/cashback
            f["purchases"] = purch

        m = re.search(rf"(\d{{4,6}}[Xx*•]{{4,8}}(\d{{4}}))[ \t]+({MONEY})[ \t]+({MONEY})[ \t]+({MONEY})", text)
        if m:
            f["last4"] = m.group(2)
            f["credit_limit"], f["available_limit"] = dec(m.group(3)), dec(m.group(4))
        else:
            f["last4"] = self._last4(text)

        res.transactions = self._axis_transactions(ls)
        if res.transactions:
            charges = derive_charges(res.transactions)
            f["interest"], f["gst"], f["fees"] = charges["interest"], charges["gst"], charges["fees"]
            if other_debits is not None:  # "Other Debit & Charges" = fees + interest + taxes
                rest = other_debits - charges["interest"] - charges["gst"]
                f["fees"] = rest if rest >= 0 else charges["fees"]
        return self._score(res)

    @staticmethod
    def _axis_transactions(ls: list[str]) -> list:
        start = next((i for i, ln in enumerate(ls) if re.match(r"\s*DATE\s+TRANSACTION\s+DETAILS", ln, re.I)), None)
        if start is None:
            return []
        out = []
        for line in ls[start + 1:]:
            if re.search(r"End\s+of\s+Statement", line, re.I):
                break
            m = _TXN.match(line)
            if not m:
                continue
            d = parse_date(m.group(1))
            if d is None:
                continue
            out.append(make_txn(d, m.group(2), dec(m.group(3)), m.group(4).lower() == "cr"))
        return out
