"""
Capa de datos sobre SQLite. Un solo archivo storage/bankcenter.db.
Tabla unica de transacciones + indices para busqueda rapida.
"""
import sqlite3
import os
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank TEXT NOT NULL,
            account TEXT,
            currency TEXT,
            date TEXT,
            description TEXT,
            debit REAL,
            credit REAL,
            balance REAL,
            counterparty TEXT,
            source_file TEXT,
            page INTEGER,
            bbox_top REAL,
            bbox_bottom REAL,
            dup_hash TEXT,
            is_duplicate INTEGER DEFAULT 0,
            evidence_row TEXT,
            evidence_page TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    for col in ("bank", "account", "date", "dup_hash"):
        c.execute(f"CREATE INDEX IF NOT EXISTS idx_tx_{col} ON transactions({col})")
    # migracion: columna de identificacion manual (seguimiento de cash application)
    cols = [r[1] for r in c.execute("PRAGMA table_info(transactions)").fetchall()]
    if "identified" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN identified INTEGER DEFAULT 0")
    if "identified_by" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN identified_by INTEGER")
    if "identified_at" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN identified_at TEXT")
    if "country" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN country TEXT")
    if "batch_id" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN batch_id TEXT")
    # estado de seguimiento del movimiento (punto 6)
    if "tracking_status" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN tracking_status TEXT")
    if "status_by" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN status_by INTEGER")
    if "status_at" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN status_at TEXT")
    if "source_row" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN source_row INTEGER DEFAULT 0")
    if "source_sheet" not in cols:
        c.execute("ALTER TABLE transactions ADD COLUMN source_sheet TEXT")
    # catalogo de estados de seguimiento configurables (admin agrega nuevos)
    c.execute("""
        CREATE TABLE IF NOT EXISTS tracking_statuses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL,
            label TEXT NOT NULL,
            color TEXT DEFAULT 'draft',
            position INTEGER DEFAULT 0,
            is_system INTEGER DEFAULT 0
        )
    """)
    # biblioteca de archivos cargados (punto 12)
    c.execute("""
        CREATE TABLE IF NOT EXISTS uploaded_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT UNIQUE NOT NULL,
            filename TEXT,
            bank TEXT,
            extracted INTEGER DEFAULT 0,
            duplicates INTEGER DEFAULT 0,
            error TEXT,
            uploaded_by INTEGER,
            uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    # sembrar estados base si la tabla esta vacia
    n = c.execute("SELECT COUNT(*) FROM tracking_statuses").fetchone()[0]
    if n == 0:
        base = [
            ("none", "Sin identificar", "draft", 0, 1),
            ("identified", "Identificado", "approved", 1, 1),
            ("reviewed", "Revisado", "review", 2, 1),
            ("excluded", "Excluido", "rejected", 3, 1),
            ("other", "Otros", "processed", 4, 1),
        ]
        c.executemany(
            "INSERT INTO tracking_statuses (key,label,color,position,is_system) VALUES (?,?,?,?,?)",
            base)
        conn.commit()
    conn.close()


# ---------------- estados de seguimiento (punto 6) ----------------

def list_tracking_statuses():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM tracking_statuses ORDER BY position, id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_tracking_status(key, label, color="draft"):
    import re, unicodedata
    def slug(s):
        s = (s or "").strip().lower()
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
        return re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    key = slug(key) or slug(label)
    if not key:
        return False, "Clave vacía"
    conn = get_conn()
    pos = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM tracking_statuses").fetchone()[0]
    try:
        conn.execute(
            "INSERT INTO tracking_statuses (key,label,color,position,is_system) VALUES (?,?,?,?,0)",
            (key, label.strip() or key, color, pos))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close(); return False, "Ya existe un estado con esa clave"
    conn.close()
    return True, None


def delete_tracking_status(key):
    conn = get_conn()
    row = conn.execute("SELECT is_system FROM tracking_statuses WHERE key=?", (key,)).fetchone()
    if not row:
        conn.close(); return False, "No existe"
    if row["is_system"]:
        conn.close(); return False, "No se puede borrar un estado del sistema"
    conn.execute("DELETE FROM tracking_statuses WHERE key=?", (key,))
    conn.execute("UPDATE transactions SET tracking_status=NULL WHERE tracking_status=?", (key,))
    conn.commit()
    conn.close()
    return True, None


def set_tracking_status(tx_id, status_key, user_id=None):
    """Cambia el estado de seguimiento de un movimiento. Sincroniza el flag
    'identified' (identified=1 solo si el estado es 'identified')."""
    conn = get_conn()
    ident = 1 if status_key == "identified" else 0
    conn.execute(
        "UPDATE transactions SET tracking_status=?, identified=?, status_by=?, status_at=CURRENT_TIMESTAMP WHERE id=?",
        (status_key, ident, user_id, tx_id))
    conn.commit()
    conn.close()


def record_file(batch_id, filename, bank, extracted, duplicates, error, user_id):
    conn = get_conn()
    conn.execute("""
        INSERT OR REPLACE INTO uploaded_files
          (batch_id, filename, bank, extracted, duplicates, error, uploaded_by)
        VALUES (?,?,?,?,?,?,?)
    """, (batch_id, filename, bank, extracted, duplicates, error, user_id))
    conn.commit()
    conn.close()


def list_files():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM uploaded_files ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_batch(batch_id):
    """Borra un archivo cargado y TODAS sus transacciones."""
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM transactions WHERE batch_id = ?", (batch_id,)).fetchone()[0]
    conn.execute("DELETE FROM transactions WHERE batch_id = ?", (batch_id,))
    conn.execute("DELETE FROM uploaded_files WHERE batch_id = ?", (batch_id,))
    conn.commit()
    conn.close()
    return n


def set_identified(tx_id: int, value: bool, user_id: int = None):
    conn = get_conn()
    if value:
        conn.execute(
            "UPDATE transactions SET identified=1, identified_by=?, identified_at=CURRENT_TIMESTAMP WHERE id=?",
            (user_id, tx_id))
    else:
        conn.execute(
            "UPDATE transactions SET identified=0, identified_by=NULL, identified_at=NULL WHERE id=?",
            (tx_id,))
    conn.commit()
    conn.close()


def hash_exists(dup_hash: str) -> bool:
    conn = get_conn()
    row = conn.execute(
        "SELECT 1 FROM transactions WHERE dup_hash = ? LIMIT 1", (dup_hash,)
    ).fetchone()
    conn.close()
    return row is not None


def insert_transaction(tx: dict) -> int:
    conn = get_conn()
    cur = conn.execute("""
        INSERT INTO transactions
        (bank, account, currency, date, description, debit, credit, balance,
         counterparty, source_file, page, bbox_top, bbox_bottom, dup_hash,
         is_duplicate, evidence_row, evidence_page, country, batch_id,
         source_row, source_sheet)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        tx["bank"], tx["account"], tx["currency"], tx["date"], tx["description"],
        tx["debit"], tx["credit"], tx["balance"], tx["counterparty"],
        tx["source_file"], tx["page"], tx["bbox_top"], tx["bbox_bottom"],
        tx["dup_hash"], 1 if tx["is_duplicate"] else 0,
        tx.get("evidence_row", ""), tx.get("evidence_page", ""),
        tx.get("country", ""), tx.get("batch_id", ""),
        tx.get("source_row", 0), tx.get("source_sheet", ""),
    ))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def search(filters: dict, access_where: str = "1=1", access_params=None) -> list[dict]:
    access_params = access_params or []
    q = "SELECT * FROM transactions WHERE " + access_where
    params = list(access_params)
    if filters.get("bank"):
        q += " AND bank = ?"; params.append(filters["bank"])
    if filters.get("account"):
        q += " AND account LIKE ?"; params.append(f"%{filters['account']}%")
    if filters.get("accounts"):  # lista de cuentas (para grupos del dashboard)
        placeholders = ",".join("?" for _ in filters["accounts"])
        q += f" AND account IN ({placeholders})"; params += filters["accounts"]
    if filters.get("currency"):
        q += " AND currency = ?"; params.append(filters["currency"])
    if filters.get("country"):
        q += " AND country = ?"; params.append(filters["country"])
    if filters.get("date_from"):
        q += " AND date >= ?"; params.append(filters["date_from"])
    if filters.get("date_to"):
        q += " AND date <= ?"; params.append(filters["date_to"])
    if filters.get("text"):
        q += " AND (description LIKE ? OR counterparty LIKE ?)"
        params += [f"%{filters['text']}%", f"%{filters['text']}%"]
    # filtros por columna (debajo de los encabezados)
    if filters.get("f_description"):
        q += " AND description LIKE ?"; params.append(f"%{filters['f_description']}%")
    if filters.get("f_account"):
        q += " AND account LIKE ?"; params.append(f"%{filters['f_account']}%")
    if filters.get("f_bank"):
        q += " AND bank LIKE ?"; params.append(f"%{filters['f_bank']}%")
    if filters.get("type") == "debit":
        q += " AND debit IS NOT NULL"
    elif filters.get("type") == "credit":
        q += " AND credit IS NOT NULL"
    if filters.get("debit_min") is not None:
        q += " AND COALESCE(debit,0) >= ?"; params.append(filters["debit_min"])
    if filters.get("debit_max") is not None:
        q += " AND COALESCE(debit,0) <= ?"; params.append(filters["debit_max"])
    if filters.get("credit_min") is not None:
        q += " AND COALESCE(credit,0) >= ?"; params.append(filters["credit_min"])
    if filters.get("credit_max") is not None:
        q += " AND COALESCE(credit,0) <= ?"; params.append(filters["credit_max"])
    if filters.get("amount_min") is not None:
        q += " AND (COALESCE(debit,0)+COALESCE(credit,0)) >= ?"; params.append(filters["amount_min"])
    if filters.get("amount_max") is not None:
        q += " AND (COALESCE(debit,0)+COALESCE(credit,0)) <= ?"; params.append(filters["amount_max"])
    if filters.get("duplicates_only"):
        q += " AND is_duplicate = 1"
    if filters.get("identified") == "yes":
        q += " AND identified = 1"
    elif filters.get("identified") == "no":
        q += " AND COALESCE(identified,0) = 0"
    if filters.get("tracking_status"):
        if filters["tracking_status"] == "none":
            q += " AND (tracking_status IS NULL OR tracking_status = 'none')"
        else:
            q += " AND tracking_status = ?"; params.append(filters["tracking_status"])
    q += " ORDER BY date DESC, id DESC LIMIT 5000"

    conn = get_conn()
    rows = [dict(r) for r in conn.execute(q, params).fetchall()]
    conn.close()
    return rows


def get_one(tx_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def stats(access_where: str = "1=1", access_params=None) -> dict:
    access_params = access_params or []
    conn = get_conn()
    c = conn.cursor()
    w = " WHERE " + access_where
    total = c.execute("SELECT COUNT(*) FROM transactions" + w, access_params).fetchone()[0]
    banks = c.execute("SELECT bank, COUNT(*) n FROM transactions" + w +
                      " GROUP BY bank ORDER BY n DESC", access_params).fetchall()
    dups = c.execute("SELECT COUNT(*) FROM transactions" + w +
                     " AND is_duplicate = 1", access_params).fetchone()[0]
    accounts = c.execute("SELECT COUNT(DISTINCT account) FROM transactions" + w,
                         access_params).fetchone()[0]
    conn.close()
    return {
        "total": total,
        "duplicates": dups,
        "accounts": accounts,
        "by_bank": [{"bank": b["bank"], "count": b["n"]} for b in banks],
    }


def distinct_values(access_where: str = "1=1", access_params=None) -> dict:
    access_params = access_params or []
    conn = get_conn()
    c = conn.cursor()
    w = " WHERE " + access_where
    banks = [r[0] for r in c.execute(
        "SELECT DISTINCT bank FROM transactions" + w + " ORDER BY bank", access_params)
        if r[0]]
    currencies = [r[0] for r in c.execute(
        "SELECT DISTINCT currency FROM transactions" + w + " ORDER BY currency", access_params)
        if r[0]]
    accounts = [r[0] for r in c.execute(
        "SELECT DISTINCT account FROM transactions" + w + " ORDER BY account", access_params)
        if r[0]]
    countries = [r[0] for r in c.execute(
        "SELECT DISTINCT country FROM transactions" + w + " ORDER BY country", access_params)
        if r[0]]
    conn.close()
    return {"banks": banks, "currencies": currencies, "accounts": accounts,
            "countries": countries}


def dashboard_summary(access_where: str = "1=1", access_params=None,
                      accounts=None, date_from=None, date_to=None) -> dict:
    """Resumen para el dashboard: totales por cuenta, por banco, por moneda,
    y serie temporal por fecha. Respeta el acceso del usuario y filtros."""
    access_params = access_params or []
    q_where = access_where
    params = list(access_params)
    if accounts:
        placeholders = ",".join("?" for _ in accounts)
        q_where += f" AND account IN ({placeholders})"; params += accounts
    if date_from:
        q_where += " AND date >= ?"; params.append(date_from)
    if date_to:
        q_where += " AND date <= ?"; params.append(date_to)

    conn = get_conn()
    c = conn.cursor()

    def rows(sql):
        return [dict(r) for r in c.execute(sql, params).fetchall()]

    by_account = rows(f"""
        SELECT account, currency,
               COUNT(*) n,
               COALESCE(SUM(debit),0) total_debit,
               COALESCE(SUM(credit),0) total_credit
        FROM transactions WHERE {q_where}
        GROUP BY account, currency ORDER BY total_debit + total_credit DESC
    """)
    by_bank = rows(f"""
        SELECT bank, COUNT(*) n,
               COALESCE(SUM(debit),0) total_debit,
               COALESCE(SUM(credit),0) total_credit
        FROM transactions WHERE {q_where} GROUP BY bank ORDER BY n DESC
    """)
    by_currency = rows(f"""
        SELECT currency, COUNT(*) n,
               COALESCE(SUM(debit),0) total_debit,
               COALESCE(SUM(credit),0) total_credit
        FROM transactions WHERE {q_where} GROUP BY currency ORDER BY n DESC
    """)
    by_date = rows(f"""
        SELECT date,
               COALESCE(SUM(debit),0) total_debit,
               COALESCE(SUM(credit),0) total_credit
        FROM transactions WHERE {q_where} GROUP BY date ORDER BY date
    """)
    totals = c.execute(f"""
        SELECT COUNT(*) n,
               COALESCE(SUM(debit),0) td,
               COALESCE(SUM(credit),0) tc
        FROM transactions WHERE {q_where}
    """, params).fetchone()
    conn.close()
    return {
        "totals": {"count": totals["n"], "total_debit": totals["td"],
                   "total_credit": totals["tc"]},
        "by_account": by_account,
        "by_bank": by_bank,
        "by_currency": by_currency,
        "by_date": by_date,
    }
