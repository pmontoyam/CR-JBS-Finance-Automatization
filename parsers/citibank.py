"""
Parser para extractos Citibank ("Estado de Cuenta" / "REPORTE DIARIO", espanol).

Estructura observada:
  - PDF grande: una pagina por cuenta y fecha (cientos de paginas).
  - La mayoria dicen "SIN ACTIVIDAD DE CUENTA" y se ignoran.
  - Encabezado de cada pagina:
      "Numero y Nombre de la Cuenta   <num>   <nombre>"
      "Moneda y Tipo de Cuenta       <PEN>   Cuenta Corriente"
  - Columnas de movimientos:
      Fecha de Ingreso | Fecha de Valor | Referencia Cliente | Referencia Banco
      | Descripcion de la Transaccion | Por Orden de/Beneficiario | Monto
  - Monto: signo "-" al final = debito ("51,488.31-"); sin signo = credito.
  - Fechas en formato MM/DD/YYYY.
  - PDF de texto nativo.
"""
from __future__ import annotations
import re
from collections import defaultdict
from .base import BankParser, Transaction

ROW_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
AMOUNT_RE = re.compile(r"^[\d,]+\.\d{2}-?$")

# fronteras X de columnas (pagina ~792 ancho)
X_DESC = (400, 545)
X_BENEF = (545, 720)
X_AMOUNT_MIN = 700


class CitibankParser(BankParser):
    bank_code = "CITIBANK"

    def detect(self, filename: str, first_page_text: str) -> bool:
        if "CITI" in filename.upper():
            return True
        return "CITIBANK" in first_page_text and "Estado de Cuenta" in first_page_text

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        transactions: list[Transaction] = []

        for page_index, page in enumerate(pdf.pages):
            text = page.extract_text() or ""
            if "SIN ACTIVIDAD DE CUENTA" in text or "Monto de la Transacci" not in text:
                continue  # pagina sin movimientos

            account, currency = self._page_header(text)

            words = page.extract_words()
            rows = defaultdict(list)
            for w in words:
                rows[round(w["top"])].append(w)

            for top in sorted(rows.keys()):
                rw = sorted(rows[top], key=lambda x: x["x0"])
                # una fila de movimiento empieza con dos fechas (ingreso y valor)
                if len(rw) < 2:
                    continue
                m1 = ROW_RE.match(rw[0]["text"])
                m2 = ROW_RE.match(rw[1]["text"]) if len(rw) > 1 else None
                if not (m1 and m2):
                    continue

                bottom = max(w["bottom"] for w in rw)
                # fecha de valor (segunda) como fecha del movimiento
                mm, dd, yy = m2.groups()

                # monto: token mas a la derecha que matchea AMOUNT_RE
                debit = credit = None
                amount_tok = None
                for w in rw:
                    if w["x0"] >= X_AMOUNT_MIN and AMOUNT_RE.match(w["text"]):
                        amount_tok = w["text"]
                if amount_tok:
                    neg = amount_tok.endswith("-")
                    val = float(amount_tok.rstrip("-").replace(",", ""))
                    if neg:
                        debit = val
                    else:
                        credit = val

                desc = " ".join(w["text"] for w in rw
                                 if X_DESC[0] <= w["x0"] < X_DESC[1])
                benef = " ".join(w["text"] for w in rw
                                 if X_BENEF[0] <= w["x0"] < X_BENEF[1])

                tx = Transaction(
                    bank=self.bank_code,
                    account=account,
                    currency=currency,
                    date=f"{yy}-{mm}-{dd}",
                    description=desc.strip(),
                    debit=debit,
                    credit=credit,
                    balance=None,
                    counterparty=benef.strip(),
                    source_file=source_file,
                    page=page_index,
                    bbox_top=float(top),
                    bbox_bottom=float(bottom),
                )
                tx.compute_hash()
                transactions.append(tx)

        return transactions

    def _page_header(self, text: str):
        account = "DESCONOCIDA"
        currency = ""
        for line in text.splitlines():
            if "Nombre de la Cuenta" in line:
                m = re.search(r"(\d{6,})", line)
                if m:
                    account = m.group(1)
            if "Moneda y Tipo" in line:
                m = re.search(r"\b([A-Z]{3})\b", line)
                if m:
                    currency = m.group(1)
        return account, currency
