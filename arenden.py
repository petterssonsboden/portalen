"""Reklamationer och leveransavvikelser (etapp 6 i sälj- och marknadsstödet, Mattias 2026-12-09).

Den som tar emot ärendet registrerar det (sidan Sälj → Ärenden, eller från kunden i ringlistan och på kundsidan).
Obligatoriskt: kund, typ, orsak, beskrivning, vad kunden väntar på, ägare och uppföljningsdatum. Valfritt: artikel, order- eller
fakturanummer, bäst före/batch. Status: öppet → väntar på kund → åtgärdat (den som stänger anger åtgärden). Allt loggas.
Påminnelse till ägaren när uppföljningsdatumet passerat. Ärenden som kan gälla livsmedelssäkerhet (bock, föreslås vid kvalitet och
hållbarhet) ger direkt en notis till dem med behörigheten Kvalitet och till personerna i inställningen case_food_notify (standard MattiasW).
Ärendet visar kundens kreditfakturor från Fortnox efter ärendets datum (bara läsning) och stängs aldrig automatiskt.
Inget skrivs till Fortnox.
"""
import re
from datetime import date, timedelta

srv = None
READ = ("calls", "calls_admin", "sale", "quality_admin", "mgmt_view", "manage_users")
WRITE = ("calls", "calls_admin", "sale", "quality_admin", "manage_users")
KINDS = {"reklamation": "Reklamation", "avvikelse": "Leveransavvikelse"}
REASONS = {"kvalitet": "Kvalitet", "fel_vara": "Fel vara", "saknad_vara": "Saknad vara", "skadad_vara": "Skadad vara", "forsenad": "Försenad leverans",
           "hallbarhet": "Hållbarhet / datum", "pris_faktura": "Pris / faktura", "annat": "Annat"}
FOOD_REASONS = ("kvalitet", "hallbarhet")
WAITING = {"kreditering": "Kreditering", "ersattning": "Ersättningsleverans", "besked": "Besked", "inget": "Inget"}
STATUS = {"oppet": "Öppet", "vantar": "Väntar på kund", "atgardat": "Åtgärdat"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_case (
  id INTEGER PRIMARY KEY,
  customer_number TEXT NOT NULL,
  kind TEXT NOT NULL,
  reason TEXT NOT NULL,
  description TEXT NOT NULL,
  waiting_for TEXT NOT NULL,
  owner_id INTEGER NOT NULL,
  follow_up TEXT NOT NULL,
  article_number TEXT NOT NULL DEFAULT '',
  ref_doc TEXT NOT NULL DEFAULT '',
  batch TEXT NOT NULL DEFAULT '',
  food_safety INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'oppet',
  resolution TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, updated_at TEXT, updated_by INTEGER, closed_at TEXT, closed_by INTEGER
);
CREATE INDEX IF NOT EXISTS crm_case_cust ON crm_case(customer_number, status);
CREATE TABLE IF NOT EXISTS crm_case_log (
  id INTEGER PRIMARY KEY, case_id INTEGER, at TEXT, who TEXT, what TEXT
);
"""
_CONTACT = re.compile(r"(?:\+?\d[\d\s-]{6,}\d)|(?:[\w.+-]+@[\w-]+\.[\w.]+)")


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    try:
        import notify
        if _check not in notify.CHECKS:
            notify.CHECKS.append(_check)
    except Exception:
        pass


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _users(c):
    """Aktiva personal-användare (inte kundinloggningar): {id: (namn, användarnamn)}."""
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    cust = "AND COALESCE(customer_number,'')=''" if "customer_number" in cols else ""
    return {r[0]: (r[1] or r[2], r[2]) for r in c.execute(
        f"SELECT id, display_name, username FROM users WHERE active=1 AND COALESCE(deleted,0)=0 AND role<>'counter' {cust} ORDER BY display_name COLLATE NOCASE")}


def _row(r, users, names, arts, today):
    d = dict(r)
    d.update({"customer": names.get(r["customer_number"], r["customer_number"]), "article": arts.get(r["article_number"], "") if r["article_number"] else "",
              "kind_sv": KINDS.get(r["kind"], r["kind"]), "reason_sv": REASONS.get(r["reason"], r["reason"]), "waiting_sv": WAITING.get(r["waiting_for"], r["waiting_for"]),
              "status_sv": STATUS.get(r["status"], r["status"]), "owner": users.get(r["owner_id"], ("(okänd)", ""))[0],
              "overdue": r["status"] != "atgardat" and r["follow_up"] < today.isoformat(), "food_safety": bool(r["food_safety"])})
    return d


def credits(c, cn, since):
    """Kreditfakturor till kunden från och med datumet (bara läsning)."""
    try:
        return [{"doc": r[0], "date": r[1], "total": r[2]} for r in c.execute(
            "SELECT doc, invoice_date, total FROM fx_cinvoices WHERE customer_number=? AND credit=1 AND cancelled=0 AND invoice_date>=? ORDER BY invoice_date", (cn, since))]
    except Exception:
        return []


def build(c, today=None, cn=None, status=None, owner_id=None):
    today = today or date.today()
    users = _users(c)
    names = {r[0]: r[1] or "" for r in c.execute("SELECT customer_number, name FROM fx_customers")}
    arts = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    sql, args = "SELECT * FROM crm_case WHERE 1=1", []
    if cn:
        sql += " AND customer_number=?"; args.append(cn)
    if owner_id:
        sql += " AND owner_id=?"; args.append(owner_id)
    rows = [_row(r, users, names, arts, today) for r in c.execute(sql + " ORDER BY (status='atgardat'), follow_up, id DESC", args)]
    if status == "oppna":
        rows = [x for x in rows if x["status"] != "atgardat"]
    elif status == "forsenade":
        rows = [x for x in rows if x["overdue"]]
    elif status == "livsmedel":
        rows = [x for x in rows if x["food_safety"] and x["status"] != "atgardat"]
    elif status in STATUS:
        rows = [x for x in rows if x["status"] == status]
    for x in rows:
        x["credits"] = credits(c, x["customer_number"], (x["created_at"] or "")[:10])
    return rows


def open_by_customer(c, today=None):
    """{kund: [öppna ärenden]} – till ringlistan och säljplanen."""
    out = {}
    try:
        for x in build(c, today, status="oppna"):
            out.setdefault(x["customer_number"], []).append(x)
    except Exception:
        pass
    return out


# ------------------------------------------------------------------ notiser
def _food_notify(c, x):
    import notify
    if not x["food_safety"] or x["status"] == "atgardat":
        notify.resolve(f"case:food:{x['id']}", "ärendet är åtgärdat eller inte längre markerat", c=c)
        for un in _food_users():
            notify.resolve(f"case:food:{x['id']}:{un}", "ärendet är åtgärdat eller inte längre markerat", c=c)
        return
    title = f"Livsmedelssäkerhet: {x['kind_sv'].lower()} från {x['customer']}"
    body = f"{x['reason_sv']}{' · ' + x['article_number'] + ' ' + x['article'] if x['article_number'] else ''}{' · batch/bäst före ' + x['batch'] if x['batch'] else ''}: {x['description'][:300]}"
    kw = dict(priority="high", action="Bedöm om produkten behöver spärras eller dras tillbaka.", link=f"/arenden?id={x['id']}", c=c)
    notify.notify("arenden", title, body, perm="quality_admin", dedup_key=f"case:food:{x['id']}", **kw)
    for un in _food_users():
        notify.notify("arenden", title, body, perm=None, owner=un, dedup_key=f"case:food:{x['id']}:{un}", **kw)


def _food_users():
    v = srv.get_setting("case_food_notify", "MattiasW") if srv else "MattiasW"
    return [s.strip() for s in str(v or "").split(",") if s.strip()]


def _check(c):
    """Påminnelse till ägaren när uppföljningsdatumet har passerat; stängs när ärendet är uppdaterat eller åtgärdat."""
    import notify
    today = date.today().isoformat()
    users = _users(c)
    keys = set()
    for r in c.execute("SELECT id, customer_number, owner_id, follow_up, kind FROM crm_case WHERE status<>'atgardat' AND follow_up<?", (today,)).fetchall():
        k = f"case:due:{r['id']}"
        keys.add(k)
        nm = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (r["customer_number"],)).fetchone()
        notify.notify("arenden", f"Följ upp ärende: {(nm[0] if nm else r['customer_number'])}", f"{KINDS.get(r['kind'], r['kind'])}, uppföljning {r['follow_up']}",
                      "normal", perm=None, owner=users.get(r["owner_id"], ("", ""))[1] or None, link=f"/arenden?id={r['id']}",
                      action="Uppdatera ärendet, sätt nytt uppföljningsdatum eller stäng det.", dedup_key=k, c=c)
    for (k,) in c.execute("SELECT DISTINCT dedup_key FROM notifications WHERE dedup_key LIKE 'case:due:%' AND status!='done'").fetchall():
        if k not in keys:
            notify.resolve(k, "ärendet är uppdaterat eller åtgärdat", c=c)


# ------------------------------------------------------------------ webb
def _who(u):
    return (u["display_name"] or u["username"]) if u else ""


def _clean(c, d, cur=None):
    def pick(key, allowed, label):
        v = str(d.get(key, cur[key] if cur else "") or "")
        if v not in allowed:
            raise srv.ApiError(400, f"Välj {label}")
        return v
    out = {"kind": pick("kind", KINDS, "typ (reklamation eller leveransavvikelse)"), "reason": pick("reason", REASONS, "orsak"),
           "waiting_for": pick("waiting_for", WAITING, "vad kunden väntar på")}
    desc = str(d.get("description", cur["description"] if cur else "") or "").strip()[:2000]
    if not desc:
        raise srv.ApiError(400, "Beskriv ärendet")
    out["description"] = desc
    try:
        oid = int(d.get("owner_id", cur["owner_id"] if cur else 0) or 0)
    except (TypeError, ValueError):
        oid = 0
    if oid not in _users(c):
        raise srv.ApiError(400, "Välj ägare")
    out["owner_id"] = oid
    fu = _d(d.get("follow_up", cur["follow_up"] if cur else ""))
    if not fu:
        raise srv.ApiError(400, "Ange uppföljningsdatum (ÅÅÅÅ-MM-DD)")
    if not cur and fu < date.today():
        raise srv.ApiError(400, "Uppföljningsdatumet kan inte ligga bakåt i tiden")
    if fu > date.today() + timedelta(days=366):
        raise srv.ApiError(400, "Uppföljningen ska vara inom ett år")
    out["follow_up"] = fu.isoformat()
    art = str(d.get("article_number", cur["article_number"] if cur else "") or "").strip()
    if art and not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
        raise srv.ApiError(400, f"Artikeln {art} finns inte i Fortnox-registret")
    out["article_number"] = art
    out["ref_doc"] = str(d.get("ref_doc", cur["ref_doc"] if cur else "") or "").strip()[:40]
    out["batch"] = str(d.get("batch", cur["batch"] if cur else "") or "").strip()[:60]
    out["food_safety"] = 1 if d.get("food_safety", bool(cur["food_safety"]) if cur else False) else 0
    return out


def api_meta(h, u):
    with srv.db_lock:
        c = srv.db()
        users = _users(c)
    h.send_json({"kinds": KINDS, "reasons": REASONS, "food_reasons": list(FOOD_REASONS), "waiting": WAITING, "status": STATUS,
                 "users": [{"id": k, "name": v[0]} for k, v in users.items()], "me": u["id"], "can_edit": any(srv.can(u, p) for p in WRITE)})


def api_list(h, u):
    q = h.query
    with srv.db_lock:
        c = srv.db()
        rows = build(c, cn=q.get("kund") or None, status=q.get("status") or None, owner_id=u["id"] if q.get("mina") else None)
        if q.get("id"):
            rows = [x for x in rows if str(x["id"]) == str(q["id"])] or [x for x in build(c) if str(x["id"]) == str(q["id"])]
    h.send_json({"cases": rows})


def api_add(h, u):
    d = h.body() or {}
    cn = str(d.get("customer_number") or "").strip()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM fx_customers WHERE customer_number=?", (cn,)).fetchone():
            raise srv.ApiError(400, "Välj kund")
        v = _clean(c, d)
        ts = srv.now()
        cid = c.execute("INSERT INTO crm_case(customer_number, kind, reason, description, waiting_for, owner_id, follow_up, article_number, ref_doc, batch, food_safety, status, "
                        "created_at, created_by, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?, 'oppet', ?,?,?,?)",
                        (cn, v["kind"], v["reason"], v["description"], v["waiting_for"], v["owner_id"], v["follow_up"], v["article_number"], v["ref_doc"], v["batch"],
                         v["food_safety"], ts, u["id"], ts, u["id"])).lastrowid
        c.execute("INSERT INTO crm_case_log(case_id, at, who, what) VALUES(?,?,?,?)", (cid, ts, _who(u), f"nytt: {KINDS[v['kind']]}, {REASONS[v['reason']]}"))
        x = [y for y in build(c, cn=cn) if y["id"] == cid][0]
        _food_notify(c, x)
        c.commit()
    h.send_json({"ok": True, "id": cid})


def api_update(h, u, cid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM crm_case WHERE id=?", (int(cid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Ärendet finns inte")
        v = _clean(c, d, cur)
        st = str(d.get("status") or cur["status"])
        if st not in STATUS:
            raise srv.ApiError(400, "Okänd status")
        res = str(d.get("resolution", cur["resolution"]) or "").strip()[:1000]
        if st == "atgardat" and not res:
            raise srv.ApiError(400, "Skriv vilken åtgärd som gjordes innan ärendet stängs")
        ts = srv.now()
        changes = [f"{k}: {cur[k]} → {v[k]}" for k in v if str(cur[k]) != str(v[k]) and k != "description"]
        if cur["description"] != v["description"]:
            changes.append("beskrivningen ändrad")
        if st != cur["status"]:
            changes.append(f"status: {STATUS[cur['status']]} → {STATUS[st]}")
        if res != cur["resolution"]:
            changes.append("åtgärd: " + res[:120])
        note = str(d.get("note") or "").strip()[:500]
        if note:
            changes.append("anteckning: " + note)
        closed = (ts, u["id"]) if st == "atgardat" and cur["status"] != "atgardat" else ((None, None) if st != "atgardat" else (cur["closed_at"], cur["closed_by"]))
        c.execute("UPDATE crm_case SET kind=?, reason=?, description=?, waiting_for=?, owner_id=?, follow_up=?, article_number=?, ref_doc=?, batch=?, food_safety=?, "
                  "status=?, resolution=?, updated_at=?, updated_by=?, closed_at=?, closed_by=? WHERE id=?",
                  (v["kind"], v["reason"], v["description"], v["waiting_for"], v["owner_id"], v["follow_up"], v["article_number"], v["ref_doc"], v["batch"], v["food_safety"],
                   st, res, ts, u["id"], closed[0], closed[1], cur["id"]))
        c.execute("INSERT INTO crm_case_log(case_id, at, who, what) VALUES(?,?,?,?)", (cur["id"], ts, _who(u), "; ".join(changes) or "sparat utan ändring"))
        x = [y for y in build(c, cn=cur["customer_number"]) if y["id"] == cur["id"]][0]
        _food_notify(c, x)
        _check(c)
        c.commit()
    h.send_json({"ok": True})


def api_log(h, u, cid):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM crm_case_log WHERE case_id=? ORDER BY id DESC", (int(cid),))]})


def api_customers(h, u):
    """Kundsök för ärenden (även för Kvalitet). Inga kontaktuppgifter."""
    words = (h.query.get("q") or "").lower().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT customer_number, name, city FROM fx_customers WHERE active=1 ORDER BY name COLLATE NOCASE").fetchall()
    out = [{"customer_number": r[0], "name": r[1], "city": r[2] or ""} for r in rows if all(w in f"{r[1]} {r[0]} {r[2] or ''}".lower() for w in words)]
    h.send_json({"customers": out[:40]})


def scrub(s):
    return _CONTACT.sub("(kontaktuppgift borttagen)", s or "")


ROUTES = [("GET", r"/api/arenden/meta", api_meta, READ),
          ("GET", r"/api/arenden/kunder", api_customers, WRITE),
          ("GET", r"/api/arenden", api_list, READ),
          ("POST", r"/api/arenden", api_add, WRITE),
          ("PUT", r"/api/arenden/(\d+)", api_update, WRITE),
          ("GET", r"/api/arenden/(\d+)/logg", api_log, READ)]
