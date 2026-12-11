from .base_parser import BaseParser


class IdfcParser(BaseParser):
    code = "idfc"
    bank_name = "IDFC FIRST Bank"
    identifiers = ("idfc first",)
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"]}
