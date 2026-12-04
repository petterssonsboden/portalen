"""Petterssons Quality – första steget: inventering och granskning av HACCP-pärmen 2021 (/admin/kvalitet).

Inventeringen tas fram av devtools/haccp/analyze.py + report.py (körs i utvecklingsmiljön med LibreOffice) och sparas
i devtools/haccp_inventory.json. Originaldokumenten ändras aldrig. Gränsvärden är förslag – inget aktiveras härifrån.
Granskningsstatus per punkt sparas i databasen (q_review) med historik.
"""
import json
import os

srv = None
STATUS = {"att granska": "Att granska", "åtgärdas": "Åtgärdas", "åtgärdat": "Åtgärdat", "ej relevant": "Ej relevant"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript("""
    CREATE TABLE IF NOT EXISTS q_review (id TEXT PRIMARY KEY, status TEXT NOT NULL, comment TEXT, user_id INTEGER, at TEXT);
    CREATE TABLE IF NOT EXISTS q_review_log (id INTEGER PRIMARY KEY, review_id TEXT, status TEXT, comment TEXT, user_id INTEGER, at TEXT);
    """)
    c.commit()


def _inv():
    try:
        with open(os.path.join(srv.BASE, "devtools", "haccp_inventory.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def inventory(h, u):
    d = _inv()
    if not d:
        raise srv.ApiError(404, "Ingen inventering finns ännu")
    with srv.db_lock:
        c = srv.db()
        st = {r["id"]: dict(r) for r in c.execute("SELECT q.*, u.username FROM q_review q LEFT JOIN users u ON u.id=q.user_id")}
    for r in d["review"]:
        x = st.get(r["id"])
        if x:
            r.update(status=x["status"], comment=x["comment"], by=x["username"], at=x["at"])
    d["statuses"] = STATUS
    h.send_json(d)


def review(h, u, rid):
    b = h.body()
    s = b.get("status")
    if s not in STATUS:
        raise srv.ApiError(400, "Ogiltig status")
    d = _inv()
    if not d or not any(r["id"] == rid for r in d["review"]):
        raise srv.ApiError(404, "Punkten finns inte")
    with srv.db_lock:
        c = srv.db()
        cm = srv.txt(b, "comment", 2000)
        c.execute("INSERT INTO q_review(id, status, comment, user_id, at) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status, "
                  "comment=excluded.comment, user_id=excluded.user_id, at=excluded.at", (rid, s, cm, u["id"], srv.now()))
        c.execute("INSERT INTO q_review_log(review_id, status, comment, user_id, at) VALUES(?,?,?,?,?)", (rid, s, cm, u["id"], srv.now()))
        c.commit()
    h.send_json({"ok": True})


ROUTES = [
    ("GET", r"/api/kvalitet/inventering", inventory, ("quality_admin", "manage_users")),
    ("PUT", r"/api/kvalitet/granskning/(q\d+)", review, ("quality_admin", "manage_users")),
]
