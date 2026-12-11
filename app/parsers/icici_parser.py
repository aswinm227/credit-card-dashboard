from .base_parser import BaseParser


class IciciParser(BaseParser):
    code = "icici"
    bank_name = "ICICI Bank"
    identifiers = ("icici bank",)
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"], "statement_date": [r"statement\s+date"]}
