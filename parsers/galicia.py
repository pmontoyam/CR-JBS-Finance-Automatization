"""
Parser para extractos de Banco Galicia (Argentina) - "Office Banking".

Estructura observada:
  - Encabezado: "Movimientos de CC $ <cuenta>"  y  "CBU: <cbu>"
  - Columnas: Fecha | Descripcion | Debitos | Creditos | Saldos
  - Cada movimiento: fila que inicia con fecha dd/mm/yyyy, monto con signo
    (+ credito / - debito) y saldo. Lineas siguientes sin fecha = continuacion
    de la descripcion (contraparte, CUIT, etc.).
  - PDF de texto nativo (no escaneado) -> extraccion por coordenadas confiable.
"""
from __future__ import annotations
import re
from collections import defaultdict
from .base import BankParser, Transaction, parse_amount_es

DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")
ACCOUNT_RE = re.compile(r"Movimientos de\s+(\w+)\s+\$?\s*([\d\-]+\s*[\d\-]*)")
# monto con signo: busca "+ $ 1.234,56" o "- $ 1.234,56"
SIGNED_AMOUNT_RE = re.compile(r"([+\-])\s*\$\s*([\d\.,]+)")


class GaliciaParser(BankParser):
    bank_code = "GALICIA"

    def detect(self, filename: str, first_page_text: str) -> bool:
        fn = filename.upper()
        if "GALICIA" in fn:
            return True
        return "Office Banking" in first_page_text and "CBU" in first_page_text

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        transactions: list[Transaction] = []
        account = self._detect_account(pdf)
        currency = "ARS"  # Galicia ARG opera en pesos; ajustable si aparece USD

        for page_index, page in enumerate(pdf.pages):
            words = page.extract_words()
            # agrupar palabras por fila (coordenada vertical 'top' redondeada)
            rows = defaultdict(list)
            for w in words:
                rows[round(w["top"])].append(w)

            sorted_tops = sorted(rows.keys())
            current: Transaction | None = None

            for top in sorted_tops:
                row_words = sorted(rows[top], key=lambda x: x["x0"])
                line = " ".join(w["text"] for w in row_words)
                bottom = max(w["bottom"] for w in row_words)

                m = DATE_RE.match(line)
                if m:
                    # nueva transaccion: cerrar la anterior
                    if current is not None:
                        current.compute_hash()
                        transactions.append(current)

                    day, month, year = m.group(1), m.group(2), m.group(3)
                    iso_date = f"{year}-{month}-{day}"

                    debit = credit = None
                    sm = SIGNED_AMOUNT_RE.search(line)
                    balance = None
                    # el ultimo monto sin signo de la linea es el saldo
                    amounts = re.findall(r"\$\s*([\d\.,]+)", line)
                    if amounts:
                        balance = parse_amount_es(amounts[-1])
                    if sm:
                        sign, val = sm.group(1), sm.group(2)
                        amt = parse_amount_es(val)
                        if sign == "+":
                            credit = amt
                        else:
                            debit = amt

                    # descripcion = texto entre la fecha y el primer monto
                    desc = line[m.end():].strip()
                    desc = SIGNED_AMOUNT_RE.split(desc)[0].strip()
                    desc = re.sub(r"\$\s*[\d\.,]+.*$", "", desc).strip()

                    current = Transaction(
                        bank=self.bank_code,
                        account=account,
                        currency=currency,
                        date=iso_date,
                        description=desc,
                        debit=debit,
                        credit=credit,
                        balance=balance,
                        source_file=source_file,
                        page=page_index,
                        bbox_top=float(top),
                        bbox_bottom=float(bottom),
                    )
                else:
                    # linea de continuacion: parte de la descripcion / contraparte
                    if current is not None and line.strip():
                        # ignorar encabezados de columna
                        if not any(h in line for h in ("Fecha", "Descripci", "Saldos", "CBU", "Movimientos")):
                            current.description = (current.description + " " + line.strip()).strip()
                            # extender el bounding box para incluir la continuacion
                            current.bbox_bottom = max(current.bbox_bottom, bottom)
                            # heuristica de contraparte: CUIT de 11 digitos
                            cuit = re.search(r"\b\d{11}\b", line)
                            if cuit and not current.counterparty:
                                current.counterparty = line.strip()

            if current is not None:
                current.compute_hash()
                transactions.append(current)
                current = None

        return transactions

    def _detect_account(self, pdf) -> str:
        text = pdf.pages[0].extract_text() or ""
        for line in text.splitlines():
            if "Movimientos de" in line:
                # tomar el patron de cuenta tipo 0085267-0 999-5
                nums = re.findall(r"[\d]{4,}[\d\-]*", line)
                if nums:
                    return " ".join(nums[:2])
        return "DESCONOCIDA"
