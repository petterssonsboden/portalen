"""Gemensamt notifieringscenter för alla moduler.

Moduler skapar notiser med notify(...). En notis med samma dedup-nyckel som redan är öppen uppdateras i stället
för att dupliceras. Kontroller (CHECKS) körs högst varannan minut när någon tittar på notiserna och stänger själva
notisen när orsaken försvinner. Synlighet: admin ser allt, annars ägaren eller den som har notisens behörighet.
Kanaler utöver appen (e-post/SMS) läggs till senare via samma tabell (kolumnen channels).
"""
import json
import time

srv = None
PRIO = {"critical": 0, "high": 1, "normal": 2, "low": 3}
PRIO_SV = {"critical": "Kritisk", "high": "Hög", "normal": "Normal", "low": "Låg"}
STATUS_SV = {"open": "Öppen", "ack": "Påbörjad", "done": "Klar"}
_last_check = [0.0]


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript("""
    CREATE TABLE IF NOT EXISTS notifications (
      id INTEGER PRIMARY KEY AUTOINCREMENT, module TEXT NOT NULL, priority TEXT NOT NULL DEFAULT 'normal',
      title TEXT NOT NULL, body TEXT, source TEXT, ref_type TEXT, ref_id TEXT, action TEXT, link TEXT,
      perm TEXT, owner TEXT, due TEXT, status TEXT NOT NULL DEFAULT 'open', dedup_key TEXT, channels TEXT,
      created_at TEXT, updated_at TEXT, history TEXT NOT NULL DEFAULT '[]');
    CREATE INDEX IF NOT EXISTS notif_open ON notifications(status, dedup_key);
    """)


def _hist(row_hist, what, who="system"):
    h = json.loads(row_hist or "[]")
    h.append({"at": srv.now(), "what": what, "by": who})
    return json.dumps(h[-50:], ensure_ascii=False)


def notify(module, title, body="", priority="normal", perm="manage_users", owner=None, due=None, action=None, link=None,
           source=None, ref_type=None, ref_id=None, dedup_key=None, c=None):
    """Skapa eller uppdatera en notis. Returnerar id."""
    own = c is None
    c = c or srv.db()
    key = dedup_key or f"{module}:{title}"
    r = c.execute("SELECT id, history, title, body FROM notifications WHERE dedup_key=? AND status!='done'", (key,)).fetchone()
    if r:
        if (r["title"], r["body"] or "") != (title, body or ""):
            c.execute("UPDATE notifications SET title=?, body=?, priority=?, due=?, updated_at=?, history=? WHERE id=?",
                      (title, body, priority, due, srv.now(), _hist(r["history"], "uppdaterad"), r["id"]))
        nid = r["id"]
    else:
        cur = c.execute("INSERT INTO notifications(module, priority, title, body, source, ref_type, ref_id, action, link, perm, owner, due, dedup_key,"
                        " created_at, updated_at, history) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (module, priority, title, body, source, ref_type, ref_id, action, link, perm, owner, due, key, srv.now(), srv.now(),
                         _hist("[]", "skapad")))
        nid = cur.lastrowid
    if own:
        c.commit()
    return nid


def resolve(dedup_key, why="orsaken är åtgärdad", c=None):
    own = c is None
    c = c or srv.db()
    for r in c.execute("SELECT id, history FROM notifications WHERE dedup_key=? AND status!='done'", (dedup_key,)).fetchall():
        c.execute("UPDATE notifications SET status='done', updated_at=?, history=? WHERE id=?", (srv.now(), _hist(r["history"], "stängd: " + why), r["id"]))
    if own:
        c.commit()


# ---- kontroller som skapar och stänger notiser av sig själva
def _check_fortnox(c):
    err = (srv.get_setting("fx_last_error", "") or "").strip()
    if err:
        notify("sales", "Fortnox-hämtningen gav fel", err[:400], "high", "manage_users", link="/#fortnox",
               action="Öppna Fortnox → Anslutning och tryck Hämta nu. Kvarstår felet: koppla om och testa behörigheterna.", dedup_key="fx:error", c=c)
    else:
        resolve("fx:error", c=c)


def _check_budget(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='bud_versions'").fetchone():
        return
    waiting = c.execute("SELECT id, name, year FROM bud_versions WHERE status='approved'").fetchall()
    keys = set()
    for v in waiting:
        k = f"budget:approved:{v['id']}"
        keys.add(k)
        notify("sales", f"Budget {v['year']} är godkänd men inte aktiverad", f"Versionen \"{v['name']}\" väntar på aktivering.", "normal",
               "budget_admin", link="/admin/budget#versioner", action="Aktivera versionen om den ska gälla – skärmarna jämför annars mot fjolåret.",
               dedup_key=k, c=c)
    for r in c.execute("SELECT DISTINCT dedup_key FROM notifications WHERE dedup_key LIKE 'budget:approved:%' AND status!='done'").fetchall():
        if r[0] not in keys:
            resolve(r[0], c=c)


def _check_workspace(c):
    """Beslut och tester som väntar på Mattias → en notis var, stängs när de är hanterade."""
    try:
        import workspace
        feats = workspace._read("features.json").get("features", [])
        dw = [d for d in workspace._decisions(c) if d["waiting"]]
        tw = [t for t in workspace._tests(c, feats) if t["waiting"]]
    except Exception as e:
        print("Arbetsytekontroll:", e)
        return
    for key, items, title, link, prio in (("ws:decisions", dw, "{n} beslut väntar på dig", "/admin/my-workspace#beslut", "normal"),
                                         ("ws:tests", tw, "{n} funktioner är redo att testa", "/admin/my-workspace#test", "normal")):
        if items:
            hi = any(i.get("priority") in ("critical", "high") for i in items)
            notify("sales", title.format(n=len(items)), ", ".join((i.get("question") or i.get("name") or "")[:60] for i in items[:4]),
                   "high" if hi else prio, "manage_users", link=link, dedup_key=key, c=c)
        else:
            resolve(key, c=c)


# Nycklar med utgångsdatum (Mattias 2026-12-08: "Portalen får varna"). Datumet skrivs in där nyckeln läggs in; själva nyckeln
# läses aldrig här – bara om den finns. Varning 14 dagar före, hög prioritet sista 3 dagarna, kritisk när den har gått ut.
KEY_EXPIRY = [("mcp_tunnel_key", "OpenAI-tunnelns API-nyckel", "/admin/mcp", "ChatGPT når inte Portalen när den har gått ut."),
              ("ai_key", "Anthropic API-nyckeln (Claude)", "/?app=1&open=ai#insights", "AI-funktionerna slutar svara när den har gått ut."),
              ("ai_xkey", "xAI-nyckeln (Grok)", "/?app=1&open=ai#insights", "Grok slutar svara när den har gått ut."),
              ("ai_okey", "OpenAI API-nyckeln", "/?app=1&open=ai#insights", "OpenAI slutar svara när den har gått ut.")]
WARN_DAYS = 14


def key_expiry(get=None, today=None):
    """[{key, name, expires, days_left, level}] för nycklar som finns och har ett utgångsdatum. level: ok | soon | urgent | expired."""
    import datetime
    get = get or srv.get_setting
    today = today or datetime.date.today()
    out = []
    for k, name, link, why in KEY_EXPIRY:
        exp = (get(k + "_expires", "") or "").strip()
        if not exp or not get(k, ""):
            continue
        try:
            d = datetime.date.fromisoformat(exp)
        except ValueError:
            continue
        left = (d - today).days
        out.append({"key": k, "name": name, "expires": exp, "days_left": left, "link": link, "why": why,
                    "level": "expired" if left < 0 else "urgent" if left <= 3 else "soon" if left <= WARN_DAYS else "ok"})
    return out


def _check_key_expiry(c):
    seen = set()
    for x in key_expiry():
        dk = "keyexp:" + x["key"]
        if x["level"] == "ok":
            continue
        seen.add(dk)
        title = f"{x['name']} har gått ut" if x["level"] == "expired" else f"{x['name']} går ut om {x['days_left']} dag{'' if x['days_left'] == 1 else 'ar'}" if x["days_left"] else f"{x['name']} går ut i dag"
        notify("system", title, f"Utgångsdatum {x['expires']}. {x['why']}", {"expired": "critical", "urgent": "high"}.get(x["level"], "normal"), "manage_users",
               link=x["link"], due=x["expires"], action="Skapa en ny nyckel hos leverantören, lägg in den i Portalen och ange det nya utgångsdatumet.", dedup_key=dk, c=c)
    for r in c.execute("SELECT DISTINCT dedup_key FROM notifications WHERE dedup_key LIKE 'keyexp:%' AND status!='done'").fetchall():
        if r[0] not in seen:
            resolve(r[0], "nyckeln är förnyad eller borttagen", c=c)


def set_expiry(c, key, value):
    """Sparar utgångsdatum (ÅÅÅÅ-MM-DD eller tomt) för en nyckel i KEY_EXPIRY."""
    import datetime
    if key not in {k for k, *_ in KEY_EXPIRY}:
        raise srv.ApiError(400, "Okänd nyckel")
    v = str(value or "").strip()[:10]
    if v:
        try:
            datetime.date.fromisoformat(v)
        except ValueError:
            raise srv.ApiError(400, "Utgångsdatum ska skrivas ÅÅÅÅ-MM-DD")
    c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key + "_expires", v))
    _last_check[0] = 0.0   # nästa visning av notiserna kör kontrollen direkt


CHECKS = [_check_fortnox, _check_budget, _check_workspace, _check_key_expiry]


def run_checks(force=False):
    if not force and time.time() - _last_check[0] < 120:
        return
    _last_check[0] = time.time()
    with srv.db_lock:
        c = srv.db()
        for fn in CHECKS:
            try:
                fn(c)
            except Exception as e:  # en trasig kontroll får inte stoppa de andra
                print("Notiskontroll misslyckades:", fn.__name__, e)
        c.commit()


def _visible(u):
    ps = srv.perms_of(u)
    admin = "manage_users" in ps

    def ok(r):
        return admin or (r["owner"] and r["owner"] == u["username"]) or (r["perm"] and r["perm"] in ps)
    return ok


def list_notes(h, u):
    run_checks()
    st = h.query.get("status", "active")
    where = "status!='done'" if st == "active" else "1=1"
    rows = [dict(r) for r in srv.db().execute(f"SELECT * FROM notifications WHERE {where} ORDER BY id DESC LIMIT 300")]
    ok = _visible(u)
    rows = [r for r in rows if ok(r)]
    rows.sort(key=lambda r: (r["status"] == "done", PRIO.get(r["priority"], 2), r["due"] or "9999", -r["id"]))
    for r in rows:
        r["history"] = json.loads(r["history"] or "[]")
        r["priority_sv"], r["status_sv"] = PRIO_SV.get(r["priority"], r["priority"]), STATUS_SV.get(r["status"], r["status"])
    h.send_json({"notes": rows, "open": sum(1 for r in rows if r["status"] == "open")})


def set_note(h, u, nid):
    d = h.body()
    st = d.get("status")
    if st not in STATUS_SV:
        raise srv.ApiError(400, "Ogiltig status")
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone()
        if not r or not _visible(u)(r):
            raise srv.ApiError(404, "Notisen finns inte")
        c.execute("UPDATE notifications SET status=?, updated_at=?, history=? WHERE id=?",
                  (st, srv.now(), _hist(r["history"], f"{STATUS_SV[st]}" + (f": {d['comment']}" if d.get("comment") else ""), u["username"]), nid))
        c.commit()
    h.send_json({"ok": True})


ROUTES = [
    ("GET", r"/api/notiser", list_notes, "any"),
    ("PUT", r"/api/notiser/(\d+)", set_note, "any"),
]
