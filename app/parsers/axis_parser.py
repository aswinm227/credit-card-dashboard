from .base_parser import BaseParser


class AxisParser(BaseParser):
    code = "axis"
    bank_name = "Axis Bank"
    identifiers = ("axis bank",)
    extra_labels = {"total_due": [r"total\s+payment\s+due"], "min_due": [r"minimum\s+payment\s+due"]}
