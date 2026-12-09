"""Listningar och återköp (etapp 5 i sälj- och marknadsstödet, Mattias 2026-12-09).

Säljaren registrerar en listning per butik och artikel: prospekt → erbjuden → bekräftad listning (eller avlistad). En bekräftad listning
registreras också med en bock i dialogen Registrera säljkontakt, för artikeln som erbjöds.
Ur ordrarna räknas (bara läsning): första order efter listningen, antal återköp, senaste order och läget:
  - väntar på första order (sen om det gått mer än FIRST_DAYS dagar)
  - aktiv (senaste order inom 1,5 × butikens köpintervall för artikeln)
  - sen med återköp (längre än så sedan senaste ordern)
Köpintervallet är medianen mellan butikens ordrar på artikeln sedan listningen, annars DEFAULT_INTERVAL dagar.
Köp före listningen redovisas för sig ("köpte artikeln före listningen") och räknas inte som första order.
Ordrar = Fortnox-ordrar som inte är makulerade, plus direktorder och kampanjorder sparade i Portalen (leveransdag). Lagersaldot används inte.
"""
import statistics
from collections import defaultdict
from datetime import date, timedelta

srv = None
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
STATUS = {"prospekt": "Prospekt", "erbjuden": "Erbjuden", "listad": "Bekräftad listning", "avlistad": "Avlistad"}
STATE = {"forsta": "Väntar på första order", "forsta_sen": "Ingen första order – sen", "aktiv": "Aktiv", "sen": "Sen med återköp"}
FIRST_DAYS = 14
DEFAULT_INTERVAL = 21
SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_listing (
  id INTEGER PRIMARY KEY,
  customer_number TEXT NOT NULL,
  article_number TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'listad',
  listed_on TEXT,                     -- datum för bekräftad listning
  note TEXT NOT NULL DEFAULT '',
  seller TEXT NOT NULL DEFAULT '',
  activity_id INTEGER,                -- säljkontakten som registrerade listningen
  created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT,
  UNIQUE(customer_number, article_number)
);
CREATE TABLE IF NOT EXISTS crm_listing_log (
  id INTEGER PRIMARY KEY, listing_id INTEGER, at TEXT, who TEXT, what TEXT
);
"""


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _orders(c, pairs):
    """{(kund, artikel): [leveransdagar]} för de par som efterfrågas."""
    out = defaultdict(set)
    if not pairs:
        return out
    custs = sorted({p[0] for p in pairs})
    q = ",".join("?" * len(custs))
    for cn, a, dd, od in c.execute(f"SELECT o.customer_number, r.article_number, o.delivery_date, o.order_date FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc "
                                   f"WHERE o.cancelled=0 AND o.customer_number IN ({q}) AND COALESCE(r.ordered, r.delivered, 0)>0", custs):
        if (cn, a) in pairs:
            d = _d(dd) or _d(od)
            if d:
                out[(cn, a)].add(d)
    for tbl, rows in (("do_orders", "do_rows"), ("camp_orders", "camp_order_rows")):
        try:
            for cn, a, dd in c.execute(f"SELECT o.customer_number, r.article_number, o.delivery_date FROM {rows} r JOIN {tbl} o ON o.id=r.order_id "
                                       f"WHERE o.status<>'makulerad' AND o.customer_number IN ({q}) AND r.qty>0", custs):
                if (cn, a) in pairs and _d(dd):
                    out[(cn, a)].add(_d(dd))
        except Exception:
            pass
    return out


def follow(c, rows, today=None):
    """Lägger till första order, återköp, senaste order och läge på varje rad (dict med customer_number, article_number, status, listed_on)."""
    today = today or date.today()
    pairs = {(r["customer_number"], r["article_number"]) for r in rows}
    orders = _orders(c, pairs)
    for r in rows:
        ds = sorted(orders.get((r["customer_number"], r["article_number"]), ()))
        lo = _d(r.get("listed_on"))
        before = [d for d in ds if lo and d < lo]
        after = [d for d in ds if lo and d >= lo]
        r.update({"first_order": None, "orders_after": 0, "reorders": 0, "last_order": None, "interval": None, "state": None, "state_sv": None,
                  "days_since": None, "bought_before": bool(before), "last_before": before[-1].isoformat() if before else None})
        if r["status"] != "listad" or not lo:
            continue
        if not after:
            waited = (today - lo).days
            r["state"] = "forsta_sen" if waited > FIRST_DAYS else "forsta"
            r["days_since"] = waited
        else:
            gaps = [(b - a).days for a, b in zip(after, after[1:]) if (b - a).days > 0]
            iv = int(statistics.median(gaps)) if gaps else DEFAULT_INTERVAL
            since = (today - after[-1]).days
            r.update({"first_order": after[0].isoformat(), "orders_after": len(after), "reorders": len(after) - 1, "last_order": after[-1].isoformat(),
                      "interval": iv, "days_since": since, "state": "sen" if since > max(1.5 * iv, 7) else "aktiv"})
        r["state_sv"] = STATE[r["state"]]
    return rows


def build(c, today=None, status=None, seller=None, q=None, cn=None):
    today = today or date.today()
    import insikter, crm
    sysr = crm.system_refs()
    own = {k: s for k, s in insikter._owners(c, today).items() if not crm.is_system_ref(s, sysr)}
    names = {r[0]: r[1] or "" for r in c.execute("SELECT customer_number, name FROM fx_customers")}
    arts = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    sql, args = "SELECT * FROM crm_listing", []
    if cn:
        sql, args = sql + " WHERE customer_number=?", [cn]
    rows = [dict(r) for r in c.execute(sql + " ORDER BY COALESCE(listed_on, created_at) DESC, id DESC", args)]
    for r in rows:
        r["customer"] = names.get(r["customer_number"], r["customer_number"])
        r["article"] = arts.get(r["article_number"], "")
        r["status_sv"] = STATUS.get(r["status"], r["status"])
        r["responsible"] = own.get(r["customer_number"]) or r["seller"] or ""
    follow(c, rows, today)
    if status:
        rows = [r for r in rows if r["status"] == status or r["state"] == status or (status == "uppfoljning" and r["state"] in ("forsta_sen", "sen"))]
    if seller:
        s = seller.lower()
        rows = [r for r in rows if s in (r["responsible"] or "").lower() or s in (r["seller"] or "").lower()]
    if q:
        ws = q.lower().split()
        rows = [r for r in rows if all(w in f"{r['customer']} {r['customer_number']} {r['article_number']} {r['article']}".lower() for w in ws)]
    cnt = defaultdict(int)
    for r in rows:
        cnt[r["state"] or r["status"]] += 1
    return {"rows": rows, "counts": dict(cnt), "status": STATUS, "states": STATE, "first_days": FIRST_DAYS, "default_interval": DEFAULT_INTERVAL,
            "notes": [f"Första order = första order på artikeln med leveransdag från listningsdagen. Sen utan första order: mer än {FIRST_DAYS} dagar.",
                      f"Sen med återköp: längre sedan senaste ordern än 1,5 × butikens köpintervall för artikeln sedan listningen (utan två ordrar: {DEFAULT_INTERVAL} dagar).",
                      "Köp före listningen visas för sig och räknas inte som första order.",
                      "Ordrar: Fortnox-ordrar som inte är makulerade, och direktorder och kampanjorder sparade i Portalen."]}


def _who(c, u):
    r = c.execute("SELECT COALESCE(NULLIF(display_name,''), username) FROM users WHERE id=?", (u["id"],)).fetchone()
    return r[0] if r else ""


def upsert(c, u, cn, art, status, listed_on=None, note=None, activity_id=None):
    """Skapar eller uppdaterar butikens listning av artikeln. Returnerar id."""
    if status not in STATUS:
        raise srv.ApiError(400, "Okänd status")
    if not c.execute("SELECT 1 FROM fx_customers WHERE customer_number=?", (cn,)).fetchone():
        raise srv.ApiError(400, f"Kunden {cn or '(tom)'} finns inte")
    if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
        raise srv.ApiError(400, f"Artikeln {art or '(tom)'} finns inte i Fortnox-registret")
    lo = None
    if listed_on:
        d = _d(listed_on)
        if not d or d > date.today() + timedelta(days=1):
            raise srv.ApiError(400, "Listningsdatum ska vara ÅÅÅÅ-MM-DD och inte i framtiden")
        lo = d.isoformat()
    import worklist
    who, ts = _who(c, u), srv.now()
    cur = c.execute("SELECT * FROM crm_listing WHERE customer_number=? AND article_number=?", (cn, art)).fetchone()
    if status == "listad" and not lo:
        lo = (cur["listed_on"] if cur and cur["listed_on"] else None) or date.today().isoformat()
    if cur:
        c.execute("UPDATE crm_listing SET status=?, listed_on=?, note=COALESCE(?, note), activity_id=COALESCE(?, activity_id), updated_at=?, updated_by=? WHERE id=?",
                  (status, lo if status == "listad" else cur["listed_on"], note, activity_id, ts, who, cur["id"]))
        lid = cur["id"]
        what = f"{STATUS.get(cur['status'], cur['status'])} → {STATUS[status]}" + (f", listad {lo}" if status == "listad" else "")
    else:
        lid = c.execute("INSERT INTO crm_listing(customer_number, article_number, status, listed_on, note, seller, activity_id, created_at, created_by, updated_at, updated_by) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (cn, art, status, lo if status == "listad" else None, note or "", worklist.my_seller(c, u) or "", activity_id,
                                                          ts, who, ts, who)).lastrowid
        what = f"ny: {STATUS[status]}" + (f", listad {lo}" if status == "listad" else "")
    c.execute("INSERT INTO crm_listing_log(listing_id, at, who, what) VALUES(?,?,?,?)", (lid, ts, who, what))
    return lid


def article_in(c, text):
    """Första artikelnumret i en fritext ("1007 Prinskorv, kampanj v.50") som finns i Fortnox-registret."""
    import re
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", str(text or "")):
        if any(ch.isdigit() for ch in tok) and c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (tok,)).fetchone():
            return tok
    return None


# ------------------------------------------------------------------ webb
def api_list(h, u):
    qd = h.query
    with srv.db_lock:
        out = build(srv.db(), status=qd.get("status") or None, seller=qd.get("saljare") or None, q=qd.get("q") or None, cn=qd.get("kund") or None)
        import worklist
        out["my_seller"] = worklist.my_seller(srv.db(), u)
    h.send_json(out)


def api_add(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        lid = upsert(c, u, str(d.get("customer_number") or "").strip(), str(d.get("article") or "").strip(), str(d.get("status") or "listad"),
                     d.get("listed_on"), srv.txt(d, "note", 300) if "note" in d else None)
        c.commit()
    h.send_json({"ok": True, "id": lid})


def api_update(h, u, lid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM crm_listing WHERE id=?", (int(lid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Listningen finns inte")
        upsert(c, u, r["customer_number"], r["article_number"], str(d.get("status") or r["status"]), d.get("listed_on"),
               srv.txt(d, "note", 300) if "note" in d else None)
        c.commit()
    h.send_json({"ok": True})


def api_log(h, u, lid):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM crm_listing_log WHERE listing_id=? ORDER BY id DESC", (int(lid),))]})


ROUTES = [("GET", r"/api/listningar", api_list, PERMS),
          ("POST", r"/api/listningar", api_add, ("calls", "calls_admin", "sale", "manage_users")),
          ("PUT", r"/api/listningar/(\d+)", api_update, ("calls", "calls_admin", "sale", "manage_users")),
          ("GET", r"/api/listningar/(\d+)/logg", api_log, PERMS)]
