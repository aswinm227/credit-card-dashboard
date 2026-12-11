from .base_parser import BaseParser


class SbiParser(BaseParser):
    code = "sbi"
    bank_name = "SBI Card"
    identifiers = ("sbi card", "sbicard")
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"], "due_date": [r"payment\s+due\s+date"]}
