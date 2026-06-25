"""
Parser para los reportes de Bank of America "All Data" / "Mexico Accounts"
(carpetas BOFA GLA y BOFA MX del SharePoint).

Formato observado (mismo para GLA y MX):
  - Titulo: "All Data GLA accounts" o "Mexico Accounts"
  - Estructura jerarquica, multiples bancos y cuentas por PDF:
      "Bank of America, Mexico | BOFAMXMX"          <- banco (linea con BIC)
      "945912621059 | DELL. | MXN | As of: 30/04/2026"  <- cuenta | titular | moneda | fecha
      ...
      "Detail Credits"  -> las filas siguientes son CREDITOS
        "ZBA/RTS Sweep Credit (275)   2,280,948.20 30/04/2026  9459120A0464  NONREF"
           orden credito: Tipo (cod) | MONTO | FECHA | BankRef | CustRef
        "   Text   NET TOTAL SWEPT FOR ..."  <- descripcion adicional
      "Detail Debits"   -> las filas siguientes son DEBITOS
        "Miscellaneous Debit (699)  01/05/2026  66,718.67 9459...  NONREF"
           orden debito:  Tipo (cod) | FECHA | MONTO | BankRef | CustRef
  - Se ignoran montos 0.00, lineas de totales y de saldos.
  - La fecha "As of" es la del extracto; la fecha del movimiento es el Value Date.
  - Fechas en formato DD/MM/YYYY.

Como el layout de columnas es irregular, se parsea por TEXTO (modo layout),
identificando cada parte por patrones, no por coordenadas X fijas.
Para la evidencia se localiza la pagina y la posicion vertical de la fila.
"""
from __future__ import annotations
import re
import subprocess
from collections import defaultdict
from .base import BankParser, Transaction

# encabezado de cuenta: "<num> | <titular> | <MONEDA> | As of: <fecha>"
ACCOUNT_RE = re.compile(
    r"^\s*([\w./-]+)\s*\|\s*(.+?)\s*\|\s*([A-Z]{3})\s*\|\s*As of:\s*([\d/]+)", re.IGNORECASE)
# encabezado de banco: contiene " | " y empieza con texto tipo "Bank of America..."
BANK_RE = re.compile(r"^[A-Za-z].+\|\s*[A-Z0-9]{6,}\s*$")
# fila de transaccion: "Texto descriptivo (NNN) ..." con un codigo entre parentesis
TX_RE = re.compile(r"^(.+?)\((\d{3})\)\s+(.*)$")
DATE_RE = re.compile(r"\d{2}/\d{2}/\d{4}")
AMOUNT_RE = re.compile(r"-?[\d,]+\.\d{2}")


class BofaPdfParser(BankParser):
    bank_code = "BOFA"

    def detect(self, filename: str, first_page_text: str) -> bool:
        fn = filename.lower()
        if "all data" in fn or "mexico accounts" in fn or "gla account" in fn:
            return True
        head = first_page_text or ""
        return (("All Data" in head or "Mexico Accounts" in head)
                and "Bank of America" in head)

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        # texto en modo layout, pagina por pagina (para saber numero de pagina)
        transactions: list[Transaction] = []

        # determina sufijo de banco por el titulo (GLA vs MX) para distinguir cuentas
        for page_index, page in enumerate(pdf.pages):
            text = page.extract_text(layout=True) or ""
            lines = text.splitlines()

            account = currency = holder = None
            account_asof = ""   # fecha "As of" de la cuenta (fallback)
            section = None   # 'credit' | 'debit' | None
            current: Transaction | None = None

            # para la evidencia, mapear texto de fila -> posicion vertical
            words = page.extract_words()
            line_tops = defaultdict(list)
            for w in words:
                line_tops[round(w["top"])].append(w)

            def find_top(snippet: str):
                """Busca la posicion vertical aproximada de una linea por su inicio."""
                key = snippet.strip()[:20]
                for top in sorted(line_tops):
                    txt = " ".join(x["text"] for x in sorted(line_tops[top], key=lambda z: z["x0"]))
                    if key and key in txt:
                        bottom = max(x["bottom"] for x in line_tops[top])
                        return float(top), float(bottom)
                return 0.0, 0.0

            for raw in lines:
                line = raw.rstrip()
                stripped = line.strip()
                if not stripped:
                    continue

                # encabezado de banco (no es cuenta, no tiene "As of")
                if "|" in stripped and "As of" not in stripped and BANK_RE.match(stripped):
                    # cerrar tx en curso
                    if current:
                        current.compute_hash(); transactions.append(current); current = None
                    section = None
                    continue

                # encabezado de cuenta
                m = ACCOUNT_RE.match(stripped)
                if m:
                    if current:
                        current.compute_hash(); transactions.append(current); current = None
                    account = m.group(1).strip()
                    holder = m.group(2).strip()
                    currency = m.group(3).strip().upper()
                    asof_raw = m.group(4).strip()
                    am = DATE_RE.search(asof_raw)
                    if am:
                        d, mo, y = am.group(0).split("/")
                        account_asof = f"{y}-{mo}-{d}"
                    section = None
                    continue

                # secciones
                if stripped.startswith("Detail Credits"):
                    if current: current.compute_hash(); transactions.append(current); current=None
                    section = "credit"; continue
                if stripped.startswith("Detail Debits"):
                    if current: current.compute_hash(); transactions.append(current); current=None
                    section = "debit"; continue
                if (stripped.startswith("Credit Totals") or stripped.startswith("Debit Totals")
                        or stripped.startswith("Summary") or stripped.startswith("Total ")):
                    if current: current.compute_hash(); transactions.append(current); current=None
                    section = None; continue

                # linea "Text  ..." = descripcion adicional del movimiento en curso
                if stripped.startswith("Text") and current is not None:
                    extra = stripped[4:].strip()
                    if extra:
                        current.description = (current.description + " " + extra).strip()
                    continue
                # continuacion de descripcion (lineas indentadas que empiezan con / o mayuscula
                # y no son una nueva transaccion)
                if current is not None and section and not TX_RE.match(stripped) \
                        and ("Transaction" not in stripped) and ("|" not in stripped):
                    # solo si parece continuacion (no encabezado de columnas)
                    if stripped[0] in "/0123456789" or stripped.isupper() or stripped[:3] in ("SND", "REF", "RFB", "OBI"):
                        current.description = (current.description + " " + stripped).strip()
                        continue

                # fila de transaccion (tiene un codigo (NNN))
                tm = TX_RE.match(stripped)
                if tm and section and account:
                    tx_type = (tm.group(1).strip() + " (" + tm.group(2) + ")")
                    rest = tm.group(3).strip()

                    amounts = AMOUNT_RE.findall(rest)
                    date_m = DATE_RE.search(rest)

                    # tomar el primer monto que no sea 0.00
                    amount_val = None
                    for a in amounts:
                        v = float(a.replace(",", ""))
                        if v != 0.0:
                            amount_val = v; break
                    if amount_val is None:
                        # movimiento en 0.00 -> ignorar (cierra el actual)
                        if current: current.compute_hash(); transactions.append(current); current=None
                        continue

                    # cerrar el anterior
                    if current:
                        current.compute_hash(); transactions.append(current)

                    iso = ""
                    if date_m:
                        d, mo, y = date_m.group(0).split("/")
                        iso = f"{y}-{mo}-{d}"
                    else:
                        iso = account_asof   # fallback: fecha del extracto

                    debit = credit = None
                    if section == "credit":
                        credit = amount_val
                    else:
                        debit = amount_val

                    # referencias bancarias (lo que queda despues de quitar monto/fecha)
                    refs = rest
                    if date_m:
                        refs = refs.replace(date_m.group(0), " ")
                    for a in amounts:
                        refs = refs.replace(a, " ")
                    refs = " ".join(refs.split())

                    top, bottom = find_top(tm.group(1).strip())
                    current = Transaction(
                        bank=self.bank_code,
                        account=account,
                        currency=currency or "",
                        date=iso,
                        description=tx_type,
                        debit=debit,
                        credit=credit,
                        balance=None,
                        counterparty=(holder + (" | " + refs if refs else "")) if holder else refs,
                        source_file=source_file,
                        page=page_index,
                        bbox_top=top,
                        bbox_bottom=bottom or (top + 10),
                    )
                    continue

            if current:
                current.compute_hash(); transactions.append(current)

        return transactions
