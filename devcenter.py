"""Utvecklingscenter (/admin/development): alla funktioner och sidor, testlänkar, status, länkkontroll,
skärmar, rollöversikt och återkoppling (Petterssons 4.0).

Registret är `features.json` i kodbasen (uppdateras i utvecklingsprocessen, se CLAUDE.md). Status och färdiggrad
kopplas till `project-status.json` via uppgifts-id. Återkopplingen sparas i databasen (dev_feedback) och kan
exporteras som Markdown för nästa utvecklingssession. Bara för administratörer – aldrig för externa användare.
"""
import json
import os
import re

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS dev_feedback (
  id INTEGER PRIMARY KEY,
  feature_id TEXT NOT NULL,
  kind TEXT NOT NULL,          -- approved, improve, bug, design, feature, comment
  priority TEXT NOT NULL DEFAULT 'normal',
  comment TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  user_id INTEGER,
  at TEXT
);
"""
KINDS = {"approved": "Godkänd", "improve": "Behöver förbättras", "bug": "Fel upptäckt", "design": "Designändring önskas",
         "feature": "Ny funktion önskas", "comment": "Kommentar"}
FACT = {"tested": 1, "testing": .9, "implemented": .8, "in_progress": .35}


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    conn.commit()


def _read(name):
    try:
        with open(os.path.join(srv.BASE, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _link_ok(url):
    """Finns sidan? SPA-vyer (/#vy), fristående sidor och API-rutter kontrolleras utan att anropa dem."""
    if not url:
        return None
    if url.startswith("/#"):
        try:
            with open(os.path.join(srv.STATIC, "index.html"), encoding="utf-8") as f:
                return f'data-view="{url[2:]}"' in f.read()
        except OSError:
            return False
    path = url.split("?")[0]
    if path.startswith("/api/"):
        return any(m == "GET" and re.fullmatch(p, path) for m, p, *_ in srv.ROUTES)
    page = {"/admin/ledning": "ledning.html", "/admin/budget": "budget.html", "/admin/project-status": "project-status.html",
            "/admin/development": "development.html", "/admin/system": "systemadmin.html", "/admin/mcp": "mcp.html", "/admin/my-workspace": "workspace.html", "/admin/kvalitet": "quality.html", "/display": "display.html"}.get(path) or ("display.html" if path.startswith("/display/") else path.lstrip("/"))
    return os.path.isfile(os.path.join(srv.STATIC, page))


def center(h, u):
    reg = _read("features.json")
    st = _read("project-status.json")
    tasks = {t["id"]: t for m in st.get("modules", []) for t in m["tasks"]}
    feats = []
    for f in reg.get("features", []):
        ts = [tasks[t] for t in f.get("tasks", []) if t in tasks]
        w = sum(t["weight"] for t in ts)
        x = dict(f)
        x["completion"] = round(sum(t["weight"] * FACT.get(t["status"], 0) for t in ts) / w * 100) if w else None
        x["tested_pct"] = round(sum(t["weight"] for t in ts if t["status"] == "tested") / w * 100) if w else None
        x["task_status"] = [{"id": t["id"], "title": t["title"], "status": t["status"]} for t in ts]
        x["link_ok"] = _link_ok(f.get("url"))
        if f.get("url") and x["link_ok"] is False:
            x["status"] = "blocked"
            x["known_issues"] = (x.get("known_issues") or "") + " Länken fungerar inte (sidan saknas)."
        feats.append(x)
    with srv.db_lock:
        c = srv.db()
        fb = [dict(r) for r in c.execute("SELECT f.*, u.username FROM dev_feedback f LEFT JOIN users u ON u.id=f.user_id ORDER BY f.id DESC LIMIT 300")]
        groups = [{"id": r[0], "name": r[1], "perms": json.loads(r[2] or "[]")} for r in c.execute("SELECT id, name, perms FROM perm_groups ORDER BY id")]
        try:
            profiles = [{"id": r[0], "name": r[1], "views": json.loads(r[2] or "[]"), "settings": json.loads(r[3] or "{}"), "private": bool(r[4])}
                        for r in c.execute("SELECT id, name, views, settings, private FROM disp_profiles ORDER BY id")]
            devices = [{"id": r[0], "name": r[1], "profile_id": r[2], "last_seen": r[3], "revoked": bool(r[4]), "paired": bool(r[5])}
                       for r in c.execute("SELECT id, name, profile_id, last_seen, revoked, token_hash IS NOT NULL FROM disp_devices")]
        except Exception:
            profiles, devices = [], []
    env = os.environ.get("LAGER_ENV") or srv.get_setting("env", "") or "utveckling"
    h.send_json({"features": feats, "updated": reg.get("updated"), "status_updated": st.get("updated"), "feedback": fb, "kinds": KINDS,
                 "groups": groups, "profiles": profiles, "devices": devices, "env": env,
                 "admin_perms": sorted(srv.ADMIN_PERMS)})


def feedback_add(h, u):
    d = h.body()
    fid = srv.txt(d, "feature_id", 80)
    kind = d.get("kind") if d.get("kind") in KINDS else "comment"
    if not fid:
        raise srv.ApiError(400, "Funktion saknas")
    pr = d.get("priority") if d.get("priority") in ("low", "normal", "high", "critical") else "normal"
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dev_feedback(feature_id,kind,priority,comment,user_id,at) VALUES(?,?,?,?,?,?)",
                  (fid, kind, pr, srv.txt(d, "comment", 4000), u["id"], srv.now()))
        c.commit()
    h.send_json({"ok": True})


def feedback_update(h, u, fid):
    d = h.body()
    st = d.get("status") if d.get("status") in ("open", "done", "wontfix") else "open"
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE dev_feedback SET status=? WHERE id=?", (st, fid))
        c.commit()
    h.send_json({"ok": True})


def feedback_export(h, u):
    """Öppen återkoppling som Markdown – klistra in till Claude i nästa utvecklingssession."""
    reg = {f["id"]: f["name"] for f in _read("features.json").get("features", [])}
    with srv.db_lock:
        rows = [dict(r) for r in srv.db().execute("SELECT f.*, u.username FROM dev_feedback f LEFT JOIN users u ON u.id=f.user_id "
                                                   "WHERE f.status='open' ORDER BY CASE f.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, f.id")]
    lines = [f"# Återkoppling från utvecklingscentret ({srv.now()[:16]})", ""]
    for r in rows:
        lines.append(f"- **{reg.get(r['feature_id'], r['feature_id'])}** – {KINDS.get(r['kind'], r['kind'])} (prioritet {r['priority']}, {r['at'][:16]}, {r['username'] or ''}): {r['comment'] or ''}")
    h.send_bytes("\n".join(lines).encode("utf-8"), "text/markdown; charset=utf-8", "aterkoppling.md")


ROUTES = [
    ("GET", r"/api/dev/center", center, "manage_users"),
    ("POST", r"/api/dev/feedback", feedback_add, "manage_users"),
    ("PUT", r"/api/dev/feedback/(\d+)", feedback_update, "manage_users"),
    ("GET", r"/api/dev/feedback/export", feedback_export, "manage_users"),
]
