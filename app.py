"""
Centro de Busqueda Bancaria - backend FastAPI.
Sirve el frontend y la API en localhost:8000.

Novedades:
  - Login real por usuario (cookie de sesion). Cada usuario ve solo sus cuentas.
  - Modulo admin: gestionar usuarios, asignaciones (cuenta/banco/pais) y grupos.
  - Dashboard: resumen por cuenta, banco, moneda y serie temporal.
  - Filtros por columna en la busqueda.

Usuario inicial: admin / admin  (cambialo al entrar).
"""
import io
import csv
import uuid
import shutil
from pathlib import Path

import pdfplumber
from fastapi import FastAPI, UploadFile, File, Query, Request, Form, Cookie
from fastapi.responses import (HTMLResponse, FileResponse, StreamingResponse,
                               JSONResponse, RedirectResponse)

import db
import auth_db
import cashapp_db
import audit
import bulk
import reports
import notifs
import tickets
from parsers.registry import get_parser, get_excel_parser
from evidence_gen import render_evidence

BASE = Path(__file__).parent
UPLOAD_DIR = BASE / "uploads"
EVIDENCE_DIR = BASE / "evidence"
ATTACH_DIR = BASE / "attachments"

app = FastAPI(title="Centro de Busqueda Bancaria")
db.init_db()
auth_db.init_auth()
cashapp_db.init_cashapp()
audit.init_audit()
notifs.init_notifs()
tickets.init_tickets()

from fastapi.staticfiles import StaticFiles
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


# ----------------- helpers de autenticacion -----------------

def current_user(session: str | None):
    return auth_db.user_from_token(session)


def require_user(session):
    u = current_user(session)
    if not u:
        return None
    return u


def require_role(session, role):
    """Devuelve el usuario si tiene el rol (admin siempre pasa), o None."""
    u = current_user(session)
    if not u:
        return None
    if auth_db.has_role(u, role):
        return u
    return None


def access_for(user):
    return auth_db.accessible_filter(user)


# ----------------- paginas -----------------

@app.get("/", response_class=HTMLResponse)
def index(session: str | None = Cookie(default=None)):
    if not current_user(session):
        return RedirectResponse("/login")
    return (BASE / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return (BASE / "static" / "login.html").read_text(encoding="utf-8")


@app.post("/api/login")
def api_login(username: str = Form(...), password: str = Form(...)):
    u = auth_db.get_user_by_name(username.strip())
    if not u or not auth_db.verify_password(password, u["password_hash"]):
        return JSONResponse({"error": "Usuario o contraseña incorrectos"}, status_code=401)
    token = auth_db.create_session(u["id"])
    roles = auth_db.get_roles(u["id"])
    resp = JSONResponse({"ok": True, "is_admin": bool(u["is_admin"]),
                         "roles": roles, "display_name": u["display_name"]})
    resp.set_cookie("session", token, httponly=True, samesite="lax", max_age=60*60*12)
    return resp


@app.post("/api/logout")
def api_logout(session: str | None = Cookie(default=None)):
    if session:
        auth_db.destroy_session(session)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("session")
    return resp


@app.get("/api/me")
def api_me(session: str | None = Cookie(default=None)):
    u = current_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    roles = auth_db.get_roles(u["id"])
    return {"id": u["id"], "username": u["username"],
            "display_name": u["display_name"], "is_admin": bool(u["is_admin"]),
            "roles": roles}


@app.post("/api/change-password")
def api_change_password(new_password: str = Form(...),
                        session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    if len(new_password) < 4:
        return JSONResponse({"error": "La contraseña debe tener al menos 4 caracteres"},
                            status_code=400)
    auth_db.update_password(u["id"], new_password)
    return {"ok": True}


# ----------------- carga / extraccion (admin o tesoreria) -----------------

@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...),
                 session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not (auth_db.has_role(u, "tesoreria") or auth_db.has_role(u, "admin")):
        return JSONResponse({"error": "Solo Tesorería o un administrador puede cargar archivos"},
                            status_code=403)
    UPLOAD_DIR.mkdir(exist_ok=True)
    results = []
    for f in files:
        dest = UPLOAD_DIR / f.filename
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        batch_id = uuid.uuid4().hex
        info = {"file": f.filename, "bank": None, "extracted": 0,
                "duplicates": 0, "error": None, "batch_id": batch_id}
        try:
            if f.filename.lower().endswith(".pdf"):
                info.update(_process_pdf(dest, f.filename, batch_id))
            elif f.filename.lower().endswith((".xlsx", ".xls")):
                info.update(_process_excel(dest, f.filename, batch_id))
            elif f.filename.lower().endswith(".csv"):
                info["error"] = "CSV: parser pendiente para este banco"
            else:
                info["error"] = "Tipo de archivo no soportado"
        except Exception as e:
            info["error"] = str(e)
        info["batch_id"] = batch_id
        # registrar en la biblioteca de archivos y en auditoria
        db.record_file(batch_id, f.filename, info.get("bank"), info.get("extracted", 0),
                       info.get("duplicates", 0), info.get("error"), u["id"])
        audit.log(u, "file", batch_id, "upload",
                  {"file": f.filename, "bank": info.get("bank"),
                   "extracted": info.get("extracted"), "error": info.get("error")})
        results.append(info)
    return {"results": results}


def _process_pdf(path: Path, filename: str, batch_id: str = "") -> dict:
    with pdfplumber.open(path) as pdf:
        first_text = pdf.pages[0].extract_text() or ""
        parser = get_parser(filename, first_text)
        if parser is None:
            return {"bank": None, "extracted": 0, "duplicates": 0,
                    "error": "Banco no reconocido (parser pendiente)"}
        txs = parser.parse(pdf, filename)

    extracted = dups = 0
    for tx in txs:
        d = tx.to_dict()
        d["batch_id"] = batch_id
        d["is_duplicate"] = db.hash_exists(tx.dup_hash)
        if d["is_duplicate"]:
            dups += 1
        tx_key = uuid.uuid4().hex[:12]
        try:
            row_img, page_img = render_evidence(
                str(path), tx.page, tx.bbox_top, tx.bbox_bottom, tx_key)
            d["evidence_row"] = row_img
            d["evidence_page"] = page_img
        except Exception:
            d["evidence_row"] = d["evidence_page"] = ""
        db.insert_transaction(d)
        extracted += 1
    return {"bank": parser.bank_code, "extracted": extracted,
            "duplicates": dups, "error": None}


def _process_excel(path: Path, filename: str, batch_id: str = "") -> dict:
    # leer un encabezado amplio para detectar el formato por contenido
    head = ""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        parts = []
        for ws in wb.worksheets:
            parts.append(ws.title)
            for row in ws.iter_rows(max_row=12, values_only=True):
                for c in row:
                    if c is not None:
                        parts.append(str(c))
        head = " ".join(parts)
        wb.close()
    except Exception:
        head = ""
    parser = get_excel_parser(filename, head)
    if parser is None:
        return {"bank": None, "extracted": 0, "duplicates": 0,
                "error": "Excel no reconocido (parser pendiente)"}
    txs = parser.parse_excel(str(path), filename)
    extracted = dups = 0
    for tx in txs:
        d = tx.to_dict()
        d["batch_id"] = batch_id
        d["is_duplicate"] = db.hash_exists(tx.dup_hash)
        if d["is_duplicate"]:
            dups += 1
        d["evidence_row"] = ""
        d["evidence_page"] = ""
        db.insert_transaction(d)
        extracted += 1
    return {"bank": parser.bank_code, "extracted": extracted,
            "duplicates": dups, "error": None}


# ----------------- busqueda -----------------

def _collect_filters(**kw):
    f = {}
    for k, v in kw.items():
        if v not in (None, "", False):
            f[k] = v
    return f


@app.get("/api/search")
def api_search(
    request: Request,
    bank: str = "", account: str = "", currency: str = "", country: str = "",
    date_from: str = "", date_to: str = "", text: str = "",
    type: str = "", amount_min: float = Query(None), amount_max: float = Query(None),
    duplicates_only: bool = False, identified: str = "",
    custom_bank_name: str = "", cashapp_state: str = "", tracking_status: str = "",
    f_description: str = "", f_account: str = "", f_bank: str = "",
    debit_min: float = Query(None), debit_max: float = Query(None),
    credit_min: float = Query(None), credit_max: float = Query(None),
    group_id: int = Query(None),
    session: str | None = Cookie(default=None),
):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    filters = _collect_filters(
        bank=bank, account=account, currency=currency, country=country, date_from=date_from,
        date_to=date_to, text=text, type=type, amount_min=amount_min,
        amount_max=amount_max, duplicates_only=duplicates_only, identified=identified,
        f_description=f_description, f_account=f_account, f_bank=f_bank,
        debit_min=debit_min, debit_max=debit_max,
        credit_min=credit_min, credit_max=credit_max)
    if tracking_status:
        filters["tracking_status"] = tracking_status
    if group_id:
        for g in auth_db.list_groups():
            if g["id"] == group_id:
                filters["accounts"] = g["accounts"] or ["__none__"]
                break
    # mapa cuenta -> custom_bank_name del catalogo (punto 9)
    cbn_map = {a["bank_account"]: a.get("custom_bank_name", "")
               for a in cashapp_db.list_bank_accounts()}
    # filtro por custom bank name (punto 4): resolver a las cuentas del catalogo
    if custom_bank_name:
        accs = [ba for ba, cb in cbn_map.items() if (cb or "").strip() == custom_bank_name]
        if "accounts" in filters:
            filters["accounts"] = [a for a in filters["accounts"] if a in accs] or ["__none__"]
        else:
            filters["accounts"] = accs or ["__none__"]
    rows = db.search(filters, where, p)
    # anotar cada movimiento con sus cash apps (id+estado) y custom bank name
    ca_map = cashapp_db.transaction_ca_map()
    for r in rows:
        cas = ca_map.get(r["id"], [])
        r["cash_apps"] = cas                          # [{id, state}]
        r["cashapp_states"] = [c["state"] for c in cas]
        r["cashapp_count"] = len(cas)
        r["custom_bank_name"] = cbn_map.get(r.get("account"), "")
    # filtro por estado de cash app (punto 4)
    if cashapp_state:
        if cashapp_state == "none":
            rows = [r for r in rows if not r["cash_apps"]]
        else:
            rows = [r for r in rows if cashapp_state in r["cashapp_states"]]
    return {"results": rows, "tracking_statuses": db.list_tracking_statuses()}


@app.get("/api/stats")
def api_stats(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    return db.stats(where, p)


@app.get("/api/filters")
def api_filters(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    dv = db.distinct_values(where, p)
    # custom bank names disponibles desde el catalogo de cuentas (punto 4)
    cbns = sorted({a.get("custom_bank_name", "").strip()
                   for a in cashapp_db.list_bank_accounts()
                   if a.get("custom_bank_name", "").strip()})
    dv["custom_bank_names"] = cbns
    return dv


@app.get("/api/evidence/{tx_id}/{kind}")
def api_evidence(tx_id: int, kind: str, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    tx = db.get_one(tx_id)
    if not tx:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    # verificar que el usuario tiene acceso a esa transaccion
    where, p = access_for(u)
    allowed = db.search({"account": None}, where, p)
    if not u["is_admin"] and tx["id"] not in {t["id"] for t in allowed}:
        return JSONResponse({"error": "sin acceso"}, status_code=403)
    name = tx["evidence_row"] if kind == "row" else tx["evidence_page"]
    if not name:
        return JSONResponse({"error": "sin evidencia (archivo Excel)"}, status_code=404)
    return FileResponse(EVIDENCE_DIR / name, media_type="image/png")


@app.get("/api/export")
def api_export(
    bank: str = "", account: str = "", currency: str = "",
    date_from: str = "", date_to: str = "", text: str = "",
    type: str = "", amount_min: float = Query(None), amount_max: float = Query(None),
    duplicates_only: bool = False,
    f_description: str = "", f_account: str = "", f_bank: str = "",
    debit_min: float = Query(None), debit_max: float = Query(None),
    credit_min: float = Query(None), credit_max: float = Query(None),
    group_id: int = Query(None),
    session: str | None = Cookie(default=None),
):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    filters = _collect_filters(
        bank=bank, account=account, currency=currency, date_from=date_from,
        date_to=date_to, text=text, type=type, amount_min=amount_min,
        amount_max=amount_max, duplicates_only=duplicates_only,
        f_description=f_description, f_account=f_account, f_bank=f_bank,
        debit_min=debit_min, debit_max=debit_max,
        credit_min=credit_min, credit_max=credit_max)
    if group_id:
        for g in auth_db.list_groups():
            if g["id"] == group_id:
                filters["accounts"] = g["accounts"] or ["__none__"]
                break
    rows = db.search(filters, where, p)
    buf = io.StringIO()
    cols = ["bank", "account", "currency", "date", "description", "debit",
            "credit", "balance", "counterparty", "source_file", "is_duplicate"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=movimientos.csv"})


# ----------------- dashboard -----------------

@app.get("/api/dashboard")
def api_dashboard(
    accounts: str = "", group_id: int = Query(None),
    date_from: str = "", date_to: str = "",
    session: str | None = Cookie(default=None),
):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    acc_list = None
    if group_id:
        for g in auth_db.list_groups():
            if g["id"] == group_id:
                acc_list = g["accounts"]; break
    elif accounts:
        acc_list = [a for a in accounts.split(",") if a]
    return db.dashboard_summary(where, p, accounts=acc_list,
                                date_from=date_from or None, date_to=date_to or None)


# ----------------- admin: usuarios -----------------

def _admin(session):
    u = require_user(session)
    if not u or not u["is_admin"]:
        return None
    return u


@app.get("/api/admin/users")
def admin_users(session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    users = auth_db.list_users()
    for usr in users:
        usr["assignments"] = auth_db.get_assignments(usr["id"])
    return {"users": users,
            "available_roles": [{"key": r, "label": auth_db.ROLE_LABELS[r]} for r in auth_db.ROLES]}


@app.post("/api/admin/users")
async def admin_create_user(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    username = (body.get("username") or "").strip()
    if not username:
        return JSONResponse({"error": "Falta el usuario"}, status_code=400)
    if auth_db.get_user_by_name(username):
        return JSONResponse({"error": "Ese usuario ya existe"}, status_code=400)
    roles = [r for r in body.get("roles", []) if r in auth_db.ROLES]
    uid = auth_db.create_user(username, (body.get("display_name") or username).strip(),
                              body.get("password") or "", roles)
    audit.log(current_user(session), "user", uid, "create", {"username": username, "roles": roles})
    return {"ok": True, "id": uid}


@app.post("/api/admin/users/{user_id}/roles")
async def admin_set_roles(user_id: int, request: Request,
                          session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    auth_db.set_roles(user_id, body.get("roles", []))
    audit.log(current_user(session), "user", user_id, "set_roles", {"roles": body.get("roles", [])})
    return {"ok": True}


@app.post("/api/admin/users/{user_id}/delete")
def admin_delete_user(user_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    ok = auth_db.delete_user(user_id)
    if not ok:
        return JSONResponse({"error": "No se puede borrar el último administrador"},
                            status_code=400)
    audit.log(current_user(session), "user", user_id, "delete", "")
    return {"ok": True}


@app.post("/api/admin/users/{user_id}/password")
def admin_reset_password(user_id: int, password: str = Form(...),
                         session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    auth_db.update_password(user_id, password)
    audit.log(current_user(session), "user", user_id, "reset_password", "")
    return {"ok": True}


@app.get("/api/admin/users/{user_id}/assignments")
def admin_get_assignments(user_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    return {"assignments": auth_db.get_assignments(user_id)}


@app.post("/api/admin/users/{user_id}/assignments")
async def admin_set_assignments(user_id: int, request: Request,
                                session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    items = body.get("assignments", [])
    auth_db.set_assignments(user_id, items)
    audit.log(current_user(session), "user", user_id, "set_assignments", {"count": len(items)})
    return {"ok": True}


# ----------------- admin: grupos -----------------

@app.get("/api/groups")
def get_groups(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    # grupos personalizados + automaticos (por banco y por moneda/pais accesibles)
    where, p = access_for(u)
    dv = db.distinct_values(where, p)
    auto = []
    for b in dv["banks"]:
        accs = [r["account"] for r in db.dashboard_summary(where, p)["by_account"]]
        auto.append({"id": None, "name": f"[Banco] {b}", "kind": "bank", "value": b})
    for cur in dv["currencies"]:
        auto.append({"id": None, "name": f"[Moneda] {cur}", "kind": "currency", "value": cur})
    return {"custom": auth_db.list_groups(), "auto": auto}


@app.post("/api/groups")
async def save_group(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    gid = auth_db.save_group(body["name"], body.get("accounts", []),
                             body.get("id"))
    return {"ok": True, "id": gid}


@app.post("/api/groups/{group_id}/delete")
def remove_group(group_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    auth_db.delete_group(group_id)
    return {"ok": True}


# ============================================================
#  MODULO CASH APPLICATION
# ============================================================

# ----------------- catalogo: cuentas bancarias -----------------

@app.get("/api/bank-accounts")
def get_bank_accounts(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"fields": cashapp_db.list_account_fields(),
            "accounts": cashapp_db.list_bank_accounts()}


@app.post("/api/bank-accounts")
async def save_bank_account(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "Solo un administrador puede editar el catálogo"}, status_code=403)
    u = current_user(session)
    body = await request.json()
    rid, err = cashapp_db.upsert_bank_account(
        body.get("bank_account", ""), body.get("data", {}), body.get("id"))
    if err:
        return JSONResponse({"error": err}, status_code=400)
    audit.log(u, "bank_account", body.get("bank_account", rid),
              "update" if body.get("id") else "create", {"fields": list((body.get("data") or {}).keys())})
    return {"ok": True, "id": rid}


@app.post("/api/bank-accounts/{account_id}/delete")
def remove_bank_account(account_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    cashapp_db.delete_bank_account(account_id)
    audit.log(u, "bank_account", account_id, "delete", "")
    return {"ok": True}


@app.post("/api/bank-accounts/import")
async def import_accounts(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    rows = body.get("rows", [])
    creadas, actualizadas, errores = cashapp_db.import_bank_accounts(rows)
    return {"ok": True, "created": creadas, "updated": actualizadas, "errors": errores}


@app.get("/api/bank-accounts/fields")
def get_account_fields(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"fields": cashapp_db.list_account_fields()}


@app.post("/api/bank-accounts/fields")
async def add_account_field(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    cashapp_db.add_account_field(body.get("field_key", ""), body.get("label", ""))
    return {"ok": True}


@app.post("/api/bank-accounts/fields/{field_key}/delete")
def del_account_field(field_key: str, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    cashapp_db.delete_account_field(field_key)
    return {"ok": True}


# ----------------- catalogo: retenciones (withholdings) -----------------

@app.get("/api/withholdings")
def get_withholdings(business_unit: str = "", session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"withholdings": cashapp_db.list_withholdings(business_unit or None),
            "business_units": cashapp_db.withholding_business_units()}


@app.post("/api/withholdings")
async def save_withholding_ep(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "Solo un administrador puede editar el catálogo"}, status_code=403)
    u = current_user(session)
    body = await request.json()
    rid = cashapp_db.save_withholding(body, body.get("id"))
    audit.log(u, "withholding", rid, "update" if body.get("id") else "create",
              {"description": body.get("wh_description"), "bu": body.get("business_unit")})
    return {"ok": True, "id": rid}


@app.post("/api/withholdings/{wh_id}/delete")
def remove_withholding(wh_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    cashapp_db.delete_withholding(wh_id)
    audit.log(u, "withholding", wh_id, "delete", "")
    return {"ok": True}


# ----------------- cash applications + workflow -----------------

def _can_edit_cashapp(u):
    return auth_db.has_role(u, "client_finance") or auth_db.has_role(u, "admin")


@app.get("/api/cash-apps")
def list_cash_apps_ep(state: str = "", session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    apps = cashapp_db.list_cash_apps(state or None)
    return {"cash_apps": apps, "stats": cashapp_db.cashapp_stats(),
            "states": [{"key": s, "label": cashapp_db.STATE_LABELS[s]} for s in cashapp_db.STATES]}


@app.get("/api/cash-apps/{ca_id}")
def get_cash_app_ep(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    ca = cashapp_db.get_cash_app(ca_id)
    if not ca:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    return ca


@app.post("/api/cash-apps")
async def create_cash_app_ep(request: Request, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "Solo Client Finance puede crear cash applications"}, status_code=403)
    body = await request.json()
    # punto 5: solo los créditos pueden tener cash application
    tx_id = body.get("transaction_id")
    if tx_id:
        tx = db.get_one(int(tx_id))
        if tx and not tx.get("credit"):
            return JSONResponse(
                {"error": "Solo los movimientos de crédito pueden tener cash application. Para débitos, usa 'cambiar estado' en la búsqueda."},
                status_code=400)
    ca_id = cashapp_db.create_cash_app(body, u["id"])
    ok, msg, calc, expected = cashapp_db.validate_amount(body)
    audit.log(u, "cash_app", ca_id, "create",
              {"client": body.get("client"), "bank_account": body.get("bank_account"),
               "amount_ok": ok})
    cashapp_db.save_version(ca_id, "create", u)
    return {"ok": True, "id": ca_id, "amount_ok": ok, "amount_msg": msg}


@app.post("/api/cash-apps/{ca_id}")
async def update_cash_app_ep(ca_id: int, request: Request, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "Solo Client Finance puede editar cash applications"}, status_code=403)
    body = await request.json()
    ok, err = cashapp_db.update_cash_app(ca_id, body, u)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    okv, msg, calc, expected = cashapp_db.validate_amount(body)
    audit.log(u, "cash_app", ca_id, "update", {"amount_ok": okv})
    cashapp_db.save_version(ca_id, "update", u)
    return {"ok": True, "amount_ok": okv, "amount_msg": msg}


@app.get("/api/cash-apps/{ca_id}/validate")
def validate_cash_app_ep(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    ca = cashapp_db.get_cash_app(ca_id)
    if not ca:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    ok, msg, calc, expected = cashapp_db.validate_amount(ca)
    return {"ok": ok, "message": msg, "calculated": calc, "expected": expected}


@app.post("/api/cash-apps/{ca_id}/submit")
def submit_cash_app(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "Solo Client Finance puede enviar a revisión"}, status_code=403)
    # punto 8: bloquear el envío si el monto no calza
    ca = cashapp_db.get_cash_app(ca_id)
    if not ca:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    ok, msg, calc, expected = cashapp_db.validate_amount(ca)
    if not ok:
        return JSONResponse({"error": "No se puede enviar: el monto no calza. " + msg}, status_code=400)
    cashapp_db.set_state(ca_id, "review", u)
    audit.log(u, "cash_app", ca_id, "submit", "Enviado a revisión R2R")
    cashapp_db.save_version(ca_id, "submit", u)
    notifs.notify_role("r2r", "Nuevo cash app por revisar",
                       f"Cash app #{ca_id} ({ca.get('client','')}) enviado por {u.get('display_name') or u.get('username')}",
                       "cashapp", ca_id)
    return {"ok": True}


@app.post("/api/cash-apps/{ca_id}/approve")
async def approve_cash_app(ca_id: int, request: Request, session: str | None = Cookie(default=None)):
    u = require_role(session, "r2r")
    if not u:
        return JSONResponse({"error": "Solo R2R puede aprobar"}, status_code=403)
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    ca = cashapp_db.get_cash_app(ca_id)
    cashapp_db.set_state(ca_id, "approved", u, body.get("comments", ""))
    audit.log(u, "cash_app", ca_id, "approve", body.get("comments", ""))
    cashapp_db.save_version(ca_id, "approve", u)
    if ca and ca.get("created_by"):
        notifs.notify_user(ca["created_by"], "Cash app aprobado",
                           f"Tu cash app #{ca_id} fue aprobado por R2R", "cashapp", ca_id)
    notifs.notify_role("o2c_india", "Cash app por procesar",
                       f"Cash app #{ca_id} aprobado, listo para procesar", "cashapp", ca_id)
    return {"ok": True}


@app.post("/api/cash-apps/{ca_id}/reject")
async def reject_cash_app(ca_id: int, request: Request, session: str | None = Cookie(default=None)):
    u = require_role(session, "r2r")
    if not u:
        return JSONResponse({"error": "Solo R2R puede rechazar"}, status_code=403)
    body = await request.json()
    comments = (body.get("comments") or "").strip()
    if not comments:
        return JSONResponse({"error": "Indica el motivo del rechazo"}, status_code=400)
    ca = cashapp_db.get_cash_app(ca_id)
    cashapp_db.set_state(ca_id, "rejected", u, comments)
    audit.log(u, "cash_app", ca_id, "reject", comments)
    cashapp_db.save_version(ca_id, "reject", u)
    if ca and ca.get("created_by"):
        notifs.notify_user(ca["created_by"], "Cash app rechazado",
                           f"Tu cash app #{ca_id} fue rechazado: {comments[:80]}", "cashapp", ca_id)
    return {"ok": True}


@app.post("/api/cash-apps/{ca_id}/process")
def process_cash_app(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_role(session, "o2c_india")
    if not u:
        return JSONResponse({"error": "Solo O2C India puede procesar"}, status_code=403)
    ca = cashapp_db.get_cash_app(ca_id)
    cashapp_db.set_state(ca_id, "processed", u)
    audit.log(u, "cash_app", ca_id, "process", "Procesado por O2C")
    cashapp_db.save_version(ca_id, "process", u)
    if ca and ca.get("created_by"):
        notifs.notify_user(ca["created_by"], "Cash app procesado",
                           f"Tu cash app #{ca_id} fue procesado por O2C", "cashapp", ca_id)
    return {"ok": True}


@app.post("/api/cash-apps/{ca_id}/revert")
async def revert_cash_app(ca_id: int, request: Request, session: str | None = Cookie(default=None)):
    """Punto 2: devolver/cambiar el estado de un cash app — SOLO admin."""
    if not _admin(session):
        return JSONResponse({"error": "Solo un administrador puede cambiar el estado manualmente"}, status_code=403)
    u = current_user(session)
    body = await request.json()
    new_state = body.get("state")
    if new_state not in cashapp_db.STATES:
        return JSONResponse({"error": "Estado inválido"}, status_code=400)
    cashapp_db.set_state(ca_id, new_state, u, body.get("comments", ""))
    audit.log(u, "cash_app", ca_id, "revert",
              {"to_state": new_state, "comments": body.get("comments", "")})
    cashapp_db.save_version(ca_id, "revert", u)
    return {"ok": True}


@app.post("/api/cash-apps/{ca_id}/delete")
def delete_cash_app_ep(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "no autorizado"}, status_code=403)
    cashapp_db.delete_cash_app(ca_id)
    audit.log(u, "cash_app", ca_id, "delete", "")
    return {"ok": True}


# ----------------- seguimiento de identificación -----------------

@app.post("/api/transactions/{tx_id}/identify")
async def identify_tx(tx_id: int, request: Request, session: str | None = Cookie(default=None)):
    """Marcar/desmarcar un movimiento como identificado.
    Lo pueden hacer Client Finance (identifican) y Admin."""
    u = require_user(session)
    if not u or not (auth_db.has_role(u, "client_finance") or auth_db.has_role(u, "admin")):
        return JSONResponse({"error": "Solo Client Finance puede identificar movimientos"}, status_code=403)
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    value = body.get("identified", True)
    # verificar acceso del usuario a ese movimiento
    tx = db.get_one(tx_id)
    if not tx:
        return JSONResponse({"error": "movimiento no encontrado"}, status_code=404)
    db.set_identified(tx_id, bool(value), u["id"])
    return {"ok": True, "identified": bool(value)}


# ----------------- estados de seguimiento configurables (punto 6) -----------------

@app.get("/api/tracking-statuses")
def get_tracking_statuses(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"statuses": db.list_tracking_statuses()}


@app.post("/api/tracking-statuses")
async def add_tracking_status_ep(request: Request, session: str | None = Cookie(default=None)):
    # agregar nuevos estados: solo admin
    if not _admin(session):
        return JSONResponse({"error": "Solo un administrador puede agregar estados"}, status_code=403)
    u = current_user(session)
    body = await request.json()
    key = body.get("key") or body.get("label", "")
    ok, err = db.add_tracking_status(key, body.get("label", ""), body.get("color", "draft"))
    if not ok:
        return JSONResponse({"error": err}, status_code=400)
    audit.log(u, "tracking_status", body.get("key"), "create", {"label": body.get("label")})
    return {"ok": True}


@app.post("/api/tracking-statuses/{key}/delete")
def delete_tracking_status_ep(key: str, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    ok, err = db.delete_tracking_status(key)
    if not ok:
        return JSONResponse({"error": err}, status_code=400)
    audit.log(u, "tracking_status", key, "delete", "")
    return {"ok": True}


@app.post("/api/transactions/{tx_id}/status")
async def set_tx_status(tx_id: int, request: Request, session: str | None = Cookie(default=None)):
    """Cambiar el estado de seguimiento de un movimiento.
    Modificar el estado lo puede hacer CUALQUIER usuario autenticado (punto 6)."""
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    body = await request.json()
    status_key = body.get("status", "")
    valid = {s["key"] for s in db.list_tracking_statuses()}
    if status_key not in valid:
        return JSONResponse({"error": "Estado inválido"}, status_code=400)
    tx = db.get_one(tx_id)
    if not tx:
        return JSONResponse({"error": "movimiento no encontrado"}, status_code=404)
    db.set_tracking_status(tx_id, status_key, u["id"])
    audit.log(u, "transaction", tx_id, "status", {"status": status_key})
    return {"ok": True, "status": status_key}


@app.get("/api/cash-apps/for-transaction/{tx_id}")
def cash_apps_for_tx(tx_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"cash_apps": cashapp_db.cash_apps_for_transaction(tx_id)}


@app.get("/api/tracking")
def tracking_ep(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, p = access_for(u)
    summary = cashapp_db.tracking_summary(where, p)
    summary["state_labels"] = cashapp_db.STATE_LABELS
    return summary


# ============================================================
#  AUDITORIA / LOGS  (punto 1)
# ============================================================

@app.get("/api/logs")
def get_logs(entity: str = "", entity_id: str = "", session: str | None = Cookie(default=None)):
    """Todos los usuarios autenticados pueden VER los logs."""
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"logs": audit.list_logs(entity or None, entity_id or None)}


# ============================================================
#  BIBLIOTECA DE ARCHIVOS  (punto 12)
# ============================================================

@app.get("/api/files")
def get_files(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"files": db.list_files()}


@app.post("/api/files/{batch_id}/delete")
def delete_file(batch_id: str, session: str | None = Cookie(default=None)):
    """Borra un archivo cargado y sus registros. Tesorería o admin."""
    u = require_user(session)
    if not u or not (auth_db.has_role(u, "tesoreria") or auth_db.has_role(u, "admin")):
        return JSONResponse({"error": "Solo Tesorería o un administrador puede eliminar archivos"}, status_code=403)
    n = db.delete_batch(batch_id)
    audit.log(u, "file", batch_id, "delete", {"removed_transactions": n})
    return {"ok": True, "removed": n}


# ============================================================
#  GRUPOS ASIGNADOS A USUARIOS  (punto 5)
# ============================================================

@app.get("/api/admin/users/{user_id}/groups")
def get_user_groups_ep(user_id: int, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    return {"group_ids": auth_db.get_user_groups(user_id),
            "all_groups": auth_db.list_groups()}


@app.post("/api/admin/users/{user_id}/groups")
async def set_user_groups_ep(user_id: int, request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    body = await request.json()
    group_ids = body.get("group_ids", [])
    # punto 3: los grupos solo se asignan a usuarios con rol client_finance
    if group_ids:
        roles = auth_db.get_roles(user_id)
        if "client_finance" not in roles and "admin" not in roles:
            return JSONResponse(
                {"error": "Los grupos de cuentas solo se pueden asignar a usuarios con rol Client Finance"},
                status_code=400)
    auth_db.set_user_groups(user_id, group_ids)
    audit.log(u, "user", user_id, "set_groups", {"group_ids": group_ids})
    return {"ok": True}


# ============================================================
#  CUENTAS FALTANTES  (punto 6)
# ============================================================

def _detected_accounts(user):
    """Cuentas presentes en los movimientos accesibles, con su banco/moneda/pais."""
    where, p = access_for(user)
    rows = db.search({}, where, p)
    seen = {}
    for r in rows:
        ba = r.get("account")
        if ba and ba not in seen:
            seen[ba] = {"bank_account": ba, "bank_name": r.get("bank", ""),
                        "currency": r.get("currency", ""), "country": r.get("country", "")}
    return list(seen.values())


@app.get("/api/bank-accounts/missing")
def missing_accounts(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    detected = _detected_accounts(u)
    return {"status": cashapp_db.detected_accounts_status(detected)}


@app.post("/api/bank-accounts/generate-missing")
def generate_missing(session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    detected = _detected_accounts(u)
    created = cashapp_db.generate_missing_accounts(detected)
    audit.log(u, "bank_account", "-", "generate_missing", {"created": created})
    return {"ok": True, "created": created}


# ============================================================
#  ADJUNTOS / SOPORTES DE CASH APP  (punto 10)
# ============================================================

@app.post("/api/cash-apps/{ca_id}/attachments")
async def upload_attachment(ca_id: int, files: list[UploadFile] = File(...),
                            session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "Solo Client Finance puede adjuntar soportes"}, status_code=403)
    ca = cashapp_db.get_cash_app(ca_id)
    if not ca:
        return JSONResponse({"error": "cash app no encontrado"}, status_code=404)
    ATTACH_DIR.mkdir(exist_ok=True)
    saved = []
    for f in files:
        stored = f"{ca_id}_{uuid.uuid4().hex[:12]}_{f.filename}"
        dest = ATTACH_DIR / stored
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        size = dest.stat().st_size
        cashapp_db.add_attachment(ca_id, f.filename, stored, size, u["id"])
        saved.append(f.filename)
    audit.log(u, "cash_app", ca_id, "attach", {"files": saved})
    return {"ok": True, "saved": saved}


@app.get("/api/cash-apps/{ca_id}/attachments")
def list_attachments_ep(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"attachments": cashapp_db.list_attachments(ca_id)}


@app.get("/api/attachments/{att_id}/download")
def download_attachment(att_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    att = cashapp_db.get_attachment(att_id)
    if not att:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    path = ATTACH_DIR / att["stored_name"]
    if not path.exists():
        return JSONResponse({"error": "archivo no disponible"}, status_code=404)
    return FileResponse(path, filename=att["filename"])


@app.post("/api/attachments/{att_id}/delete")
def delete_attachment_ep(att_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u or not _can_edit_cashapp(u):
        return JSONResponse({"error": "no autorizado"}, status_code=403)
    att = cashapp_db.delete_attachment(att_id)
    if att:
        try:
            (ATTACH_DIR / att["stored_name"]).unlink(missing_ok=True)
        except Exception:
            pass
        audit.log(u, "cash_app", att["cash_app_id"], "attach_delete", {"file": att["filename"]})
    return {"ok": True}


# ============================================================
#  CARGA / DESCARGA MASIVA DE CATÁLOGOS  (Fase 3)
# ============================================================

_BULK_CATALOGS = {"bank_accounts", "withholdings", "tracking_statuses", "groups", "users"}


@app.get("/api/bulk/{catalog}/export")
def bulk_export(catalog: str, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    if catalog not in _BULK_CATALOGS:
        return JSONResponse({"error": "catálogo desconocido"}, status_code=404)
    csv_text = bulk.to_csv(catalog, with_data=True)
    return StreamingResponse(
        io.BytesIO(csv_text.encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={catalog}_export.csv"})


@app.get("/api/bulk/{catalog}/template")
def bulk_template(catalog: str, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    if catalog not in _BULK_CATALOGS:
        return JSONResponse({"error": "catálogo desconocido"}, status_code=404)
    csv_text = bulk.to_csv(catalog, with_data=False)
    return StreamingResponse(
        io.BytesIO(csv_text.encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={catalog}_plantilla.csv"})


@app.post("/api/bulk/{catalog}/import")
async def bulk_import(catalog: str, file: UploadFile = File(...),
                      session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    if catalog not in _BULK_CATALOGS:
        return JSONResponse({"error": "catálogo desconocido"}, status_code=404)
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    result = bulk.import_csv(catalog, text)
    u = current_user(session)
    audit.log(u, catalog, "-", "bulk_import",
              {"created": result["created"], "updated": result["updated"],
               "errors": len(result["errors"])})
    return result


# ============================================================
#  REPORTES  (Fase 4)
# ============================================================

@app.get("/api/reports")
def api_reports(date_from: str = "", date_to: str = "", bank: str = "",
                country: str = "", group_id: int = Query(None),
                session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    where, params = access_for(u)
    # filtros opcionales encima del acceso
    if date_from:
        where += " AND date >= ?"; params.append(date_from)
    if date_to:
        where += " AND date <= ?"; params.append(date_to)
    if bank:
        where += " AND bank = ?"; params.append(bank)
    if country:
        where += " AND country = ?"; params.append(country)
    if group_id:
        for g in auth_db.list_groups():
            if g["id"] == group_id and g["accounts"]:
                ph = ",".join("?" for _ in g["accounts"])
                where += f" AND account IN ({ph})"; params += g["accounts"]
                break
    return reports.full_report(where, params)


# ============================================================
#  BANDEJA DE TRABAJO POR ROL  (Fase 5)
# ============================================================

@app.get("/api/inbox")
def api_inbox(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    roles = set(auth_db.get_roles(u["id"]))
    if u.get("is_admin"):
        roles |= {"client_finance", "r2r", "o2c_india", "tesoreria"}
    where, params = access_for(u)
    sections = []

    # Client Finance: cash apps en borrador o rechazados + movimientos sin identificar
    if "client_finance" in roles:
        drafts = cashapp_db.list_cash_apps(state="draft")
        rejected = cashapp_db.list_cash_apps(state="rejected")
        sections.append({
            "key": "cf_work", "role": "Client Finance",
            "title": "Cash apps por trabajar",
            "desc": "Borradores y rechazados que requieren tu atención",
            "count": len(drafts) + len(rejected),
            "items": [_inbox_ca(c, "Borrador") for c in drafts] +
                     [_inbox_ca(c, "Rechazado") for c in rejected],
            "tab": "cashapp",
        })
        # movimientos sin identificar (créditos)
        conn = db.get_conn()
        n_unid = conn.execute(
            f"SELECT COUNT(*) FROM transactions WHERE {where} AND (tracking_status IS NULL OR tracking_status IN ('none','')) AND credit IS NOT NULL",
            params).fetchone()[0]
        conn.close()
        sections.append({
            "key": "cf_unid", "role": "Client Finance",
            "title": "Movimientos sin identificar",
            "desc": "Créditos pendientes de identificar y aplicar",
            "count": n_unid, "items": [], "tab": "search",
            "action": "filter_unidentified",
        })

    # R2R: cash apps en revisión
    if "r2r" in roles:
        review = cashapp_db.list_cash_apps(state="review")
        sections.append({
            "key": "r2r_review", "role": "R2R",
            "title": "Cash apps por revisar",
            "desc": "Pendientes de aprobar o rechazar",
            "count": len(review),
            "items": [_inbox_ca(c, "Por revisar") for c in review],
            "tab": "cashapp",
        })

    # O2C India: cash apps aprobados por procesar
    if "o2c_india" in roles:
        approved = cashapp_db.list_cash_apps(state="approved")
        sections.append({
            "key": "o2c_proc", "role": "O2C India",
            "title": "Cash apps por procesar",
            "desc": "Aprobados, listos para procesar",
            "count": len(approved),
            "items": [_inbox_ca(c, "Aprobado") for c in approved],
            "tab": "cashapp",
        })

    return {"sections": sections, "roles": list(roles)}


def _inbox_ca(c, state_label):
    return {
        "id": c["id"], "client": c.get("client", ""), "bank_account": c.get("bank_account", ""),
        "amount": c.get("amount"), "state": c.get("state"), "state_label": state_label,
    }


# ============================================================
#  CENTRO DE NOTIFICACIONES  (Fase 5)
# ============================================================

@app.get("/api/notifications")
def api_notifications(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    roles = auth_db.get_roles(u["id"])
    items = notifs.list_for_user(u["id"], roles)
    return {"notifications": items, "unread": sum(1 for n in items if not n["is_read"])}


@app.post("/api/notifications/{notif_id}/read")
def api_notif_read(notif_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    notifs.mark_read(notif_id, u["id"])
    return {"ok": True}


@app.post("/api/notifications/read-all")
def api_notif_read_all(session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    notifs.mark_all_read(u["id"], auth_db.get_roles(u["id"]))
    return {"ok": True}


# ============================================================
#  VERSIONADO DE CASH APP  (Fase 6)
# ============================================================

@app.get("/api/cash-apps/{ca_id}/versions")
def api_ca_versions(ca_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"versions": cashapp_db.list_versions(ca_id)}


@app.get("/api/cash-app-versions/{version_id}")
def api_ca_version_detail(version_id: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    v = cashapp_db.get_version(version_id)
    if not v:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    return v


# ============================================================
#  API DE INTEGRACIÓN  (Fase 6)
#  Acceso por API key (header X-API-Key). Expone cash apps para
#  que sistemas externos (ERP / contabilidad) los consuman.
# ============================================================

def _check_api_key(request: Request):
    key = request.headers.get("x-api-key", "")
    valid = auth_db.list_api_keys() if hasattr(auth_db, "list_api_keys") else []
    return key and key in valid


@app.get("/api/v1/cash-apps")
def api_v1_cash_apps(request: Request, state: str = "", since: str = ""):
    """Lista cash apps para integración externa. Filtra por estado y fecha."""
    if not _check_api_key(request):
        return JSONResponse({"error": "API key inválida o ausente (header X-API-Key)"}, status_code=401)
    apps = cashapp_db.list_cash_apps(state=state or None)
    out = []
    for c in apps:
        full = cashapp_db.get_cash_app(c["id"])
        out.append({
            "id": full["id"], "state": full["state"], "client": full.get("client"),
            "project": full.get("project"), "bank_account": full.get("bank_account"),
            "amount": full.get("amount"), "transaction_amount": full.get("transaction_amount"),
            "adjustment": full.get("adjustment"),
            "total_invoices": full.get("total_invoices"), "total_withholdings": full.get("total_withholdings"),
            "invoices": [{"document_number": i.get("document_number"), "total_with_vat": i.get("total_with_vat")} for i in full.get("invoices", [])],
            "withholdings": [{"label": w.get("wh_label"), "amount": w.get("amount")} for w in full.get("withholdings", [])],
            "created_at": full.get("created_at"), "updated_at": full.get("updated_at"),
        })
    return {"count": len(out), "cash_apps": out}


@app.get("/api/v1/cash-apps/{ca_id}")
def api_v1_cash_app_detail(ca_id: int, request: Request):
    if not _check_api_key(request):
        return JSONResponse({"error": "API key inválida o ausente"}, status_code=401)
    full = cashapp_db.get_cash_app(ca_id)
    if not full:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    return full


# --- gestión de API keys (solo admin) ---

@app.get("/api/admin/api-keys")
def admin_list_api_keys(session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    return {"keys": auth_db.list_api_keys()}


@app.post("/api/admin/api-keys")
def admin_create_api_key(session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    u = current_user(session)
    key = auth_db.create_api_key()
    audit.log(u, "api_key", key[:8] + "…", "create", "")
    return {"key": key}


@app.post("/api/admin/api-keys/delete")
async def admin_delete_api_key(request: Request, session: str | None = Cookie(default=None)):
    if not _admin(session):
        return JSONResponse({"error": "solo admin"}, status_code=403)
    body = await request.json()
    auth_db.delete_api_key(body.get("key", ""))
    return {"ok": True}


# ============================================================
#  SOPORTE / TICKETS (Fase 7)
# ============================================================

@app.get("/api/tickets")
def api_tickets(mine: bool = False, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    return {"tickets": tickets.list_tickets(u["id"], only_assigned=mine),
            "states": tickets.STATES, "state_labels": tickets.STATE_LABELS}


@app.post("/api/tickets")
async def api_create_ticket(request: Request, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    body = await request.json()
    title = (body.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "El título es obligatorio"}, status_code=400)
    tid = tickets.create_ticket(title, body.get("description", ""), body.get("category", ""),
                                body.get("priority", "medium"), u)
    audit.log(u, "ticket", tid, "create", {"title": title})
    # notificar a admins (soporte)
    notifs.notify_role("admin", "Nuevo ticket de soporte", f"#{tid}: {title}", "tickets", tid)
    return {"ok": True, "id": tid}


@app.get("/api/tickets/{tid}")
def api_get_ticket(tid: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    t = tickets.get_ticket(tid)
    if not t:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    return t


@app.post("/api/tickets/{tid}/message")
async def api_ticket_message(tid: int, request: Request, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    body = await request.json()
    msg = (body.get("body") or "").strip()
    if not msg:
        return JSONResponse({"error": "Mensaje vacío"}, status_code=400)
    tickets.add_message(tid, u, msg)
    t = tickets.get_ticket(tid)
    # notificar a la otra parte (creador o asignado)
    if t:
        other = t.get("assigned_to") if u["id"] == t.get("created_by") else t.get("created_by")
        if other and other != u["id"]:
            notifs.notify_user(other, "Nuevo mensaje en ticket", f"#{tid}: {t['title']}", "tickets", tid)
    return {"ok": True}


@app.post("/api/tickets/{tid}/state")
async def api_ticket_state(tid: int, request: Request, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    body = await request.json()
    if not tickets.set_state(tid, body.get("state", "")):
        return JSONResponse({"error": "estado inválido"}, status_code=400)
    audit.log(u, "ticket", tid, "state", {"state": body.get("state")})
    return {"ok": True}


@app.post("/api/tickets/{tid}/assign")
def api_ticket_assign(tid: int, session: str | None = Cookie(default=None)):
    u = require_user(session)
    if not u:
        return JSONResponse({"error": "no autenticado"}, status_code=401)
    tickets.assign(tid, u["id"], u.get("display_name") or u.get("username"))
    audit.log(u, "ticket", tid, "assign", {"to": u.get("username")})
    return {"ok": True}
