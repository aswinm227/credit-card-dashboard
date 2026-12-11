from .base_parser import BaseParser


class AmexParser(BaseParser):
    code = "amex"
    bank_name = "American Express"
    identifiers = ("american express", "americanexpress")
    extra_labels = {"total_due": [r"new\s+balance", r"total\s+amount\s+due"], "min_due": [r"minimum\s+payment\s+due"], "statement_date": [r"closing\s+date", r"statement\s+date"]}
