"""
Reportes (Fase 4). Agregaciones sobre movimientos y cash apps, respetando
el filtro de acceso del usuario. Devuelve estructuras listas para graficar.
"""
import db
import cashapp_db


def _conn():
    return db.get_conn()


def movements_by(field, where="1=1", params=None):
    """Cuenta y suma de montos agrupado por un campo (bank, country, currency, tracking_status)."""
    params = params or []
    allowed = {"bank", "country", "currency", "tracking_status", "account"}
    if field not in allowed:
        field = "bank"
    conn = _conn()
    q = f"""SELECT COALESCE(NULLIF({field},''),'(sin dato)') AS k,
                   COUNT(*) AS n,
                   COALESCE(SUM(COALESCE(debit,0)),0) AS debit,
                   COALESCE(SUM(COALESCE(credit,0)),0) AS credit
            FROM transactions WHERE {where} GROUP BY k ORDER BY n DESC"""
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def tracking_distribution(where="1=1", params=None):
    """Distribución de movimientos por estado de seguimiento, con etiqueta legible."""
    params = params or []
    statuses = {s["key"]: s["label"] for s in db.list_tracking_statuses()}
    conn = _conn()
    rows = conn.execute(
        f"""SELECT COALESCE(NULLIF(tracking_status,''),'none') AS k, COUNT(*) AS n
            FROM transactions WHERE {where} GROUP BY k""", params).fetchall()
    conn.close()
    out = []
    for r in rows:
        out.append({"key": r["k"], "label": statuses.get(r["k"], r["k"]), "n": r["n"]})
    return out


def cashapp_by_state():
    """Cantidad y monto de cash apps por estado del workflow."""
    conn = _conn()
    rows = conn.execute(
        """SELECT state AS k, COUNT(*) AS n, COALESCE(SUM(COALESCE(amount,0)),0) AS amount
           FROM cash_applications GROUP BY state""").fetchall()
    conn.close()
    labels = {"draft":"Borrador","review":"Por revisar","approved":"Aprobado",
              "rejected":"Rechazado","processed":"Procesado"}
    return [{"key":r["k"],"label":labels.get(r["k"],r["k"]),"n":r["n"],"amount":r["amount"]} for r in rows]


def cashapp_productivity():
    """Productividad: cash apps creados y procesados por usuario (desde el log)."""
    conn = _conn()
    # creados por usuario
    created = conn.execute(
        """SELECT user_name AS u, COUNT(*) AS n FROM audit_log
           WHERE entity='cash_app' AND action='create' GROUP BY user_name ORDER BY n DESC""").fetchall()
    processed = conn.execute(
        """SELECT user_name AS u, COUNT(*) AS n FROM audit_log
           WHERE entity='cash_app' AND action='process' GROUP BY user_name ORDER BY n DESC""").fetchall()
    conn.close()
    return {"created":[dict(r) for r in created], "processed":[dict(r) for r in processed]}


def cashapp_timeline(days=30):
    """Cash apps creados por día en los últimos N días."""
    conn = _conn()
    rows = conn.execute(
        """SELECT substr(created_at,1,10) AS d, COUNT(*) AS n FROM cash_applications
           WHERE created_at IS NOT NULL GROUP BY d ORDER BY d DESC LIMIT ?""", (days,)).fetchall()
    conn.close()
    return list(reversed([dict(r) for r in rows]))


def backlog(where="1=1", params=None):
    """Backlog: movimientos sin identificar / sin cash app frente a procesados."""
    params = params or []
    conn = _conn()
    total = conn.execute(f"SELECT COUNT(*) FROM transactions WHERE {where}", params).fetchone()[0]
    sin = conn.execute(
        f"SELECT COUNT(*) FROM transactions WHERE {where} AND (tracking_status IS NULL OR tracking_status IN ('none',''))",
        params).fetchone()[0]
    con_ca = conn.execute(
        f"""SELECT COUNT(DISTINCT t.id) FROM transactions t
            JOIN cash_applications c ON c.transaction_id = t.id WHERE {where.replace('1=1','1=1')}""",
        params).fetchone()[0] if total else 0
    conn.close()
    return {"total": total, "sin_identificar": sin, "con_cash_app": con_ca}


def full_report(where="1=1", params=None):
    """Paquete completo para el dashboard de reportes."""
    return {
        "by_bank": movements_by("bank", where, params),
        "by_country": movements_by("country", where, params),
        "by_currency": movements_by("currency", where, params),
        "tracking": tracking_distribution(where, params),
        "cashapp_state": cashapp_by_state(),
        "productivity": cashapp_productivity(),
        "timeline": cashapp_timeline(),
        "backlog": backlog(where, params),
    }
