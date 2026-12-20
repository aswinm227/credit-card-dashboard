"""IDFC FIRST Bank credit card statements.

Layout notes (as extracted by pdfplumber):
  * The rupee sign is drawn with a symbol font and extracts as a plain letter: "r5,668.14 DR".
  * Summary row under the labels "Total Amount Due | Minimum Amount Due | Payment Due Date | Statement Period":
        r5,668.14 DR r5,361.00 DR 27/Dec/2026 13/Nov/2026 - 12/Dec/2026
  * Transactions: "11 Nov 26 70.27 DR". The description is on the line *above* the date for
    EMI rows ("AMAZON - Interest Amount"), optionally continued below ("Amortization - <12/12>");
    other rows carry it inline ("29 Nov 26 EXAMPLE STORE 314.00 DR").
"""
import re

from .base_parser import DATE_RE, BaseParser, ParseResult, parse_date
from .common import AMOUNT, CUR, MONEY, blank_result, dec, derive_charges, emi_info, lines_of, make_txn, signed

_TXN = re.compile(rf"^\s*{DATE_RE}[ \t]*(.*?)[ \t]*{CUR}({MONEY})[ \t]*(DR|CR|Dr|Cr)\s*$")
_SECTION = re.compile(r"^(?:Transaction\b|Date\s+Eligibility|Card\s+Number|Purchases,|Payments\s*&|Payments\s+and)", re.I)
_PAGE_HEADER = re.compile(rf"^(?:Credit\s+Card\s+Statement|{DATE_RE}\s*[-–]\s*{DATE_RE})\s*$", re.I)
_END = re.compile(r"^(?:Share\s+your\s+credit\s+limit|IMPORTANT\s+INFORMATION|Discover\s+This)", re.I)


class IdfcParser(BaseParser):
    code = "idfc"
    bank_name = "IDFC FIRST Bank"
    identifiers = ("idfc first",)

    def parse(self, text: str) -> ParseResult:
        res = blank_result()
        f = res.fields
        ls = lines_of(text)
        text = "\n".join(ls)

        m = re.search(r"Total\s+Amount\s+Due\s+Minimum\s+Amount\s+Due\s+Payment\s+Due\s+Date\s+Statement\s+Period\s+"
                      rf"{AMOUNT}[ \t]*(DR|CR|Dr|Cr)?[ \t]+{AMOUNT}[ \t]*(DR|CR|Dr|Cr)?[ \t]+{DATE_RE}[ \t]+"
                      rf"{DATE_RE}[ \t]*[-–][ \t]*{DATE_RE}", text, re.I)
        if m:
            f["total_due"], f["min_due"] = signed(m.group(1), m.group(2)), signed(m.group(3), m.group(4))
            f["due_date"] = parse_date(m.group(5))
            f["period_start"], f["period_end"] = parse_date(m.group(6)), parse_date(m.group(7))
        else:  # label and value side by side, or a slightly different summary layout
            m = re.search(r"Total\s+Amount\s+Due[ \t:=]*" + AMOUNT + r"[ \t]*(DR|CR|Dr|Cr)?", text, re.I)
            f["total_due"] = signed(m.group(1), m.group(2)) if m else None
            m = re.search(r"Minimum\s+Amount\s+Due[ \t:=]*" + AMOUNT + r"[ \t]*(DR|CR|Dr|Cr)?", text, re.I)
            f["min_due"] = signed(m.group(1), m.group(2)) if m else None
            m = re.search(r"Payment\s+Due\s+Date[ \t:]*\n?[ \t]*" + DATE_RE, text, re.I)
            f["due_date"] = parse_date(m.group(1)) if m else None
            m = re.search(DATE_RE + r"[ \t]*[-–][ \t]*" + DATE_RE, text)
            if m:
                f["period_start"], f["period_end"] = parse_date(m.group(1)), parse_date(m.group(2))

        m = re.search(r"Statement\s+Date:?[^\n]*\n[ \t]*" + DATE_RE, text, re.I)
        f["statement_date"] = parse_date(m.group(1)) if m else f["period_end"]

        # Reward-point rows also say "Opening Balance", so require the rupee marker (the letter r).
        for key, label in (("previous_balance", r"Opening\s+Balance"), ("purchases", r"Purchases\s*\+"),
                           ("payments_received", r"Payments\s*&\s*Refunds\s*-")):
            m = re.search(label + r"[ \t]*[r₹`]\s*(" + MONEY + ")", text)
            f[key] = dec(m.group(1)) if m else None

        m = re.search(r"Card\s+Number:\s*[Xx*]{2,}[ \t]*(\d{4})\b", text) or \
            re.search(r"\([^()\n]*?\b[Xx]{2,4}(\d{4})\)", text)
        f["last4"] = m.group(1) if m else None

        res.transactions = self._idfc_transactions(ls)
        for k, v in (derive_charges(res.transactions) if res.transactions else {}).items():
            f[k] = v
        return self._score(res)

    @staticmethod
    def _idfc_transactions(ls: list[str]) -> list:
        start = next((i for i, ln in enumerate(ls) if re.match(r"\s*YOUR\s+TRANSACTIONS", ln, re.I)), None)
        if start is None:
            return []
        out, pending, open_tail = [], "", None
        for line in ls[start + 1:]:
            s = line.strip()
            if not s or _PAGE_HEADER.match(s):
                continue
            if _END.match(s):
                break
            m = _TXN.match(line)
            if m:
                d = parse_date(m.group(1))
                inline = m.group(2).strip()
                desc = inline or pending
                if d is None or not desc:
                    pending = ""
                    continue
                t = make_txn(d, desc, dec(m.group(3)), m.group(4).lower() == "cr")
                out.append(t)
                open_tail = t if not inline else None
                pending = ""
                continue
            if _SECTION.match(s):
                pending, open_tail = "", None
                continue
            if open_tail is not None and re.match(r"Amortization", s, re.I):
                open_tail["description"] = (open_tail["description"] + " " + s)[:300]
                open_tail["emi_info"] = emi_info(s)
                open_tail = None
                continue
            pending = s
        return out
