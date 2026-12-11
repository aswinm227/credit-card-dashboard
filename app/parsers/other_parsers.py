from .base_parser import BaseParser


class HsbcParser(BaseParser):
    code = "hsbc"
    bank_name = "HSBC"
    identifiers = ("hsbc",)
    extra_labels = {"total_due": [r"total\s+amount\s+due", r"statement\s+balance"],
                    "min_due": [r"minimum\s+payment"]}


class IndusindParser(BaseParser):
    code = "indusind"
    bank_name = "IndusInd Bank"
    identifiers = ("indusind",)
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"]}


class RblParser(BaseParser):
    code = "rbl"
    bank_name = "RBL Bank"
    identifiers = ("rbl bank",)
    extra_labels = {"total_due": [r"total\s+amount\s+due"], "min_due": [r"minimum\s+amount\s+due"]}
