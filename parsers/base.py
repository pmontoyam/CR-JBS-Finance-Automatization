"""
Base de parsers bancarios.

Cada banco hereda de BankParser e implementa:
  - detect(filename, text) -> bool   : decide si este parser maneja el archivo
  - parse(pdf) -> list[Transaction]  : extrae movimientos con coordenadas

Una Transaction lleva las coordenadas (pagina + bounding box) que permiten
generar la evidencia: la pagina completa y el recorte de la fila.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Optional
import hashlib


@dataclass
class Transaction:
    bank: str                      # codigo de banco, p.ej. "GALICIA"
    account: str                   # numero de cuenta detectado en el encabezado
    currency: str                  # moneda (ARS, USD, ...)
    date: str                      # fecha ISO YYYY-MM-DD
    description: str               # descripcion del movimiento (multilinea unida)
    debit: Optional[float] = None  # monto debito (positivo) o None
    credit: Optional[float] = None # monto credito (positivo) o None
    balance: Optional[float] = None# saldo despues del movimiento
    counterparty: str = ""         # contraparte si se detecta (CUIT, nombre)
    country: str = ""              # pais de origen del extracto (si se conoce)

    # ubicacion en el PDF para generar evidencia
    source_file: str = ""          # nombre del archivo original
    page: int = 0                  # indice de pagina (0-based)
    bbox_top: float = 0.0          # coordenada superior de la fila (px pdf)
    bbox_bottom: float = 0.0       # coordenada inferior de la fila
    # ubicacion en el Excel (para rastrear la transaccion en el archivo)
    source_row: int = 0            # numero de fila en la hoja (1-based)
    source_sheet: str = ""         # nombre de la hoja

    # control
    dup_hash: str = ""             # hash para deteccion de duplicados
    is_duplicate: bool = False

    def compute_hash(self) -> str:
        """Hash estable de banco+cuenta+fecha+montos+descripcion para deduplicar."""
        raw = f"{self.bank}|{self.account}|{self.date}|{self.debit}|{self.credit}|{self.balance}|{self.description}"
        self.dup_hash = hashlib.sha1(raw.encode("utf-8")).hexdigest()
        return self.dup_hash

    def to_dict(self) -> dict:
        return asdict(self)


class BankParser:
    """Clase base. Cada banco implementa detect() y parse()."""
    bank_code: str = "GENERIC"

    def detect(self, filename: str, first_page_text: str) -> bool:
        raise NotImplementedError

    def parse(self, pdf, source_file: str) -> list[Transaction]:
        raise NotImplementedError


# --- utilidades compartidas de parsing de montos ---

def parse_amount_es(raw: str) -> Optional[float]:
    """
    Convierte un monto en formato latino '$ 5.338.387.917,62' o '- $ 26.691.939,59'
    a float. Maneja separador de miles '.' y decimal ','. Devuelve None si no parsea.
    """
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    neg = "-" in s
    # quitar todo lo que no sea digito, punto o coma
    cleaned = []
    for ch in s:
        if ch.isdigit() or ch in ".,":
            cleaned.append(ch)
    s = "".join(cleaned)
    if not s:
        return None
    # formato latino: '.' miles, ',' decimal
    s = s.replace(".", "").replace(",", ".")
    try:
        val = float(s)
    except ValueError:
        return None
    return -val if neg else val
