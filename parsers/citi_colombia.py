"""
Parser para reportes de Citibank Colombia en Excel.
Header en la fila 1, formato tabular directo:
  Branch Name | Account Number | Account Currency | Statement Date |
  Value Date | Customer Reference | Transaction Description |
  Extra Information | Transaction Currency | Debit/Credit |
  Cheque Amount/Transaction Amount | Current / Closing Available Balance

Reglas:
  - Debit/Credit indica el tipo; el monto viene en "Cheque Amount/Transaction Amount"
    (puede traer signo negativo en los debitos -> se usa abs()).
  - Fecha del movimiento: Value Date.
"""
from __future__ import annotations
import openpyxl
import warnings
from .base import BankParser, Transaction

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")


def _f(v):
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
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip().split(" ")[0]
    # formato mm/dd/yyyy (Citibank Colombia usa mes primero)
    if "/" in s:
        try:
            a, b, y = s.split("/")
            if len(y) == 4:
                return f"{y}-{a.zfill(2)}-{b.zfill(2)}"
        except ValueError:
            pass
    return s


class CitiColombiaParser(BankParser):
    bank_code = "CITI-COLOMBIA"

    def detect(self, filename: str, head_text: str) -> bool:
        t = (head_text or "").lower()
        return ("branch name" in t and "debit/credit" in t
                and "cheque amount" in t)

    def parse_excel(self, path: str, source_file: str) -> list[Transaction]:
        wb = openpyxl.load_workbook(path, data_only=True)
        out: list[Transaction] = []
        for ws in wb.worksheets:
            out.extend(self._parse_sheet(ws, source_file))
        wb.close()
        return out

    def _parse_sheet(self, ws, source_file):
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        # localizar header (fila con "Branch Name")
        header_idx = None
        for i, row in enumerate(rows[:5]):
            joined = " ".join(str(c).lower() for c in row if c is not None)
            if "branch name" in joined and "debit/credit" in joined:
                header_idx = i
                break
        if header_idx is None:
            return []
        header = [str(c).strip().lower() if c is not None else "" for c in rows[header_idx]]

        def col(name):
            for j, h in enumerate(header):
                if h == name:
                    return j
            return None

        c_branch = col("branch name")
        c_acct = col("account number")
        c_curr = col("account currency")
        c_value = col("value date")
        c_stmt = col("statement date")
        c_custref = col("customer reference")
        c_desc = col("transaction description")
        c_extra = col("extra information")
        c_dc = col("debit/credit")
        c_amount = col("cheque amount/transaction amount")

        txs = []
        for ridx, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
            if not row or c_amount is None or c_dc is None:
                continue
            amount = _f(row[c_amount])
            if amount is None or amount == 0:
                continue
            dc = str(row[c_dc]).strip().lower() if row[c_dc] is not None else ""
            if not dc:
                continue
            is_debit = dc.startswith("deb")
            account = str(row[c_acct]).strip() if c_acct is not None and row[c_acct] is not None else ""
            currency = str(row[c_curr]).strip() if c_curr is not None and row[c_curr] is not None else ""
            branch = str(row[c_branch]).strip() if c_branch is not None and row[c_branch] is not None else ""
            desc = str(row[c_desc]).strip() if c_desc is not None and row[c_desc] is not None else ""
            extra = str(row[c_extra]).strip() if c_extra is not None and row[c_extra] is not None else ""
            custref = str(row[c_custref]).strip() if c_custref is not None and row[c_custref] is not None else ""
            date = _iso(row[c_value] if c_value is not None and row[c_value] is not None else (row[c_stmt] if c_stmt is not None else None))
            full_desc = desc if not extra else f"{desc} · {extra}"

            tx = Transaction(
                bank=self.bank_code,
                account=account,
                currency=currency,
                date=date,
                description=full_desc,
                debit=abs(amount) if is_debit else None,
                credit=abs(amount) if not is_debit else None,
                balance=None,
                counterparty=(branch + (" | " + custref if custref else "")) if branch else custref,
                country="Colombia",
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
