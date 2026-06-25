"""
Genera la evidencia de cada movimiento a partir del PDF original:
  - recorte de la fila (PNG) usando el bounding box de la transaccion
  - pagina completa (PNG)
Ambos se guardan en evidence/ y se referencian desde la base de datos.
"""
import fitz  # PyMuPDF
from pathlib import Path

EVIDENCE_DIR = Path(__file__).parent / "evidence"


def render_evidence(pdf_path: str, page_index: int, bbox_top: float,
                    bbox_bottom: float, tx_key: str) -> tuple[str, str]:
    """
    Devuelve (nombre_recorte_fila, nombre_pagina_completa).
    tx_key: identificador unico para nombrar los archivos (sin extension).
    """
    EVIDENCE_DIR.mkdir(exist_ok=True)
    doc = fitz.open(pdf_path)
    page = doc[page_index]
    mat = fitz.Matrix(2, 2)  # 2x para nitidez

    # recorte de la fila: pequeno margen vertical para no cortar texto
    pad = 4
    top = max(0, bbox_top - pad)
    bottom = min(page.rect.height, bbox_bottom + pad)
    row_rect = fitz.Rect(0, top, page.rect.width, bottom)
    row_name = f"{tx_key}_row.png"
    page.get_pixmap(matrix=mat, clip=row_rect).save(EVIDENCE_DIR / row_name)

    # pagina completa
    page_name = f"{tx_key}_page.png"
    page.get_pixmap(matrix=mat).save(EVIDENCE_DIR / page_name)

    doc.close()
    return row_name, page_name
