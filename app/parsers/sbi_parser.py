"""SBI Card statements.

Layout notes (as extracted by pdfplumber; the page is two columns so lines interleave):
  *Total Amount Due ( ` )         value on the following line
  **Minimum Amount Due( ` )       value sits on a later line, after "STMT No." / "CKYC No." text
  Credit Limit ... Statement Date          1,14,000.00 34,000.00 08 Dec 2026
  Available Credit Limit ... Payment Due Date   88,971.30 34,000.00 28 Dec 2026
  ACCOUNT SUMMARY row of five values: previous balance, payments & credits, purchases & other debits,
                                       fee/taxes/interest, total outstanding
  Card number is masked down to the last two digits ("XXXX XXXX XXXX XX67").
  Transactions: "22 Nov 26 GOOGLEPLAY MUMBAI MAH 2.00 D" - suffix D=debit, C=credit, M=monthly instalment,
  T=temporary credit; GST rows ("IGST DB @ 18.00% 56.63 D") carry no date of their own.
"""
import re

from .base_parser import DATE_RE, BaseParser, ParseResult, parse_date
from .common import MONEY, blank_result, dec, derive_charges, lines_of, make_txn, money_after

_TXN = re.compile(rf"^\s*{DATE_RE}\s+(.+?)\s+({MONEY})\s*(D|C|M|T|EN|FP|EMD|BT)?\s*$")
_TAX_ROW = re.compile(rf"^\s*((?:[ICS]GST)\b.*?)\s+({MONEY})\s*(D|C)?\s*$", re.I)
_CREDIT_FLAGS = {"C", "T"}


class SbiParser(BaseParser):
    code = "sbi"
    bank_name = "SBI Card"
    identifiers = ("sbi card", "sbicard")

    def parse(self, text: str) -> ParseResult:
        res = blank_result()
        f = res.fields
        ls = lines_of(text)
        text = "\n".join(ls)
        summary_end = next((i for i, ln in enumerate(ls) if re.search(r"ACCOUNT\s+SUMMARY", ln)), len(ls))
        head = ls[:summary_end]

        f["total_due"], _ = money_after(head, r"Total\s+Amount\s+Due\s*\(", window=4)
        f["min_due"], _ = money_after(head, r"Minimum\s+Amount\s+Due\s*\(", window=5)

        m = re.search(rf"Credit\s+Limit[^\n]*Statement\s+Date\s*\n\s*({MONEY})\s+({MONEY})\s+{DATE_RE}", text, re.I)
        if m:
            f["credit_limit"], f["statement_date"] = dec(m.group(1)), parse_date(m.group(3))
        m = re.search(rf"Available\s+Credit\s+Limit[^\n]*Payment\s+Due\s+Date\s*\n\s*({MONEY})\s+({MONEY})\s+{DATE_RE}",
                      text, re.I)
        if m:
            f["available_limit"], f["due_date"] = dec(m.group(1)), parse_date(m.group(3))
        if f["statement_date"] is None:
            m = re.search(r"Statement\s+Date[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            f["statement_date"] = parse_date(m.group(1)) if m else None
        if f["due_date"] is None:
            m = re.search(r"Payment\s+Due\s+Date[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            f["due_date"] = parse_date(m.group(1)) if m else None

        fee_taxes_interest = None
        for ln in ls[summary_end:summary_end + 12]:
            m = re.match(rf"^\s*({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s*$", ln)
            if m:
                f["previous_balance"], f["payments_received"], f["purchases"] = (dec(m.group(i)) for i in (1, 2, 3))
                fee_taxes_interest = dec(m.group(4))
                break

        m = re.search(r"statement\s+period[^\d\n]{0,15}" + DATE_RE + r"\s*(?:to|-|–)\s*" + DATE_RE, text, re.I)
        if m:
            f["period_start"], f["period_end"] = parse_date(m.group(1)), parse_date(m.group(2))

        # SBI masks the number to its last two digits; the pipeline matches those against the card.
        m = re.search(r"Credit\s+Card\s+Number[\s:]*(?:[Xx*•]{2,4}\s*){2,4}(\d{2,4})\b", text, re.I)
        f["last4"] = m.group(1) if m else None

        res.transactions = self._sbi_transactions(ls)
        if res.transactions:
            charges = derive_charges(res.transactions)
            f["interest"], f["gst"] = charges["interest"], charges["gst"]
            f["fees"] = charges["fees"]
            if fee_taxes_interest is not None:  # the statement total covers fees + taxes + interest
                rest = fee_taxes_interest - charges["interest"] - charges["gst"]
                f["fees"] = rest if rest >= 0 else charges["fees"]
        return self._score(res)

    @staticmethod
    def _sbi_transactions(ls: list[str]) -> list:
        start = next((i for i, ln in enumerate(ls) if re.match(r"\s*Date\s+Transaction\s+Details", ln, re.I)), None)
        if start is None:
            return []
        out, last_date = [], None
        for line in ls[start + 1:]:
            if re.match(r"\s*(?:Transactions\s+highlighted|Important\s+Messages)", line, re.I):
                break
            m = _TXN.match(line)
            if m:
                d = parse_date(m.group(1))
                if d is None:
                    continue
                last_date = d
                flag = (m.group(4) or "D").upper()
                out.append(make_txn(d, m.group(2), dec(m.group(3)), flag in _CREDIT_FLAGS))
                continue
            m = _TAX_ROW.match(line)
            if m and last_date is not None:
                out.append(make_txn(last_date, m.group(1), dec(m.group(2)), (m.group(3) or "D").upper() == "C"))
        return out
