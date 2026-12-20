"""ICICI Bank credit card statements (e.g. Amazon Pay ICICI).

Layout notes (as extracted by pdfplumber):
  STATEMENT DATE / PAYMENT DUE DATE   label line, value on the next line ("August 12, 2026")
  Total Amount due / Minimum Amount due  label line, value on the next line (`0.00)
  Previous Balance | Purchases / Charges | Cash Advances | Payments / Credits   four values below
  Credit Limit | Available Credit | Cash Limit | Available Cash                 four values below
  Transactions: "27/07/2026 13858377114 BBPS Payment received 0 441.24 CR"
                 date, serial no., description, reward points, amount [CR]
"""
import re

from .base_parser import DATE_RE, BaseParser, ParseResult, parse_date
from .common import AMOUNT, CUR, MONEY, blank_result, dec, derive_charges, lines_of, make_txn

_TXN = re.compile(
    rf"^\s*{DATE_RE}\s+(\d{{8,}})\s+(.+?)\s+(-?\d+)\s+(?:#\s*)?({MONEY})\s*(CR|Cr|cr)?\s*(?:#|I)?\s*$")


class IciciParser(BaseParser):
    code = "icici"
    bank_name = "ICICI Bank"
    identifiers = ("icici bank", "icicibank")

    def parse(self, text: str) -> ParseResult:
        res = blank_result()
        f = res.fields
        ls = lines_of(text)
        text = "\n".join(ls)

        def date_after(label: str):
            m = re.search(label + r"[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            return parse_date(m.group(1)) if m else None

        f["statement_date"] = date_after(r"statement\s+date")
        f["due_date"] = date_after(r"payment\s+due\s+date")

        m = re.search(r"total\s+amount\s+due[ \t:]*\n?[ \t]*" + AMOUNT, text, re.I)
        f["total_due"] = dec(m.group(1)) if m else None
        m = re.search(r"minimum\s+amount\s+due(?:[ \t]+credit[ \t]+summary)?[ \t:]*\n?[ \t]*" + AMOUNT, text, re.I)
        f["min_due"] = dec(m.group(1)) if m else None

        m = re.search(r"Previous\s+Balance\s+Purchases\s*/\s*Charges\s+Cash\s+Advances\s+Payments\s*/\s*Credits"
                      rf"\s+{CUR}({MONEY})\s+{CUR}({MONEY})\s+{CUR}({MONEY})\s+{CUR}({MONEY})", text, re.I)
        if m:
            f["previous_balance"], f["purchases"], _cash, f["payments_received"] = (dec(x) for x in m.groups())

        m = re.search(r"Credit\s+Limit\s*\(Including\s+cash\)\s+Available\s+Credit[^\n]*\n((?:[^\n]*\n){0,2})", text, re.I)
        if m:
            vals = re.findall(r"[`₹]\s*(" + MONEY + ")", m.group(0))
            if len(vals) >= 2:
                f["credit_limit"], f["available_limit"] = dec(vals[0]), dec(vals[1])

        m = re.search(r"statement\s+period[^\d\n]{0,15}" + DATE_RE + r"\s*(?:to|-|–)\s*" + DATE_RE, text, re.I)
        if m:
            f["period_start"], f["period_end"] = parse_date(m.group(1)), parse_date(m.group(2))
        f["last4"] = self._last4(text)

        res.transactions = self._icici_transactions(ls)
        for k, v in (derive_charges(res.transactions) if res.transactions else {}).items():
            f[k] = v
        return self._score(res)

    @staticmethod
    def _icici_transactions(ls: list[str]) -> list:
        out = []
        for line in ls:
            m = _TXN.match(line)
            if not m:
                continue
            d = parse_date(m.group(1))
            if d is None:
                continue
            out.append(make_txn(d, m.group(3), dec(m.group(5)), bool(m.group(6))))
        return out
