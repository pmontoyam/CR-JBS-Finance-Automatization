"""
Parser para extractos Scotiabank "Previous Day Activity Report"
(cubre los tres tipos vistos: CNDT, BP, MS — comparten el mismo formato).

Estructura observada:
  - Encabezado: "Account Number: <n>", "Account Currency: <cur>", "Account Name"
  - Columnas: DATE | REF# | TRANSACTION TYPE | DESCRIPTION | DEBITS | CREDITS | BALANCE
  - Montos alineados a la derecha en columnas separadas:
      DEBITS termina ~600, CREDITS ~700, BALANCE ~795 (puntos PDF)
  - La fila empieza con fecha MM/DD/YYYY; lineas siguientes sin fecha son
    continuacion de la descripcion (contraparte, referencias).
  - Se clasifica debito/credito por la posicion X del monto, no por signo.
"""
from __future__ import annotations
import re
from collections import defaultdict
from .base import BankParser, Transaction

DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
AMOUNT_RE = re.compile(r"^-?[\d,]+\.\d{2}$")

# Los montos estan alineados a la DERECHA, asi que el borde derecho (x1) es
# constante por columna y es lo que usamos para clasificar:
#   DEBITS  -> x1 ~ 647
#   CREDITS -> x1 ~ 737
#   BALANCE -> x1 ~ 842
# Umbrales a medio camino entre columnas:
DEBIT_X1_MAX = 690    # x1 <= 690 -> debito
CREDIT_X1_MAX = 790   # 690 < x1 <= 790 -> credito ; x1 > 790 -> balance


class ScotiaParser(BankParser):
    bank_code = "SCOTIA"

    def detect(self, filename: str, first_page_text: str) -> bool:
        if "SCOTIA" in filename.upper():
            return True
        return "Previous Day Activity Report" in first_page_text

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        transactions: list[Transaction] = []
        account, currency = self._header(pdf)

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

                # localizar token de fecha al inicio
                first = rw[0]["text"] if rw else ""
                if DATE_RE.match(first):
                    if current is not None:
                        current.compute_hash()
                        transactions.append(current)

                    # formato de fecha es MM/DD/YYYY
                    mm, dd, y = DATE_RE.match(first).groups()

                    # separar montos (numeros con decimales) del resto por x1
                    debit = credit = balance = None
                    desc_tokens = []
                    type_tokens = []
                    for w in rw[1:]:
                        t = w["text"]
                        if AMOUNT_RE.match(t):
                            val = float(t.replace(",", ""))
                            x1 = w["x1"]
                            if x1 <= DEBIT_X1_MAX:
                                debit = val
                            elif x1 <= CREDIT_X1_MAX:
                                credit = val
                            else:
                                balance = val
                        else:
                            # columnas TYPE (x<360) y DESCRIPTION (x>=360)
                            if w["x0"] < 360:
                                type_tokens.append(t)
                            else:
                                desc_tokens.append(t)

                    tx_type = " ".join(type_tokens).strip()
                    desc = " ".join(desc_tokens).strip()
                    full_desc = (tx_type + " — " + desc).strip(" —") if tx_type else desc

                    current = Transaction(
                        bank=self.bank_code,
                        account=account,
                        currency=currency,
                        date=f"{y}-{mm}-{dd}",
                        description=full_desc,
                        debit=debit,
                        credit=credit,
                        balance=balance,
                        source_file=source_file,
                        page=page_index,
                        bbox_top=float(top),
                        bbox_bottom=float(bottom),
                    )
                else:
                    # continuacion de descripcion / contraparte
                    if current is not None and line.strip():
                        if not any(h in line for h in ("DATE", "ACCOUNT SUMMARY",
                                                       "Current Balance", "Page ",
                                                       "Report", "Account ")):
                            cont = " ".join(w["text"] for w in rw if w["x0"] >= 360
                                            and not AMOUNT_RE.match(w["text"]))
                            if cont.strip():
                                current.description = (current.description + " " + cont.strip()).strip()
                                current.bbox_bottom = max(current.bbox_bottom, bottom)

            if current is not None:
                current.compute_hash()
                transactions.append(current)

        return transactions

    def _header(self, pdf):
        text = pdf.pages[0].extract_text() or ""
        account = "DESCONOCIDA"
        currency = ""
        for line in text.splitlines():
            if "Account Number" in line:
                m = re.search(r"Account Number:\s*([\w\*]+)", line)
                if m:
                    account = m.group(1)
            if "Account Currency" in line:
                m = re.search(r"Account Currency:\s*([A-Z]{3})", line)
                if m:
                    currency = m.group(1)
        return account, currency
