"""
Capa de datos para usuarios, asignaciones (usuario -> cuentas/bancos/paises)
y grupos de cuentas. Vive en la misma base SQLite que las transacciones.

Diseno pensado para que la asignacion sea FACIL de cambiar:
  - assignments: una fila por regla. Tipo = 'account' | 'bank' | 'country'.
    Asi se puede dar acceso a una cuenta puntual o a un banco/pais entero.
  - Un usuario "admin" ve todo y administra usuarios/asignaciones/grupos.
  - groups + group_members: grupos personalizados de cuentas para el dashboard.
    Los grupos automaticos (por banco y por pais) se calculan al vuelo.
"""
import sqlite3
import hashlib
import secrets
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# --- hashing de contraseñas (PBKDF2, sin dependencias externas) ---

def hash_password(password: str, salt: str = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), stored)


def init_auth():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT,
            password_hash TEXT NOT NULL,
            is_admin INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,         -- 'account' | 'bank' | 'country'
            value TEXT NOT NULL,        -- nº cuenta, código de banco, o país
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS group_members (
            group_id INTEGER NOT NULL,
            account TEXT NOT NULL,
            FOREIGN KEY(group_id) REFERENCES groups(id) ON DELETE CASCADE
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_assign_user ON assignments(user_id)")

    # roles multiples por usuario
    # roles validos: admin, tesoreria, client_finance, r2r, o2c_india
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_roles (
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE(user_id, role)
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_groups (
            user_id INTEGER NOT NULL,
            group_id INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE(user_id, group_id)
        )
    """)
    conn.commit()

    # migracion: si un usuario tiene is_admin=1 y no tiene rol admin, agregarlo
    admins = c.execute("SELECT id FROM users WHERE is_admin = 1").fetchall()
    for a in admins:
        c.execute("INSERT OR IGNORE INTO user_roles (user_id, role) VALUES (?, 'admin')", (a["id"],))
    conn.commit()
    conn.commit()

    # crear admin por defecto si no hay usuarios
    n = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if n == 0:
        cur = c.execute(
            "INSERT INTO users (username, display_name, password_hash, is_admin) VALUES (?,?,?,1)",
            ("admin", "Administrador", hash_password("admin")),
        )
        c.execute("INSERT INTO user_roles (user_id, role) VALUES (?, 'admin')", (cur.lastrowid,))
        conn.commit()
    conn.close()


# roles validos del sistema
ROLES = ["admin", "tesoreria", "client_finance", "r2r", "o2c_india"]
ROLE_LABELS = {
    "admin": "Administrador",
    "tesoreria": "Tesorería",
    "client_finance": "Client Finance",
    "r2r": "R2R",
    "o2c_india": "O2C India",
}


# --- usuarios ---

def create_user(username, display_name, password, roles=None):
    roles = roles or []
    is_admin = 1 if "admin" in roles else 0
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, is_admin) VALUES (?,?,?,?)",
        (username, display_name, hash_password(password), is_admin),
    )
    uid = cur.lastrowid
    for r in roles:
        if r in ROLES:
            conn.execute("INSERT OR IGNORE INTO user_roles (user_id, role) VALUES (?,?)", (uid, r))
    conn.commit()
    conn.close()
    return uid


def get_roles(user_id):
    conn = get_conn()
    rows = conn.execute("SELECT role FROM user_roles WHERE user_id = ?", (user_id,)).fetchall()
    conn.close()
    return [r["role"] for r in rows]


def set_roles(user_id, roles):
    """Reemplaza los roles de un usuario."""
    roles = [r for r in (roles or []) if r in ROLES]
    conn = get_conn()
    conn.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
    for r in roles:
        conn.execute("INSERT OR IGNORE INTO user_roles (user_id, role) VALUES (?,?)", (user_id, r))
    # mantener is_admin sincronizado para compatibilidad
    conn.execute("UPDATE users SET is_admin = ? WHERE id = ?",
                 (1 if "admin" in roles else 0, user_id))
    conn.commit()
    conn.close()


def has_role(user, role):
    """user puede ser dict (con 'id') o id. admin tiene todos los roles."""
    uid = user["id"] if isinstance(user, dict) else user
    roles = get_roles(uid)
    return "admin" in roles or role in roles


def list_users():
    conn = get_conn()
    rows = conn.execute("""
        SELECT u.id, u.username, u.display_name, u.is_admin,
               (SELECT COUNT(*) FROM assignments a WHERE a.user_id = u.id) AS n_assign
        FROM users u ORDER BY u.username
    """).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["roles"] = [x["role"] for x in conn.execute(
            "SELECT role FROM user_roles WHERE user_id = ?", (r["id"],)).fetchall()]
        out.append(d)
    conn.close()
    return out


def get_user_by_name(username):
    conn = get_conn()
    r = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return dict(r) if r else None


def get_user(user_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(r) if r else None


def update_password(user_id, new_password):
    conn = get_conn()
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                 (hash_password(new_password), user_id))
    conn.commit()
    conn.close()


def delete_user(user_id):
    conn = get_conn()
    # no permitir borrar el ultimo admin
    admins = conn.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0]
    u = conn.execute("SELECT is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
    if u and u["is_admin"] and admins <= 1:
        conn.close()
        return False
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.execute("DELETE FROM assignments WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return True


# --- sesiones ---

def create_session(user_id):
    token = secrets.token_urlsafe(32)
    conn = get_conn()
    conn.execute("INSERT INTO sessions (token, user_id) VALUES (?,?)", (token, user_id))
    conn.commit()
    conn.close()
    return token


def user_from_token(token):
    if not token:
        return None
    conn = get_conn()
    r = conn.execute("""
        SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token = ?
    """, (token,)).fetchone()
    conn.close()
    return dict(r) if r else None


def destroy_session(token):
    conn = get_conn()
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()
    conn.close()


# --- asignaciones ---

def get_assignments(user_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, kind, value FROM assignments WHERE user_id = ? ORDER BY kind, value",
        (user_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def set_assignments(user_id, items):
    """Reemplaza TODAS las asignaciones de un usuario. items = [{kind,value},...].
    Pensado para edicion rapida: el front manda la lista completa y aqui se
    sincroniza de una."""
    conn = get_conn()
    conn.execute("DELETE FROM assignments WHERE user_id = ?", (user_id,))
    for it in items:
        kind = it.get("kind")
        value = (it.get("value") or "").strip()
        if kind in ("account", "bank", "country") and value:
            conn.execute(
                "INSERT INTO assignments (user_id, kind, value) VALUES (?,?,?)",
                (user_id, kind, value))
    conn.commit()
    conn.close()


def get_user_groups(user_id):
    conn = get_conn()
    rows = conn.execute("SELECT group_id FROM user_groups WHERE user_id = ?", (user_id,)).fetchall()
    conn.close()
    return [r["group_id"] for r in rows]


def set_user_groups(user_id, group_ids):
    conn = get_conn()
    conn.execute("DELETE FROM user_groups WHERE user_id = ?", (user_id,))
    for gid in (group_ids or []):
        conn.execute("INSERT OR IGNORE INTO user_groups (user_id, group_id) VALUES (?,?)", (user_id, gid))
    conn.commit()
    conn.close()


def accessible_filter(user):
    """Devuelve (sql_where, params) que limita transactions a lo que el usuario
    puede ver. Admin -> sin restriccion. El acceso es la SUMA de:
      - sus asignaciones individuales (cuenta/banco/pais)
      - las cuentas de los grupos que tenga asignados
    Si un usuario no-admin no tiene nada, no ve nada."""
    if user.get("is_admin"):
        return "1=1", []
    clauses = []
    params = []
    for a in get_assignments(user["id"]):
        if a["kind"] == "account":
            clauses.append("account = ?"); params.append(a["value"])
        elif a["kind"] == "bank":
            clauses.append("bank = ?"); params.append(a["value"])
        elif a["kind"] == "country":
            # acepta tanto country real como currency (compatibilidad)
            clauses.append("(country = ? OR currency = ?)"); params += [a["value"], a["value"]]
    # cuentas de los grupos asignados al usuario
    gids = get_user_groups(user["id"])
    if gids:
        groups = {g["id"]: g for g in list_groups()}
        accs = []
        for gid in gids:
            if gid in groups:
                accs += groups[gid]["accounts"]
        accs = [a for a in set(accs) if a]
        if accs:
            ph = ",".join("?" for _ in accs)
            clauses.append(f"account IN ({ph})"); params += accs
    if not clauses:
        return "1=0", []
    return "(" + " OR ".join(clauses) + ")", params


# --- grupos ---

def list_groups():
    conn = get_conn()
    rows = conn.execute("""
        SELECT g.id, g.name,
               (SELECT COUNT(*) FROM group_members m WHERE m.group_id = g.id) AS n
        FROM groups g ORDER BY g.name
    """).fetchall()
    out = []
    for r in rows:
        members = conn.execute(
            "SELECT account FROM group_members WHERE group_id = ?", (r["id"],)).fetchall()
        out.append({"id": r["id"], "name": r["name"],
                    "accounts": [m["account"] for m in members]})
    conn.close()
    return out


def save_group(name, accounts, group_id=None):
    conn = get_conn()
    if group_id:
        conn.execute("UPDATE groups SET name = ? WHERE id = ?", (name, group_id))
        conn.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
    else:
        cur = conn.execute("INSERT INTO groups (name) VALUES (?)", (name,))
        group_id = cur.lastrowid
    for acc in accounts:
        if acc.strip():
            conn.execute("INSERT INTO group_members (group_id, account) VALUES (?,?)",
                         (group_id, acc.strip()))
    conn.commit()
    conn.close()
    return group_id


def delete_group(group_id):
    conn = get_conn()
    conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
    conn.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
    conn.commit()
    conn.close()


# ---------------- API keys para integración (Fase 6) ----------------

def _ensure_api_keys_table():
    conn = get_conn()
    conn.execute("""CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT UNIQUE NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.commit()
    conn.close()


def create_api_key():
    import secrets
    _ensure_api_keys_table()
    key = "jll_" + secrets.token_urlsafe(32)
    conn = get_conn()
    conn.execute("INSERT INTO api_keys (key) VALUES (?)", (key,))
    conn.commit()
    conn.close()
    return key


def list_api_keys():
    _ensure_api_keys_table()
    conn = get_conn()
    rows = conn.execute("SELECT key FROM api_keys ORDER BY id").fetchall()
    conn.close()
    return [r["key"] for r in rows]


def delete_api_key(key):
    _ensure_api_keys_table()
    conn = get_conn()
    conn.execute("DELETE FROM api_keys WHERE key=?", (key,))
    conn.commit()
    conn.close()
