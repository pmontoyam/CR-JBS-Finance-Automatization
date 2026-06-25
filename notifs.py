"""
Centro de notificaciones (Fase 5).
Notificaciones dirigidas a un usuario o a todos los usuarios con cierto rol.
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_notifs():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT DEFAULT CURRENT_TIMESTAMP,
            target_user INTEGER,      -- usuario destino (o NULL si es por rol)
            target_role TEXT,         -- rol destino (o NULL si es por usuario)
            title TEXT,
            body TEXT,
            link_tab TEXT,            -- pestaña a abrir
            link_id INTEGER,          -- id relacionado (cash app, etc.)
            is_read INTEGER DEFAULT 0,
            read_by TEXT DEFAULT ''   -- ids de usuarios que la marcaron leída (CSV) para notifs por rol
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(target_user)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notif_role ON notifications(target_role)")
    conn.commit()
    conn.close()


def notify_user(user_id, title, body="", link_tab="", link_id=None):
    conn = get_conn()
    conn.execute("""INSERT INTO notifications (target_user, title, body, link_tab, link_id)
                    VALUES (?,?,?,?,?)""", (user_id, title, body, link_tab, link_id))
    conn.commit()
    conn.close()


def notify_role(role, title, body="", link_tab="", link_id=None):
    conn = get_conn()
    conn.execute("""INSERT INTO notifications (target_role, title, body, link_tab, link_id)
                    VALUES (?,?,?,?,?)""", (role, title, body, link_tab, link_id))
    conn.commit()
    conn.close()


def list_for_user(user_id, roles, limit=50):
    """Notificaciones del usuario: dirigidas a él, o a alguno de sus roles."""
    conn = get_conn()
    role_ph = ",".join("?" for _ in roles) if roles else "''"
    q = f"""SELECT * FROM notifications
            WHERE target_user = ? OR target_role IN ({role_ph})
            ORDER BY id DESC LIMIT ?"""
    params = [user_id] + list(roles) + [limit]
    rows = conn.execute(q, params).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        # para notifs por rol, "leída" se evalúa por read_by
        if d["target_role"]:
            d["is_read"] = str(user_id) in (d["read_by"] or "").split(",")
        else:
            d["is_read"] = bool(d["is_read"])
        out.append(d)
    return out


def unread_count(user_id, roles):
    return sum(1 for n in list_for_user(user_id, roles, limit=200) if not n["is_read"])


def mark_read(notif_id, user_id):
    conn = get_conn()
    r = conn.execute("SELECT * FROM notifications WHERE id=?", (notif_id,)).fetchone()
    if not r:
        conn.close(); return
    if r["target_role"]:
        ids = set((r["read_by"] or "").split(",")) - {""}
        ids.add(str(user_id))
        conn.execute("UPDATE notifications SET read_by=? WHERE id=?", (",".join(ids), notif_id))
    else:
        conn.execute("UPDATE notifications SET is_read=1 WHERE id=?", (notif_id,))
    conn.commit()
    conn.close()


def mark_all_read(user_id, roles):
    for n in list_for_user(user_id, roles, limit=200):
        if not n["is_read"]:
            mark_read(n["id"], user_id)
