from .base_parser import BaseParser


class KotakParser(BaseParser):
    code = "kotak"
    bank_name = "Kotak Mahindra Bank"
    identifiers = ("kotak mahindra", "kotak bank")
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"]}
