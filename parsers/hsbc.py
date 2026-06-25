"""
Parser para extractos HSBC (formato "Report date / Report date range", en ingles).

Estructura observada:
  - Encabezado por seccion: "HSBC ARG - MXN" (etiqueta de cuenta/moneda)
  - Columnas con posiciones X fijas:
      Account Location (~22) | Account number (~82) | Value date (~181)
      | Account currency (~255) | Transaction amount (~315-420, alineado dcha)
      | Transaction narrative (~427) | Current available balance (~551)
      | Available balance end of day (~662)
  - Solo las filas con "Value date" son movimientos reales; las filas sin
    fecha son saldos de apertura/relleno y se ignoran.
  - El monto lleva su propio signo (negativo = debito, positivo = credito).
  - La narrativa puede continuar en la linea siguiente.
  - PDF de texto nativo, multi-pagina.
"""
from __future__ import annotations
import re
from collections import defaultdict
from .base import BankParser, Transaction

DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
# limites de columna en X (puntos PDF), calibrados al layout HSBC
COL_VALUE_DATE = (170, 240)
COL_CURRENCY = (240, 300)
COL_AMOUNT = (300, 425)
COL_NARRATIVE = (425, 545)
COL_ACCOUNT = (75, 170)


def _amount_to_float(raw: str):
    s = raw.replace(",", "").strip()
    neg = s.startswith("-")
    s = s.lstrip("+-")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


class HsbcParser(BankParser):
    bank_code = "HSBC"

    def detect(self, filename: str, first_page_text: str) -> bool:
        if "HSBC" in filename.upper():
            return True
        return "HSBC" in first_page_text and "Report date" in first_page_text

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        transactions: list[Transaction] = []
        section_label = ""   # p.ej. "HSBC ARG - MXN"

        for page_index, page in enumerate(pdf.pages):
            words = page.extract_words()
            rows = defaultdict(list)
            for w in words:
                rows[round(w["top"])].append(w)

            current: Transaction | None = None
            for top in sorted(rows.keys()):
                rw = sorted(rows[top], key=lambda x: x["x0"])
                line = " ".join(w["text"] for w in rw)
                bottom = max(w["bottom"] for w in rw)

                # detectar etiqueta de seccion (cuenta/moneda)
                if line.startswith("HSBC") and "-" in line:
                    section_label = line.strip()
                    continue
                # ignorar encabezados
                if any(h in line for h in ("Report date", "Account Location",
                                           "Account number", "Page ", "formatted)",
                                           "currency", "Value")):
                    continue

                # extraer celdas por columna usando X
                def cell(rng):
                    lo, hi = rng
                    toks = [w["text"] for w in rw if lo <= w["x0"] < hi]
                    return " ".join(toks).strip()

                value_date = cell(COL_VALUE_DATE)
                if DATE_RE.match(value_date):
                    # cerrar anterior
                    if current is not None:
                        current.compute_hash()
                        transactions.append(current)

                    account = cell(COL_ACCOUNT)
                    currency = cell(COL_CURRENCY) or self._currency_from_label(section_label)
                    amount_raw = cell(COL_AMOUNT)
                    narrative = cell(COL_NARRATIVE)
                    amt = _amount_to_float(amount_raw)
                    debit = credit = None
                    if amt is not None:
                        if amt < 0:
                            debit = -amt
                        else:
                            credit = amt
                    d, m, y = value_date.split("/")
                    current = Transaction(
                        bank=self.bank_code,
                        account=account,
                        currency=currency,
                        date=f"{y}-{m}-{d}",
                        description=narrative,
                        debit=debit,
                        credit=credit,
                        balance=None,
                        source_file=source_file,
                        page=page_index,
                        bbox_top=float(top),
                        bbox_bottom=float(bottom),
                    )
                else:
                    # continuacion de narrativa (sin value date)
                    if current is not None:
                        cont = cell(COL_NARRATIVE)
                        if cont:
                            current.description = (current.description + " " + cont).strip()
                            current.bbox_bottom = max(current.bbox_bottom, bottom)

            if current is not None:
                current.compute_hash()
                transactions.append(current)

        return transactions

    @staticmethod
    def _currency_from_label(label: str) -> str:
        # "HSBC ARG - MXN" -> MXN
        parts = label.split("-")
        if len(parts) >= 2:
            return parts[-1].strip()
        return ""
