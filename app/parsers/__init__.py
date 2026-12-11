from .amex_parser import AmexParser
from .axis_parser import AxisParser
from .base_parser import BaseParser, ParseResult
from .generic_parser import GenericParser
from .hdfc_parser import HdfcParser
from .icici_parser import IciciParser
from .idfc_parser import IdfcParser
from .kotak_parser import KotakParser
from .other_parsers import HsbcParser, IndusindParser, RblParser
from .sbi_parser import SbiParser

PARSERS = {
    p.code: p
    for p in (HdfcParser, IciciParser, SbiParser, AxisParser, KotakParser, IdfcParser,
              AmexParser, HsbcParser, IndusindParser, RblParser, GenericParser)
}


def get_parser(code: str):
    return PARSERS.get(code, GenericParser)


def detect_parser(text: str):
    """Pick the parser whose bank identifiers appear in the text."""
    low = text.lower()
    for cls in PARSERS.values():
        if cls.code != "generic" and any(i in low for i in cls.identifiers):
            return cls
    return GenericParser


__all__ = ["PARSERS", "get_parser", "detect_parser", "BaseParser", "ParseResult"]
