"""
Parser para extractos BOFA / Corporate en formato Excel (.xlsx/.xls).
Carpeta CORPORATE del SharePoint (archivos AR003, CL002, CO002, CR002, ...).

Estructura observada (hoja "principal"):
  - Encabezado en celdas:
      "Tipo y Nro. de Cuenta"  -> p.ej. "CC $ 0/821279/011"
      "Denominación"          -> titular
      "Saldo Inicial al .."   -> saldo de apertura
  - Fila de cabecera de tabla:
      Concepto/Cod.Op. | Fecha | Comprobante | Sucursal | Importe |
      Descripción | Cod.Op.Bco. | CUIT | Denominación | Saldo
  - Movimientos debajo: "Importe" con signo (negativo=debito, positivo=credito).
  - Moneda inferida del simbolo en "Tipo y Nro. de Cuenta" ($ -> ARS por defecto).

Este parser NO usa pdfplumber: recibe la ruta del .xlsx y la lee con openpyxl.
La evidencia para Excel no es un recorte de imagen; se omite (la app lo maneja).
"""
from __future__ import annotations
import re
import openpyxl
from .base import BankParser, Transaction

HEADER_TOKENS = ("Concepto", "Importe", "Descrip")


class BofaParser(BankParser):
    bank_code = "CORPORATE"

    # este parser trabaja sobre Excel; detect() recibe el nombre del archivo
    def detect(self, filename: str, first_page_text: str) -> bool:
        fn = filename.upper()
        # archivos de la carpeta CORPORATE: AR###, CL###, CO###, CR### + .xls/.xlsx
        if re.match(r"(AR|CL|CO|CR)\d{2,}", fn) and fn.endswith((".XLS", ".XLSX")):
            return True
        return False

    def parse_excel(self, path: str, source_file: str) -> list[Transaction]:
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))

        account, currency = self._header(rows)

        # localizar la fila de cabecera de la tabla
        header_idx = None
        for i, r in enumerate(rows):
            joined = " ".join(str(c) for c in r if c is not None)
            if all(tok in joined for tok in ("Concepto", "Importe")):
                header_idx = i
                break
        if header_idx is None:
            return []

        # mapear columnas por nombre
        header = [str(c).strip() if c is not None else "" for c in rows[header_idx]]
        def col(*names):
            for idx, h in enumerate(header):
                if any(n.lower() in h.lower() for n in names):
                    return idx
            return None

        c_concepto = col("Concepto")
        c_fecha = col("Fecha")
        c_comprob = col("Comprobante")
        c_importe = col("Importe")
        c_desc = col("Descrip")
        c_cuit = col("CUIT")
        c_denom = col("Denominaci")
        c_saldo = col("Saldo")

        transactions: list[Transaction] = []
        for excel_row in range(header_idx + 1, len(rows)):
            r = rows[excel_row]
            if not r:
                continue
            fecha = r[c_fecha] if c_fecha is not None and c_fecha < len(r) else None
            importe = r[c_importe] if c_importe is not None and c_importe < len(r) else None
            if fecha is None or importe is None:
                continue
            iso = self._to_iso(fecha)
            if not iso:
                continue
            try:
                amt = float(importe)
            except (TypeError, ValueError):
                continue

            debit = credit = None
            if amt < 0:
                debit = -amt
            else:
                credit = amt

            concepto = str(r[c_concepto]) if c_concepto is not None and r[c_concepto] else ""
            desc = str(r[c_desc]) if c_desc is not None and c_desc < len(r) and r[c_desc] else ""
            full_desc = (concepto + " — " + desc).strip(" —") if concepto else desc

            cuit = str(r[c_cuit]).strip() if c_cuit is not None and c_cuit < len(r) and r[c_cuit] else ""
            denom = str(r[c_denom]).strip() if c_denom is not None and c_denom < len(r) and r[c_denom] else ""
            counterparty = (denom + " " + cuit).strip()
            if counterparty in ("00000000000", ""):
                counterparty = ""

            balance = None
            if c_saldo is not None and c_saldo < len(r) and r[c_saldo] is not None:
                try:
                    balance = float(r[c_saldo])
                except (TypeError, ValueError):
                    balance = None

            tx = Transaction(
                bank=self.bank_code,
                account=account,
                currency=currency,
                date=iso,
                description=full_desc,
                debit=debit,
                credit=credit,
                balance=balance,
                counterparty=counterparty,
                source_file=source_file,
                page=0,
                bbox_top=0.0,
                bbox_bottom=0.0,
            )
            tx.compute_hash()
            transactions.append(tx)

        return transactions

    def _header(self, rows):
        account = "DESCONOCIDA"
        currency = "ARS"
        for r in rows:
            joined = [str(c) if c is not None else "" for c in r]
            line = " ".join(joined)
            if "Tipo y Nro" in line:
                # buscar la celda con el numero de cuenta
                for c in joined:
                    if "/" in c and any(ch.isdigit() for ch in c):
                        account = c.strip()
                        if "US$" in c or "USD" in c:
                            currency = "USD"
                        elif "$" in c:
                            currency = "ARS"
        return account, currency

    @staticmethod
    def _to_iso(value):
        # value puede ser datetime o string dd/mm/yyyy
        import datetime
        if isinstance(value, datetime.datetime):
            return value.strftime("%Y-%m-%d")
        s = str(value).strip()
        m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s)
        if m:
            d, mo, y = m.groups()
            return f"{y}-{mo}-{d}"
        return None
