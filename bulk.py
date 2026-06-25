"""
Carga y descarga masiva de catálogos (Fase 3).
Genera CSV (se abre en Excel), plantillas vacías, e importa con upsert.

Catálogos soportados:
  - bank_accounts : clave = bank_account ; columnas dinámicas del catálogo
  - withholdings  : clave = wh_gl_account + business_unit
  - tracking_statuses : clave = label
  - groups        : clave = name ; columna accounts (separadas por ;)
  - users         : clave = username ; columnas display_name, roles (;), password
"""
import csv
import io

import db
import cashapp_db
import auth_db


# ---- definición de columnas por catálogo ----

def _account_columns():
    cols = ["bank_account"]
    for f in cashapp_db.list_account_fields():
        if f["field_key"] != "bank_account":
            cols.append(f["field_key"])
    return cols

WH_COLUMNS = ["wh_gl_account", "wh_alt_account", "wh_description", "wh_short_description", "business_unit"]
STATUS_COLUMNS = ["label", "color"]
GROUP_COLUMNS = ["name", "accounts"]      # accounts separadas por ;
USER_COLUMNS = ["username", "display_name", "roles", "password"]   # roles separados por ;


def columns_for(catalog):
    if catalog == "bank_accounts": return _account_columns()
    if catalog == "withholdings": return WH_COLUMNS
    if catalog == "tracking_statuses": return STATUS_COLUMNS
    if catalog == "groups": return GROUP_COLUMNS
    if catalog == "users": return USER_COLUMNS
    return []


# ---- export ----

def export_rows(catalog):
    """Devuelve (columnas, filas) con los datos actuales del catálogo."""
    cols = columns_for(catalog)
    rows = []
    if catalog == "bank_accounts":
        for a in cashapp_db.list_bank_accounts():
            rows.append([a.get(c, "") for c in cols])
    elif catalog == "withholdings":
        for w in cashapp_db.list_withholdings():
            rows.append([w.get(c, "") for c in cols])
    elif catalog == "tracking_statuses":
        for s in db.list_tracking_statuses():
            rows.append([s.get("label", ""), s.get("color", "")])
    elif catalog == "groups":
        for g in auth_db.list_groups():
            rows.append([g.get("name", ""), ";".join(g.get("accounts", []))])
    elif catalog == "users":
        for u in auth_db.list_users():
            roles = ";".join(u.get("roles", []))
            rows.append([u.get("username", ""), u.get("display_name", ""), roles, ""])
    return cols, rows


def to_csv(catalog, with_data=True):
    cols, rows = export_rows(catalog) if with_data else (columns_for(catalog), [])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


# ---- import (upsert) ----

def import_csv(catalog, text):
    """Importa filas desde CSV. Inserta nuevos y actualiza existentes por la
    clave del catálogo. Devuelve {created, updated, errors:[...]}"""
    text = text.lstrip("\ufeff")  # quitar BOM si viene de Excel
    reader = csv.DictReader(io.StringIO(text))
    created = updated = 0
    errors = []
    for i, row in enumerate(reader, start=2):  # fila 1 = encabezados
        row = { (k or "").strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() }
        try:
            res = _import_one(catalog, row)
            if res == "created": created += 1
            elif res == "updated": updated += 1
        except Exception as e:
            errors.append(f"Fila {i}: {e}")
    return {"created": created, "updated": updated, "errors": errors}


def _import_one(catalog, row):
    if catalog == "bank_accounts":
        ba = (row.get("bank_account") or "").strip()
        if not ba: raise ValueError("bank_account vacío")
        existing = cashapp_db.get_bank_account(ba)
        data = {k: v for k, v in row.items() if k != "bank_account" and v != ""}
        cashapp_db.upsert_bank_account(ba, data, existing["id"] if existing else None)
        return "updated" if existing else "created"

    if catalog == "withholdings":
        gl = (row.get("wh_gl_account") or "").strip()
        bu = (row.get("business_unit") or "").strip()
        if not gl: raise ValueError("wh_gl_account vacío")
        match = None
        for w in cashapp_db.list_withholdings():
            if str(w.get("wh_gl_account", "")) == gl and str(w.get("business_unit", "")) == bu:
                match = w; break
        cashapp_db.save_withholding(row, match["id"] if match else None)
        return "updated" if match else "created"

    if catalog == "tracking_statuses":
        label = (row.get("label") or "").strip()
        if not label: raise ValueError("label vacío")
        existing = next((s for s in db.list_tracking_statuses()
                         if s["label"].lower() == label.lower()), None)
        if existing:
            return "updated"  # los estados no se editan vía bulk, se omiten si ya existen
        ok, err = db.add_tracking_status("", label, row.get("color", "draft") or "draft")
        if not ok: raise ValueError(err)
        return "created"

    if catalog == "groups":
        name = (row.get("name") or "").strip()
        if not name: raise ValueError("name vacío")
        accounts = [a.strip() for a in (row.get("accounts") or "").split(";") if a.strip()]
        existing = next((g for g in auth_db.list_groups() if g["name"].lower() == name.lower()), None)
        auth_db.save_group(name, accounts, existing["id"] if existing else None)
        return "updated" if existing else "created"

    if catalog == "users":
        username = (row.get("username") or "").strip()
        if not username: raise ValueError("username vacío")
        display = (row.get("display_name") or username).strip()
        roles = [r.strip() for r in (row.get("roles") or "").split(";") if r.strip()]
        roles = [r for r in roles if r in auth_db.ROLES]
        existing = next((u for u in auth_db.list_users() if u["username"].lower() == username.lower()), None)
        if existing:
            auth_db.set_roles(existing["id"], roles)
            if row.get("display_name"):
                auth_db.update_display_name(existing["id"], display) if hasattr(auth_db, "update_display_name") else None
            return "updated"
        pwd = (row.get("password") or "changeme123").strip()
        auth_db.create_user(username, display, pwd, roles)
        return "created"

    raise ValueError("catálogo desconocido")
