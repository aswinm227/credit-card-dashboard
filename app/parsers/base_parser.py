"""Label-driven statement parser.

Each bank parser only supplies extra label patterns that are tried *before* the shared
defaults. Nothing is invented: a field that cannot be located stays None and lowers the
confidence score, which routes the statement to manual review.
"""
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
# Numeric (12/08/2026), "12 Aug 2026" / "12-Aug-26" / "12/Aug/2026", and "August 12, 2026".
DATE_RE = (r"(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}"
           rf"|\d{{1,2}}[\s\-/](?:{MONTHS})[a-z]*[\s\-/,]*\d{{2,4}}"
           rf"|(?:{MONTHS})[a-z]*\.?[ \t]+\d{{1,2}},?[ \t]+\d{{4}})")
NUM_RE = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
AMT_TAIL = rf"[ \t]*(?:Rs\.?|₹|INR|`)?[ \t]*{NUM_RE}[ \t]*(Cr|CR|cr)?\b"
GAP = r"[^\d\n]{0,40}?"
CREDIT_WORDS = re.compile(r"payment|thank you|refund|reversal|cashback|credit voucher|waiver", re.I)
MASKED_GROUPS = re.compile(r"(?:[\dXx*•]{4}[ \t-]+){2,3}(\d{4})\b")
MASKED_COMPACT = re.compile(r"\d{4,6}[Xx*•]{4,8}(\d{4})\b")

AMOUNT_FIELDS = {
    "total_due": [r"total\s+amount\s+due", r"total\s+dues?", r"total\s+payment\s+due",
                  r"total\s+amount\s+payable", r"amount\s+payable", r"net\s+outstanding"],
    "min_due": [r"minimum\s+(?:amount\s+|payment\s+)?due", r"min\.?\s*(?:amount\s+)?due"],
    "previous_balance": [r"previous\s+(?:statement\s+)?balance", r"opening\s+balance"],
    "payments_received": [r"payments?\s*(?:/|and)?\s*(?:credits?\s+)?received", r"total\s+payments?\s+(?:received|credits?)",
                          r"payments?\s*&\s*credits?"],
    "purchases": [r"purchases?\s*(?:/|and|&)?\s*(?:debits?|charges)?", r"total\s+purchases", r"new\s+purchases"],
    "fees": [r"(?:total\s+)?(?:fees?|charges)\s*(?:and|&)?\s*(?:other\s+)?(?:fees?|charges)?",
             r"late\s+payment\s+fee"],
    "interest": [r"(?:finance|interest)\s+charges?", r"interest\s+(?:charged|amount)"],
    "gst": [r"\bigst\b", r"\bgst\b"],
    "credit_limit": [r"(?<!available\s)credit\s+limit", r"total\s+credit\s+limit"],
    "available_limit": [r"available\s+credit\s+limit", r"available\s+credit"],
}
DATE_FIELDS = {
    "statement_date": [r"statement\s+(?:generation\s+)?date", r"closing\s+date", r"date\s+of\s+statement"],
    "due_date": [r"payment\s+due\s+date", r"due\s+date", r"pay\s+by"],
}
TABLE_LABELS = {
    "due_date": r"payment\s+due\s+date|due\s+date",
    "total_due": r"total\s+(?:amount\s+)?(?:payment\s+)?dues?|total\s+amount\s+payable",
    "min_due": r"minimum\s+(?:amount\s+|payment\s+)?due",
    "statement_date": r"statement\s+date",
    "credit_limit": r"(?<!available\s)credit\s+limit",
    "available_limit": r"available\s+credit\s+limit",
    "_ignore": r"available\s+cash\s+limit",
}
WEIGHTS = {"total_due": .35, "due_date": .25, "min_due": .15, "statement_date": .10,
           "last4": .10, "period": .05}


@dataclass
class ParseResult:
    fields: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    confidence: float = 0.0
    problems: list = field(default_factory=list)


def parse_amount(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def parse_date(s: str) -> date | None:
    s = re.sub(r"\s+", " ", s.strip().replace(",", " ")).strip()
    s = re.sub(r"(?i)sept", "Sep", s)
    s = s.replace(".", "") if re.match(r"(?i)[a-z]{3,9}\.", s) else s
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
                "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%d-%B-%Y", "%d %b %y", "%d-%b-%y",
                "%d/%b/%Y", "%d/%b/%y", "%d/%B/%Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


class BaseParser:
    code = "generic"
    bank_name = "Generic"
    identifiers: tuple = ()
    extra_labels: dict = {}  # field -> list of regex labels tried first

    def __init__(self, config: dict | None = None):
        self.config = config or {}

    def labels(self, name: str, defaults: dict) -> list:
        return (list(self.config.get(name, [])) + list(self.extra_labels.get(name, []))
                + defaults[name])

    # -- field extraction --------------------------------------------------
    def _amount(self, text: str, name: str):
        for label in self.labels(name, AMOUNT_FIELDS):
            m = re.search(label + GAP + AMT_TAIL, text, re.I)
            if m:
                val = parse_amount(m.group(1))
                if val is not None:
                    return -val if (m.group(2) or "").lower() == "cr" and name == "total_due" else val
        return None

    def _date(self, text: str, name: str):
        for label in self.labels(name, DATE_FIELDS):
            m = re.search(label + r"[^\d\n]{0,25}?" + DATE_RE, text, re.I)
            if m and (d := parse_date(m.group(1))):
                return d
        return None

    def _table(self, text: str) -> dict:
        """Header row followed by a values row, e.g. 'Due Date  Total Dues  Minimum Due'."""
        lines = [ln for ln in text.splitlines()]
        for i, ln in enumerate(lines):
            if re.search(r"\d", ln):
                continue
            hits = []
            for fname, pat in TABLE_LABELS.items():
                m = re.search(pat, ln, re.I)
                if m:
                    hits.append((m.start(), fname))
            if len(hits) < 2:
                continue
            nxt = next((x for x in lines[i + 1:i + 3] if x.strip()), "")
            tokens = re.findall(rf"{DATE_RE}|{NUM_RE}", nxt)
            tokens = [a or b for a, b in tokens] if tokens and isinstance(tokens[0], tuple) else tokens
            hits.sort()
            if len(tokens) < len(hits):
                continue
            out = {}
            for (_, fname), tok in zip(hits, tokens, strict=False):
                if fname == "_ignore":
                    continue
                out[fname] = parse_date(tok) if "date" in fname else parse_amount(tok)
            return out
        return {}

    def _period(self, text: str):
        m = re.search(r"(?:statement|billing)\s+period[^\d\n]{0,15}" + DATE_RE +
                      r"\s*(?:to|-|–|till)\s*" + DATE_RE, text, re.I)
        if m:
            return parse_date(m.group(1)), parse_date(m.group(2))
        return None, None

    def _last4(self, text: str):
        for m in MASKED_GROUPS.finditer(text):
            if re.search(r"[Xx*•]", m.group(0)):
                return m.group(1)
        m = MASKED_COMPACT.search(text)
        return m.group(1) if m else None

    # -- transactions ------------------------------------------------------
    def _transactions(self, text: str) -> list:
        out = []
        pat = re.compile(rf"^\s*{DATE_RE}\s+(.+?)\s+{NUM_RE}\s*(Cr|CR|cr|Dr|DR|dr)?\s*$")
        for line in text.splitlines():
            m = pat.match(line)
            if not m:
                continue
            d, desc, amt, sfx = parse_date(m.group(1)), m.group(2).strip(), parse_amount(m.group(3)), m.group(4)
            if d is None or amt is None or not re.search(r"[A-Za-z]", desc):
                continue
            is_credit = (sfx or "").lower() == "cr" or (not sfx and bool(CREDIT_WORDS.search(desc)))
            emi = re.search(r"\bEMI\b[^\n]*", desc, re.I)
            out.append({"txn_date": d, "description": desc[:300], "amount": amt,
                        "is_credit": is_credit, "currency": "INR",
                        "emi_info": emi.group(0)[:100] if emi else ""})
        return out

    # -- main --------------------------------------------------------------
    def parse(self, text: str) -> ParseResult:
        res = ParseResult()
        f = res.fields
        dated = re.compile(rf"^\s*{DATE_RE}\s+\S")
        summary = "\n".join(ln for ln in text.splitlines()
                            if not (dated.match(ln) and re.search(r"[A-Za-z]{3}", ln)))
        table = self._table(text)
        text_all, text = text, summary
        for name in AMOUNT_FIELDS:
            f[name] = self._amount(text, name)
            if f[name] is None and name in table:
                f[name] = table[name]
        for name in DATE_FIELDS:
            f[name] = self._date(text, name)
            if f[name] is None and name in table:
                f[name] = table[name]
        f["period_start"], f["period_end"] = self._period(text)
        f["last4"] = self._last4(text)
        res.transactions = self._transactions(text_all)

        return self._score(res)

    def _score(self, res: "ParseResult") -> "ParseResult":
        f = res.fields
        score = 0.0
        for key, w in WEIGHTS.items():
            ok = (f["period_start"] is not None) if key == "period" else (f.get(key) is not None)
            score += w if ok else 0
        res.confidence = round(score, 2)
        if f["total_due"] is None:
            res.problems.append("Amount not detected")
        if f["due_date"] is None and (f["total_due"] is None or f["total_due"] > 0):
            res.problems.append("Due date not detected")
        if f["min_due"] is not None and f["total_due"] is not None and f["min_due"] > f["total_due"] > 0:
            res.problems.append("Minimum due exceeds total due")
        if res.confidence < 0.5 and not res.problems:
            res.problems.append("Low extraction confidence")
        return res


def txn_fingerprint(t: dict, occurrence: int) -> str:
    raw = f"{t['txn_date']}|{t['amount']}|{t['description']}|{t['is_credit']}|{occurrence}"
    return hashlib.sha1(raw.encode()).hexdigest()
