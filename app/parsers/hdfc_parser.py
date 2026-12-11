from .base_parser import BaseParser


class HdfcParser(BaseParser):
    code = "hdfc"
    bank_name = "HDFC Bank"
    identifiers = ("hdfc bank",)
    extra_labels = {"total_due": [r"total\s+dues"], "min_due": [r"minimum\s+amount\s+due"]}
