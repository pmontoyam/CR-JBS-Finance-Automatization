"""
Auditoria: registra cambios en cash apps, usuarios, cuentas bancarias,
retenciones y carga/borrado de archivos.

Todos los usuarios pueden VER los logs; solo admin podria limpiarlos
(no se expone borrado por ahora). Cada entrada guarda quien, que, cuando.
"""
import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_audit():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT DEFAULT CURRENT_TIMESTAMP,
            user_id INTEGER,
            user_name TEXT,
            entity TEXT,          -- 'cash_app' | 'user' | 'bank_account' | 'withholding' | 'file'
            entity_id TEXT,
            action TEXT,          -- 'create' | 'update' | 'delete' | 'submit' | 'approve' | 'reject' | 'process' | 'identify' | 'upload'
            detail TEXT           -- texto/JSON con el cambio
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts)")
    conn.commit()
    conn.close()


def log(user, entity, entity_id, action, detail=""):
    """Registra una entrada. user puede ser dict {id,display_name} o None."""
    uid = user.get("id") if isinstance(user, dict) else None
    uname = user.get("display_name") or user.get("username") if isinstance(user, dict) else "sistema"
    if not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    conn = get_conn()
    conn.execute(
        "INSERT INTO audit_log (user_id, user_name, entity, entity_id, action, detail) VALUES (?,?,?,?,?,?)",
        (uid, uname, entity, str(entity_id), action, detail))
    conn.commit()
    conn.close()


def list_logs(entity=None, entity_id=None, limit=500):
    conn = get_conn()
    q = "SELECT * FROM audit_log WHERE 1=1"
    params = []
    if entity:
        q += " AND entity = ?"; params.append(entity)
    if entity_id is not None:
        q += " AND entity_id = ?"; params.append(str(entity_id))
    q += " ORDER BY id DESC LIMIT ?"; params.append(limit)
    conn = get_conn()
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]
