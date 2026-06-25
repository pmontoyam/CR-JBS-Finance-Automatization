"""
Parser para reportes CashPro de Bank of America en Excel.
Cubre dos variantes del MISMO formato:
  - Ingles  (p.ej. "BOFA CORPO CHILE"): headers As of Date | Currency |
    Bank ID Description | Account Number | Data Type | BAI Code Description |
    Amount | Value Date
  - Espanol (p.ej. "Control MX"): A la fecha | Moneda | Tipo de ID del Banco |
    Identificador del Banco | Descripcion del ID del Banco | Numero de cuenta |
    Nombre de cuenta | Tipo de fila | Tipo de datos | Codigo BAI |
    Descripcion del codigo BAI | Importe | Fecha Valor | ... | Texto

Reglas:
  - El header puede estar en cualquier fila de las primeras ~12; se localiza
    buscando la celda "As of Date" o "A la fecha".
  - Solo se toman filas cuyo Data Type / Tipo de datos contiene
    "Detail"/"Detalle" (las "Summary"/"Resumen" son saldos -> se ignoran).
  - Se ignoran importes 0, filas "Non-Monetary Info" y filas de
    subtotal (descripcion vacia cuyo importe repite el de arriba).
  - Debito vs credito: por el Data Type ("Detail Debits"/"Debitos" ->
    debito; "Detail Credits"/"Creditos" -> credito).
"""
from __future__ import annotations
import openpyxl
import warnings
from .base import BankParser, Transaction

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

# posibles etiquetas de la primera columna del header
HEADER_FIRST = ("as of date", "a la fecha")


def _f(v):
    """Convierte celda a float; soporta coma de miles."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s or s in ("-", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _iso(v):
    """Normaliza fecha a ISO YYYY-MM-DD. Acepta datetime o texto dd/mm/yyyy."""
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    if not s:
        return ""
    # dd/mm/yyyy o dd/mm/yyyy hh:mm:ss
    part = s.split(" ")[0]
    if "/" in part:
        try:
            d, m, y = part.split("/")
            if len(y) == 4:
                return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
        except ValueError:
            pass
    return s


class CashProParser(BankParser):
    bank_code = "BOFA-CASHPRO"

    def detect(self, filename: str, head_text: str) -> bool:
        t = (head_text or "").lower()
        # firma del formato CashPro: hoja CashPro o columnas caracteristicas
        return (("cashpro" in t)
                or ("bank id description" in t and "bai code description" in t)
                or ("descripción del id del banco" in t and "código bai" in t)
                or ("descripcion del id del banco" in t and "codigo bai" in t))

    def parse_excel(self, path: str, source_file: str) -> list[Transaction]:
        wb = openpyxl.load_workbook(path, data_only=True)
        out: list[Transaction] = []
        for ws in wb.worksheets:
            out.extend(self._parse_sheet(ws, source_file))
        wb.close()
        return out

    def _parse_sheet(self, ws, source_file):
        rows = list(ws.iter_rows(values_only=True))
        # localizar fila de header
        header_idx = None
        for i, row in enumerate(rows[:15]):
            first = str(row[0]).strip().lower() if row and row[0] is not None else ""
            if first in HEADER_FIRST:
                header_idx = i
                break
        if header_idx is None:
            return []
        header = [str(c).strip().lower() if c is not None else "" for c in rows[header_idx]]

        def col(*names):
            for n in names:
                for j, h in enumerate(header):
                    if h == n:
                        return j
            return None

        c_date = col("as of date", "a la fecha")
        c_curr = col("currency", "moneda")
        c_bankname = col("bank id description", "descripción del id del banco", "descripcion del id del banco")
        c_acct = col("account number", "número de cuenta", "numero de cuenta")
        c_acctname = col("account name", "nombre de cuenta")
        c_datatype = col("data type", "tipo de datos")
        c_rowtype = col("row type", "tipo de fila")
        c_desc = col("bai code description", "descripción del código bai", "descripcion del codigo bai")
        c_amount = col("amount", "importe")
        c_value = col("value date", "fecha valor")
        c_custref = col("customer reference", "referencia del cliente")
        c_bankref = col("bank reference", "referencia del banco")
        c_text = col("text", "texto")

        txs = []
        for ridx, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
            if not row or c_amount is None:
                continue
            data_type = str(row[c_datatype]).strip().lower() if c_datatype is not None and row[c_datatype] is not None else ""
            if "detail" not in data_type and "detalle" not in data_type:
                continue  # Summary/Resumen = saldos
            desc = str(row[c_desc]).strip() if c_desc is not None and row[c_desc] is not None else ""
            if not desc or desc.lower() in ("none", "non-monetary info", "información no monetaria", "informacion no monetaria"):
                continue  # subtotales / no monetario
            amount = _f(row[c_amount])
            if amount is None or amount == 0:
                continue
            # debito o credito por el tipo
            is_debit = ("debit" in data_type) or ("débito" in data_type) or ("debito" in data_type)
            currency = str(row[c_curr]).strip() if c_curr is not None and row[c_curr] is not None else ""
            account = str(row[c_acct]).strip() if c_acct is not None and row[c_acct] is not None else ""
            bankname = str(row[c_bankname]).strip() if c_bankname is not None and row[c_bankname] is not None else ""
            date = _iso(row[c_value] if c_value is not None and row[c_value] is not None else (row[c_date] if c_date is not None else None))
            text = str(row[c_text]).strip() if c_text is not None and row[c_text] is not None else ""
            custref = str(row[c_custref]).strip() if c_custref is not None and row[c_custref] is not None else ""
            bankref = str(row[c_bankref]).strip() if c_bankref is not None and row[c_bankref] is not None else ""
            full_desc = desc if not text else f"{desc} · {text}"
            refs = " ".join(x for x in (custref, bankref) if x and x.lower() != "none")

            # inferir pais por pistas del bank name / moneda
            country = ""
            bn = bankname.lower()
            if "mexico" in bn or "méxico" in bn or currency == "MXN":
                country = "Mexico"
            elif "chile" in bn or currency == "CLP":
                country = "Chile"
            elif "colombia" in bn or currency == "COP":
                country = "Colombia"

            tx = Transaction(
                bank=self.bank_code,
                account=account,
                currency=currency,
                date=date,
                description=full_desc,
                debit=abs(amount) if is_debit else None,
                credit=abs(amount) if not is_debit else None,
                balance=None,
                counterparty=(bankname + (" | " + refs if refs else "")) if bankname else refs,
                country=country,
                source_file=source_file,
                page=0,
                bbox_top=0.0,
                bbox_bottom=0.0,
                source_row=ridx,
                source_sheet=getattr(ws, "title", ""),
            )
            tx.compute_hash()
            txs.append(tx)
        return txs
