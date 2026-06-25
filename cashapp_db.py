"""
Capa de datos del modulo Cash Application.
Vive en la misma base SQLite.

Tres catalogos + el workflow:

1. bank_accounts: catalogo maestro de cuentas bancarias.
   - bank_account es UNICO.
   - Los demas campos son flexibles: se definen en bank_account_fields
     (asi se pueden AGREGAR campos nuevos sin tocar codigo) y los valores
     se guardan como JSON en bank_accounts.data.

2. withholdings: catalogo de retenciones
   (WH GL Account, WH Alt Account, WH Description, WH Short Description, Business Unit).
   El dropdown de WH en un cash app se filtra por Business Unit (que define el pais).

3. cash_applications + lineas:
   - cash_applications: un pago. Un movimiento bancario puede tener varios
     (pagos parciales). Guarda cuenta, client, project, comments, estado, monto.
   - cash_app_invoices: lineas de Billing recognition (Document Number, Total with VAT).
   - cash_app_withholdings: varias retenciones por cash app (apuntan al catalogo).

Workflow de estados:
   draft  -> (Client Finance envia) -> review
   review -> (R2R aprueba)          -> approved
   review -> (R2R rechaza)          -> rejected  (vuelve a Client Finance)
   rejected -> (Client Finance reenvia) -> review
   approved -> (O2C procesa)        -> processed
"""
import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"

# campos por defecto del catalogo de cuentas bancarias (orden importa para la UI)
DEFAULT_ACCOUNT_FIELDS = [
    "bank_name", "country", "business_unit", "currency", "bank_id", "bank_code",
    "bank_type", "owner", "gl_account", "alt_account", "bank_account_2",
    "description_short", "description", "function", "business_line", "market",
    "pc_bu", "project", "activity",
]
ACCOUNT_FIELD_LABELS = {
    "bank_name": "Bank Name", "country": "Country", "business_unit": "Business Unit",
    "currency": "Currency", "bank_id": "Bank ID", "bank_code": "Bank Code",
    "bank_type": "Bank Type", "owner": "Owner", "gl_account": "GL Account",
    "alt_account": "Alt Account", "bank_account_2": "Bank Account 2",
    "description_short": "Description Short", "description": "Description",
    "function": "Function", "business_line": "Business Line", "market": "Market",
    "pc_bu": "PC BU", "project": "Project", "activity": "Activity",
}

# estados del workflow
STATES = ["draft", "review", "approved", "rejected", "processed"]
STATE_LABELS = {
    "draft": "Borrador", "review": "Por revisar", "approved": "Aprobado",
    "rejected": "Rechazado", "processed": "Procesado",
}


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_cashapp():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    c = conn.cursor()

    # definicion de campos del catalogo de cuentas (editable)
    c.execute("""
        CREATE TABLE IF NOT EXISTS bank_account_fields (
            field_key TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            position INTEGER DEFAULT 0
        )
    """)
    # cuentas bancarias: bank_account unico + data JSON con el resto
    c.execute("""
        CREATE TABLE IF NOT EXISTS bank_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_account TEXT UNIQUE NOT NULL,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # catalogo de retenciones
    c.execute("""
        CREATE TABLE IF NOT EXISTS withholdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wh_gl_account TEXT,
            wh_alt_account TEXT,
            wh_description TEXT,
            wh_short_description TEXT,
            business_unit TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # cash applications
    c.execute("""
        CREATE TABLE IF NOT EXISTS cash_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER,          -- movimiento bancario origen (puede repetirse: pagos parciales)
            bank_account TEXT,               -- cuenta (FK logico a bank_accounts)
            client TEXT,
            project TEXT,
            comments TEXT,
            amount REAL,                     -- monto aplicado
            state TEXT DEFAULT 'draft',
            created_by INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            reviewed_by INTEGER,
            review_comments TEXT,
            processed_by INTEGER,
            snapshot TEXT DEFAULT '{}'       -- copia de datos del movimiento al momento de crear
        )
    """)
    # lineas de billing recognition
    c.execute("""
        CREATE TABLE IF NOT EXISTS cash_app_invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cash_app_id INTEGER NOT NULL,
            document_number TEXT,
            total_with_vat TEXT,
            FOREIGN KEY(cash_app_id) REFERENCES cash_applications(id) ON DELETE CASCADE
        )
    """)
    # retenciones aplicadas (varias por cash app)
    c.execute("""
        CREATE TABLE IF NOT EXISTS cash_app_withholdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cash_app_id INTEGER NOT NULL,
            withholding_id INTEGER,          -- FK al catalogo
            wh_label TEXT,                   -- copia legible
            amount TEXT,
            FOREIGN KEY(cash_app_id) REFERENCES cash_applications(id) ON DELETE CASCADE
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_ca_tx ON cash_applications(transaction_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_ca_state ON cash_applications(state)")
    conn.commit()

    # migraciones de columnas nuevas
    def ensure_col(table, col, decl):
        existing = [r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
        if col not in existing:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    ensure_col("cash_applications", "adjustment", "REAL")       # ajuste menor (punto 8)
    ensure_col("cash_applications", "transaction_amount", "REAL")  # monto del movimiento origen
    ensure_col("cash_app_invoices", "comments", "TEXT")        # comentario por factura (punto 7)
    ensure_col("cash_app_withholdings", "comments", "TEXT")    # comentario por retencion (punto 7)
    ensure_col("withholdings", "custom_bank_name", "TEXT")
    # adjuntos / soportes por cash app (punto 10)
    c.execute("""
        CREATE TABLE IF NOT EXISTS cash_app_attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cash_app_id INTEGER NOT NULL,
            filename TEXT,
            stored_name TEXT,
            size INTEGER,
            uploaded_by INTEGER,
            uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(cash_app_id) REFERENCES cash_applications(id) ON DELETE CASCADE
        )
    """)
    # versiones / snapshots del cash app (Fase 6)
    c.execute("""
        CREATE TABLE IF NOT EXISTS cash_app_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cash_app_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            ts TEXT DEFAULT CURRENT_TIMESTAMP,
            user_id INTEGER,
            user_name TEXT,
            action TEXT,
            state TEXT,
            data TEXT
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_cav ON cash_app_versions(cash_app_id, version)")
    conn.commit()

    # sembrar campos por defecto si la tabla esta vacia
    n = c.execute("SELECT COUNT(*) FROM bank_account_fields").fetchone()[0]
    if n == 0:
        for i, key in enumerate(DEFAULT_ACCOUNT_FIELDS):
            c.execute("INSERT INTO bank_account_fields (field_key, label, position) VALUES (?,?,?)",
                      (key, ACCOUNT_FIELD_LABELS.get(key, key), i))
        conn.commit()
    # asegurar que existe el campo custom_bank_name en el catalogo de cuentas (punto 3)
    has_cbn = c.execute(
        "SELECT COUNT(*) FROM bank_account_fields WHERE field_key='custom_bank_name'").fetchone()[0]
    if not has_cbn:
        pos = c.execute("SELECT COALESCE(MAX(position),0)+1 FROM bank_account_fields").fetchone()[0]
        c.execute("INSERT INTO bank_account_fields (field_key, label, position) VALUES (?,?,?)",
                  ("custom_bank_name", "Custom Bank Name", pos))
        conn.commit()
    conn.close()


# ---------------- campos del catalogo de cuentas ----------------

def list_account_fields():
    conn = get_conn()
    rows = conn.execute(
        "SELECT field_key, label FROM bank_account_fields ORDER BY position, field_key").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_account_field(field_key, label):
    field_key = field_key.strip().lower().replace(" ", "_")
    if not field_key:
        return False
    conn = get_conn()
    pos = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM bank_account_fields").fetchone()[0]
    conn.execute("INSERT OR IGNORE INTO bank_account_fields (field_key, label, position) VALUES (?,?,?)",
                 (field_key, label.strip() or field_key, pos))
    conn.commit()
    conn.close()
    return True


def delete_account_field(field_key):
    conn = get_conn()
    conn.execute("DELETE FROM bank_account_fields WHERE field_key = ?", (field_key,))
    conn.commit()
    conn.close()


# ---------------- cuentas bancarias ----------------

def list_bank_accounts():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM bank_accounts ORDER BY bank_account").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = {"id": r["id"], "bank_account": r["bank_account"]}
        d.update(json.loads(r["data"] or "{}"))
        out.append(d)
    return out


def get_bank_account(bank_account):
    conn = get_conn()
    r = conn.execute("SELECT * FROM bank_accounts WHERE bank_account = ?", (bank_account,)).fetchone()
    conn.close()
    if not r:
        return None
    d = {"id": r["id"], "bank_account": r["bank_account"]}
    d.update(json.loads(r["data"] or "{}"))
    return d


def upsert_bank_account(bank_account, data, account_id=None):
    """Crea o actualiza una cuenta. data es dict de campo->valor (max 254 c/u)."""
    bank_account = (bank_account or "").strip()
    if not bank_account:
        return None, "El campo Bank Account es obligatorio y único"
    # truncar valores a 254
    clean = {k: (str(v)[:254] if v is not None else "") for k, v in (data or {}).items()
             if k != "bank_account"}
    conn = get_conn()
    try:
        if account_id:
            # actualizar; si cambia el bank_account verificar unicidad
            ex = conn.execute("SELECT id FROM bank_accounts WHERE bank_account = ? AND id != ?",
                              (bank_account, account_id)).fetchone()
            if ex:
                conn.close()
                return None, "Ya existe otra cuenta con ese Bank Account"
            conn.execute(
                "UPDATE bank_accounts SET bank_account=?, data=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (bank_account, json.dumps(clean), account_id))
            conn.commit(); rid = account_id
        else:
            ex = conn.execute("SELECT id FROM bank_accounts WHERE bank_account = ?",
                              (bank_account,)).fetchone()
            if ex:
                conn.close()
                return None, "Ya existe una cuenta con ese Bank Account"
            cur = conn.execute("INSERT INTO bank_accounts (bank_account, data) VALUES (?,?)",
                               (bank_account, json.dumps(clean)))
            conn.commit(); rid = cur.lastrowid
        conn.close()
        return rid, None
    except sqlite3.IntegrityError:
        conn.close()
        return None, "Ya existe una cuenta con ese Bank Account"


def delete_bank_account(account_id):
    conn = get_conn()
    conn.execute("DELETE FROM bank_accounts WHERE id = ?", (account_id,))
    conn.commit()
    conn.close()


def import_bank_accounts(rows):
    """Importa una lista de dicts. Cada dict debe traer 'bank_account'.
    Devuelve (creadas, actualizadas, errores)."""
    creadas = actualizadas = 0
    errores = []
    for row in rows:
        ba = (row.get("bank_account") or "").strip()
        if not ba:
            errores.append("fila sin bank_account"); continue
        existing = get_bank_account(ba)
        data = {k: v for k, v in row.items() if k != "bank_account"}
        rid, err = upsert_bank_account(ba, data, existing["id"] if existing else None)
        if err:
            errores.append(f"{ba}: {err}")
        elif existing:
            actualizadas += 1
        else:
            creadas += 1
    return creadas, actualizadas, errores


# ---------------- retenciones (catalogo) ----------------

def list_withholdings(business_unit=None):
    conn = get_conn()
    if business_unit:
        rows = conn.execute(
            "SELECT * FROM withholdings WHERE business_unit = ? ORDER BY wh_description",
            (business_unit,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM withholdings ORDER BY business_unit, wh_description").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_withholding(data, wh_id=None):
    fields = ("wh_gl_account", "wh_alt_account", "wh_description", "wh_short_description", "business_unit")
    vals = [str(data.get(f, "") or "")[:254] for f in fields]
    conn = get_conn()
    if wh_id:
        conn.execute(f"""UPDATE withholdings SET wh_gl_account=?, wh_alt_account=?, wh_description=?,
                     wh_short_description=?, business_unit=? WHERE id=?""", (*vals, wh_id))
        conn.commit(); rid = wh_id
    else:
        cur = conn.execute(f"""INSERT INTO withholdings
                     (wh_gl_account, wh_alt_account, wh_description, wh_short_description, business_unit)
                     VALUES (?,?,?,?,?)""", vals)
        conn.commit(); rid = cur.lastrowid
    conn.close()
    return rid


def delete_withholding(wh_id):
    conn = get_conn()
    conn.execute("DELETE FROM withholdings WHERE id = ?", (wh_id,))
    conn.commit()
    conn.close()


def withholding_business_units():
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT business_unit FROM withholdings WHERE business_unit != '' ORDER BY business_unit").fetchall()
    conn.close()
    return [r["business_unit"] for r in rows]


# ---------------- cash applications ----------------

def create_cash_app(d, created_by):
    """d: {transaction_id, transaction_amount, bank_account, client, project,
           comments, amount, adjustment,
           invoices:[{document_number,total_with_vat,comments}],
           withholdings:[{withholding_id, wh_label, amount, comments}],
           snapshot:{...}}"""
    conn = get_conn()
    cur = conn.execute("""
        INSERT INTO cash_applications
          (transaction_id, transaction_amount, bank_account, client, project, comments,
           amount, adjustment, state, created_by, snapshot)
        VALUES (?,?,?,?,?,?,?,?, 'draft', ?, ?)
    """, (d.get("transaction_id"), _num(d.get("transaction_amount")), d.get("bank_account", ""),
          d.get("client", ""), d.get("project", ""), d.get("comments", ""),
          _num(d.get("amount")), _num(d.get("adjustment")),
          created_by, json.dumps(d.get("snapshot", {}))))
    ca_id = cur.lastrowid
    _save_lines(conn, ca_id, d)
    conn.commit()
    conn.close()
    return ca_id


def update_cash_app(ca_id, d, user):
    conn = get_conn()
    row = conn.execute("SELECT * FROM cash_applications WHERE id=?", (ca_id,)).fetchone()
    if not row:
        conn.close(); return False, "No encontrado"
    conn.execute("""
        UPDATE cash_applications SET bank_account=?, client=?, project=?, comments=?,
               amount=?, adjustment=?, transaction_amount=?, updated_at=CURRENT_TIMESTAMP WHERE id=?
    """, (d.get("bank_account", ""), d.get("client", ""), d.get("project", ""),
          d.get("comments", ""), _num(d.get("amount")), _num(d.get("adjustment")),
          _num(d.get("transaction_amount")), ca_id))
    conn.execute("DELETE FROM cash_app_invoices WHERE cash_app_id=?", (ca_id,))
    conn.execute("DELETE FROM cash_app_withholdings WHERE cash_app_id=?", (ca_id,))
    _save_lines(conn, ca_id, d)
    conn.commit()
    conn.close()
    return True, None


def _save_lines(conn, ca_id, d):
    for inv in d.get("invoices", []):
        dn = str(inv.get("document_number") or "").strip()
        tv = str(inv.get("total_with_vat") or "").strip()
        cm = str(inv.get("comments") or "").strip()
        if dn or tv or cm:
            conn.execute(
                "INSERT INTO cash_app_invoices (cash_app_id, document_number, total_with_vat, comments) VALUES (?,?,?,?)",
                (ca_id, dn[:254], tv[:254], cm[:254]))
    for wh in d.get("withholdings", []):
        if wh.get("withholding_id") or wh.get("amount") or wh.get("comments"):
            conn.execute(
                "INSERT INTO cash_app_withholdings (cash_app_id, withholding_id, wh_label, amount, comments) VALUES (?,?,?,?,?)",
                (ca_id, wh.get("withholding_id"), str(wh.get("wh_label") or "")[:254],
                 str(wh.get("amount") if wh.get("amount") is not None else "")[:254],
                 str(wh.get("comments") or "")[:254]))


def validate_amount(d):
    """Valida: monto_transaccion == suma_facturas - suma_retenciones + ajuste.
    Devuelve (ok, mensaje, calculado, esperado)."""
    def num(v):
        try:
            return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
        except (ValueError, TypeError):
            return 0.0
    tx_amount = num(d.get("transaction_amount"))
    sum_inv = sum(num(i.get("total_with_vat")) for i in d.get("invoices", []))
    # punto 7: las retenciones se capturan en positivo pero SIEMPRE restan
    sum_wh = sum(abs(num(w.get("amount"))) for w in d.get("withholdings", []))
    adj = num(d.get("adjustment"))
    calc = sum_inv - sum_wh + adj
    diff = round(tx_amount - calc, 2)
    ok = abs(diff) < 0.01
    msg = ("Calza" if ok else
           f"No calza por {diff:,.2f}: facturas {sum_inv:,.2f} − retenciones {sum_wh:,.2f} + ajuste {adj:,.2f} = {calc:,.2f}, vs monto transacción {tx_amount:,.2f}")
    return ok, msg, calc, tx_amount


def _num(v):
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None


def get_cash_app(ca_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM cash_applications WHERE id=?", (ca_id,)).fetchone()
    if not r:
        conn.close(); return None
    d = dict(r)
    d["snapshot"] = json.loads(r["snapshot"] or "{}")
    d["invoices"] = [dict(x) for x in conn.execute(
        "SELECT * FROM cash_app_invoices WHERE cash_app_id=?", (ca_id,)).fetchall()]
    d["withholdings"] = [dict(x) for x in conn.execute(
        "SELECT * FROM cash_app_withholdings WHERE cash_app_id=?", (ca_id,)).fetchall()]
    d["attachments"] = [dict(x) for x in conn.execute(
        "SELECT * FROM cash_app_attachments WHERE cash_app_id=?", (ca_id,)).fetchall()]
    d["total_invoices"] = sum(_num(x.get("total_with_vat")) or 0 for x in d["invoices"])
    d["total_withholdings"] = sum(abs(_num(x.get("amount")) or 0) for x in d["withholdings"])
    conn.close()
    return d


def list_cash_apps(state=None, account_filter_sql="1=1", account_params=None):
    """Lista cash apps, opcionalmente por estado. account_filter_sql limita por
    las cuentas accesibles del usuario (sobre bank_account)."""
    account_params = account_params or []
    conn = get_conn()
    q = "SELECT * FROM cash_applications WHERE 1=1"
    params = []
    if state:
        q += " AND state = ?"; params.append(state)
    q += " ORDER BY updated_at DESC, id DESC LIMIT 2000"
    rows = conn.execute(q, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["snapshot"] = json.loads(r["snapshot"] or "{}")
        # totales por cash app (punto 11)
        inv = conn.execute(
            "SELECT total_with_vat FROM cash_app_invoices WHERE cash_app_id=?", (r["id"],)).fetchall()
        wh = conn.execute(
            "SELECT amount FROM cash_app_withholdings WHERE cash_app_id=?", (r["id"],)).fetchall()
        d["n_invoices"] = len(inv)
        d["n_wh"] = len(wh)
        d["total_invoices"] = sum(_num(x["total_with_vat"]) or 0 for x in inv)
        d["total_withholdings"] = sum(abs(_num(x["amount"]) or 0) for x in wh)
        d["adjustment"] = r["adjustment"] or 0
        d["n_attachments"] = conn.execute(
            "SELECT COUNT(*) FROM cash_app_attachments WHERE cash_app_id=?", (r["id"],)).fetchone()[0]
        out.append(d)
    conn.close()
    return out


def set_state(ca_id, new_state, user, comments=None):
    """Cambia el estado y registra quien lo hizo."""
    conn = get_conn()
    if new_state == "review":
        conn.execute("UPDATE cash_applications SET state='review', updated_at=CURRENT_TIMESTAMP WHERE id=?", (ca_id,))
    elif new_state == "approved":
        conn.execute("UPDATE cash_applications SET state='approved', reviewed_by=?, review_comments=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (user["id"], comments or "", ca_id))
    elif new_state == "rejected":
        conn.execute("UPDATE cash_applications SET state='rejected', reviewed_by=?, review_comments=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (user["id"], comments or "", ca_id))
    elif new_state == "processed":
        conn.execute("UPDATE cash_applications SET state='processed', processed_by=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (user["id"], ca_id))
    else:
        conn.execute("UPDATE cash_applications SET state=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (new_state, ca_id))
    conn.commit()
    conn.close()


def delete_cash_app(ca_id):
    conn = get_conn()
    conn.execute("DELETE FROM cash_applications WHERE id=?", (ca_id,))
    conn.execute("DELETE FROM cash_app_invoices WHERE cash_app_id=?", (ca_id,))
    conn.execute("DELETE FROM cash_app_withholdings WHERE cash_app_id=?", (ca_id,))
    conn.commit()
    conn.close()


def cashapp_stats():
    conn = get_conn()
    rows = conn.execute("SELECT state, COUNT(*) n FROM cash_applications GROUP BY state").fetchall()
    conn.close()
    counts = {s: 0 for s in STATES}
    for r in rows:
        counts[r["state"]] = r["n"]
    return counts


def cash_apps_for_transaction(tx_id):
    """Devuelve los cash apps asociados a un movimiento (puede haber varios)."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, state, amount, client, project FROM cash_applications WHERE transaction_id = ? ORDER BY id",
        (tx_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def transaction_ca_map():
    """Mapa {transaction_id: [{id, state}]} para anotar la busqueda y poder
    abrir el cash app relacionado desde los resultados."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, transaction_id, state FROM cash_applications WHERE transaction_id IS NOT NULL ORDER BY id").fetchall()
    conn.close()
    m = {}
    for r in rows:
        m.setdefault(r["transaction_id"], []).append({"id": r["id"], "state": r["state"]})
    return m


def tracking_summary(access_where="1=1", access_params=None):
    """Resumen de seguimiento: cruza movimientos (con su acceso) y cash apps.
    Devuelve totales de movimientos sin identificar / identificados, y
    cuantos cash apps hay en cada estado."""
    access_params = access_params or []
    conn = get_conn()
    c = conn.cursor()
    w = " WHERE " + access_where
    total_tx = c.execute("SELECT COUNT(*) FROM transactions" + w, access_params).fetchone()[0]
    identified = c.execute("SELECT COUNT(*) FROM transactions" + w + " AND identified = 1",
                           access_params).fetchone()[0]
    not_identified = total_tx - identified
    # cash apps por estado (no dependen del acceso a la transaccion; se listan todos)
    ca_rows = c.execute("SELECT state, COUNT(*) n FROM cash_applications GROUP BY state").fetchall()
    by_state = {s: 0 for s in STATES}
    for r in ca_rows:
        by_state[r["state"]] = r["n"]
    # movimientos identificados que aun no tienen cash app
    with_ca = c.execute("""
        SELECT COUNT(DISTINCT t.id) FROM transactions t
        WHERE """ + access_where + """ AND t.identified = 1
          AND EXISTS (SELECT 1 FROM cash_applications ca WHERE ca.transaction_id = t.id)
    """, access_params).fetchone()[0]
    conn.close()
    return {
        "total_transactions": total_tx,
        "not_identified": not_identified,
        "identified": identified,
        "identified_with_cashapp": with_ca,
        "identified_without_cashapp": identified - with_ca,
        "cashapps_by_state": by_state,
    }


def generate_missing_accounts(detected_accounts):
    """Punto 6: para cada (bank_account, hints) detectado en los movimientos que
    no exista en el catalogo, crea un registro EN BLANCO (solo con datos basicos
    que vengan de la fuente) para que se vea cuales faltan por completar.
    detected_accounts: lista de dict {bank_account, bank_name, currency, country}.
    Devuelve cuantas se crearon."""
    created = 0
    for acc in detected_accounts:
        ba = (acc.get("bank_account") or "").strip()
        if not ba:
            continue
        if get_bank_account(ba):
            continue
        # crear en blanco con lo poco que sabemos de la fuente
        data = {}
        if acc.get("bank_name"):
            data["bank_name"] = acc["bank_name"][:254]
        if acc.get("currency"):
            data["currency"] = acc["currency"][:254]
        if acc.get("country"):
            data["country"] = acc["country"][:254]
        rid, err = upsert_bank_account(ba, data)
        if rid:
            created += 1
    return created


def detected_accounts_status(detected):
    """Devuelve la lista de cuentas detectadas en movimientos con flag de si ya
    existen en el catalogo y si estan 'completas' (tienen business_unit)."""
    out = []
    for acc in detected:
        ba = (acc.get("bank_account") or "").strip()
        if not ba:
            continue
        cat = get_bank_account(ba)
        out.append({
            "bank_account": ba,
            "in_catalog": bool(cat),
            "has_business_unit": bool(cat and cat.get("business_unit")),
            "bank_name": (cat.get("bank_name") if cat else acc.get("bank_name")) or "",
            "currency": (cat.get("currency") if cat else acc.get("currency")) or "",
        })
    return out


# ---------------- adjuntos / soportes (punto 10) ----------------

def add_attachment(ca_id, filename, stored_name, size, user_id):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO cash_app_attachments (cash_app_id, filename, stored_name, size, uploaded_by) VALUES (?,?,?,?,?)",
        (ca_id, filename, stored_name, size, user_id))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def list_attachments(ca_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM cash_app_attachments WHERE cash_app_id=? ORDER BY id", (ca_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_attachment(att_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM cash_app_attachments WHERE id=?", (att_id,)).fetchone()
    conn.close()
    return dict(r) if r else None


def delete_attachment(att_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM cash_app_attachments WHERE id=?", (att_id,)).fetchone()
    if r:
        conn.execute("DELETE FROM cash_app_attachments WHERE id=?", (att_id,))
        conn.commit()
    conn.close()
    return dict(r) if r else None


# ---------------- versionado de cash app (Fase 6) ----------------

def save_version(ca_id, action, user):
    """Guarda un snapshot completo del cash app como nueva versión."""
    ca = get_cash_app(ca_id)
    if not ca:
        return
    conn = get_conn()
    nextv = conn.execute(
        "SELECT COALESCE(MAX(version),0)+1 FROM cash_app_versions WHERE cash_app_id=?",
        (ca_id,)).fetchone()[0]
    uid = user.get("id") if isinstance(user, dict) else None
    uname = (user.get("display_name") or user.get("username")) if isinstance(user, dict) else "sistema"
    snap = {
        "client": ca.get("client"), "project": ca.get("project"), "comments": ca.get("comments"),
        "bank_account": ca.get("bank_account"), "amount": ca.get("amount"),
        "adjustment": ca.get("adjustment"), "transaction_amount": ca.get("transaction_amount"),
        "state": ca.get("state"),
        "invoices": ca.get("invoices", []), "withholdings": ca.get("withholdings", []),
        "total_invoices": ca.get("total_invoices"), "total_withholdings": ca.get("total_withholdings"),
    }
    conn.execute("""INSERT INTO cash_app_versions (cash_app_id, version, user_id, user_name, action, state, data)
                    VALUES (?,?,?,?,?,?,?)""",
                 (ca_id, nextv, uid, uname, action, ca.get("state"), json.dumps(snap, ensure_ascii=False, default=str)))
    conn.commit()
    conn.close()
    return nextv


def list_versions(ca_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, version, ts, user_name, action, state FROM cash_app_versions WHERE cash_app_id=? ORDER BY version DESC",
        (ca_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_version(version_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM cash_app_versions WHERE id=?", (version_id,)).fetchone()
    conn.close()
    if not r:
        return None
    d = dict(r)
    d["data"] = json.loads(d["data"] or "{}")
    return d
