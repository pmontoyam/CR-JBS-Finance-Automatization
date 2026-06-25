"""
Soporte / tickets (Fase 7). Tickets con estados tipo kanban, prioridad,
asignación a usuario, y un hilo de mensajes (chat) por ticket. Trazabilidad
por fecha y autor.
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "storage" / "bankcenter.db"

STATES = ["open", "in_progress", "resolved", "closed"]
STATE_LABELS = {"open": "Abierto", "in_progress": "En progreso",
                "resolved": "Resuelto", "closed": "Cerrado"}
PRIORITIES = ["low", "medium", "high", "urgent"]


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_tickets():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            priority TEXT DEFAULT 'medium',
            state TEXT DEFAULT 'open',
            created_by INTEGER,
            created_by_name TEXT,
            assigned_to INTEGER,
            assigned_to_name TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ticket_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            user_id INTEGER,
            user_name TEXT,
            body TEXT,
            ts TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    conn.close()


def create_ticket(title, description, category, priority, user):
    conn = get_conn()
    cur = conn.execute("""INSERT INTO tickets (title, description, category, priority, created_by, created_by_name)
                          VALUES (?,?,?,?,?,?)""",
                       (title, description, category, priority if priority in PRIORITIES else "medium",
                        user.get("id"), user.get("display_name") or user.get("username")))
    tid = cur.lastrowid
    conn.commit()
    conn.close()
    return tid


def list_tickets(mine_user_id=None, only_assigned=False):
    conn = get_conn()
    q = "SELECT * FROM tickets"
    params = []
    conds = []
    if mine_user_id is not None and only_assigned:
        conds.append("(created_by = ? OR assigned_to = ?)")
        params += [mine_user_id, mine_user_id]
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC"
    rows = conn.execute(q, params).fetchall()
    # contar mensajes
    out = []
    for r in rows:
        d = dict(r)
        d["n_messages"] = conn.execute("SELECT COUNT(*) FROM ticket_messages WHERE ticket_id=?", (r["id"],)).fetchone()[0]
        out.append(d)
    conn.close()
    return out


def get_ticket(tid):
    conn = get_conn()
    r = conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    if not r:
        conn.close(); return None
    d = dict(r)
    msgs = conn.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,)).fetchall()
    d["messages"] = [dict(m) for m in msgs]
    conn.close()
    return d


def add_message(tid, user, body):
    conn = get_conn()
    conn.execute("""INSERT INTO ticket_messages (ticket_id, user_id, user_name, body)
                    VALUES (?,?,?,?)""",
                 (tid, user.get("id"), user.get("display_name") or user.get("username"), body))
    conn.execute("UPDATE tickets SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (tid,))
    conn.commit()
    conn.close()


def set_state(tid, state):
    if state not in STATES:
        return False
    conn = get_conn()
    conn.execute("UPDATE tickets SET state=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (state, tid))
    conn.commit()
    conn.close()
    return True


def assign(tid, user_id, user_name):
    conn = get_conn()
    conn.execute("UPDATE tickets SET assigned_to=?, assigned_to_name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (user_id, user_name, tid))
    conn.commit()
    conn.close()
