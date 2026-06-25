"""
Registro de parsers. Para agregar un banco nuevo:
  1. crear parsers/<banco>.py con una clase que herede de BankParser
  2. importarla aqui y agregarla a la lista correspondiente

El orden importa: se usa el primer parser cuyo detect() devuelva True.

PDF   -> parser.parse(pdf, source_file)
Excel -> parser.parse_excel(path, source_file)  (BofaParser)
"""
from .galicia import GaliciaParser
from .hsbc import HsbcParser
from .scotia import ScotiaParser
from .citibank import CitibankParser
from .bofa import BofaParser
from .bofa_pdf import BofaPdfParser
from .cashpro import CashProParser
from .citi_colombia import CitiColombiaParser

# parsers de PDF (detect(filename, first_page_text))
PDF_PARSERS = [
    GaliciaParser(),
    HsbcParser(),
    ScotiaParser(),
    CitibankParser(),
    BofaPdfParser(),
]

# parsers de Excel (detect(filename, head_text))
# El orden importa: los mas especificos primero.
EXCEL_PARSERS = [
    CashProParser(),
    CitiColombiaParser(),
    BofaParser(),
]

PARSERS = PDF_PARSERS + EXCEL_PARSERS


def get_parser(filename: str, first_page_text: str):
    """Primer parser de PDF que reconoce el archivo, o None."""
    for p in PDF_PARSERS:
        try:
            if p.detect(filename, first_page_text):
                return p
        except Exception:
            continue
    return None


def get_excel_parser(filename: str, head_text: str = ""):
    """Primer parser de Excel que reconoce el archivo por nombre o contenido."""
    for p in EXCEL_PARSERS:
        try:
            if p.detect(filename, head_text):
                return p
        except Exception:
            continue
    return None
