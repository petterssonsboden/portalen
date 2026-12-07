"""Kampanjuppföljning – vad kampanjerna i B2B-portalen faktiskt säljer.

Så fungerar kampanjerna (Mattias 2026-12-07): säljledaren lägger upp en kampanj per vecka och prislista (ICA, Coop …) i portalen.
En kampanjorder blir en vanlig order i Fortnox med nedräknat pris och orderraden KORDER som egen märkning – en order per leveransdag.
Lägger kunden ordern själv står B2B som Vår referens, lägger en säljare den står säljarens referens.

Därför räknas här: kampanjorder = order (ej makulerad) som har raden KORDER.
Kampanjvecka: Fortnox leveransdag är dagen ordern lämnar fabriken. En kampanj går att beställa från fredagen före, eftersom det som
går ut fredag levereras till butik på måndagen. Avgång fredag–söndag räknas därför till NÄSTA veckas kampanj, måndag–torsdag till veckans.
Belopp är alltid exkl. moms och utan emballage/frakt (signage.doc_values). Kedja = kundens prislista i Fortnox.
Allt räknas i Python ur lokal data. Inga AI-anrop, inga skrivningar, inget anrop till Fortnox.
"""
from collections import defaultdict
from datetime import date, timedelta

srv = None
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
BACK = 8      # kampanjveckor bakåt som visas och som jämförelsen bygger på
AHEAD = 4     # kommande kampanjveckor (ordrar läggs i förväg)


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def camp_week(d):
    """Måndagen i den kampanjvecka en avgångsdag hör till (fre–sön → nästa vecka)."""
    mon = d - timedelta(days=d.weekday())
    return mon + timedelta(days=7) if d.weekday() >= 4 else mon


def _d(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def build(c, today=None, week=None):
    import crm
    import kpi
    import signage
    today = today or date.today()
    cur = camp_week(today)
    first, last = cur - timedelta(weeks=BACK * 2), cur + timedelta(weeks=AHEAD)   # dubbla fönstret bakåt: jämförelsen för äldsta visade veckan
    sel = _d(week) if week else None
    sel = (sel - timedelta(days=sel.weekday())) if sel else cur
    try:
        import insikter
        marks = list(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        marks = []
    out = {"today": today.isoformat(), "current": cur.isoformat(), "selected": sel.isoformat(), "weeks": [], "has_mark": bool(marks),
           "notes": ["Kampanjorder = order med raden KORDER (portalens egen märkning). Makulerade ordrar räknas inte.",
                     "Kampanjvecka: avgång från fabriken måndag–torsdag hör till veckans kampanj, fredag–söndag till nästa veckas (levereras till butik på måndagen).",
                     "Belopp är exkl. moms och utan emballage och frakt. Kedja = kundens prislista i Fortnox.",
                     "Brukar köpa = kunder som haft minst två kampanjordrar de åtta kampanjveckorna före den valda men ingen den valda veckan.",
                     "Jämförelsen per artikel är snittet per kampanjvecka de åtta veckorna före, bara kampanjordrar."]}
    if not marks:
        return out
    q = ",".join("?" * len(marks))
    lo = (first - timedelta(days=3)).isoformat()
    orders = {}
    for r in c.execute(f"SELECT o.doc, o.customer_number cn, o.customer_name name, o.delivery_date dd, TRIM(COALESCE(o.our_ref,'')) ref FROM fx_orders o "
                       f"WHERE o.cancelled=0 AND o.delivery_date>=? AND o.doc IN (SELECT doc FROM fx_order_rows WHERE article_number IN ({q}))", (lo, *marks)):
        d = _d(r["dd"])
        if not d:
            continue
        w = camp_week(d)
        if first <= w <= last:
            orders[r["doc"]] = {"doc": r["doc"], "cn": r["cn"], "name": r["name"], "week": w, "ref": r["ref"]}
    docs = list(orders)
    vals = signage.doc_values(c, docs)
    wts = kpi._weights(c)
    try:
        import insikter
        exc = insikter.excluder()
    except Exception:
        exc = lambda a: False
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    try:
        plist = {r[0]: (r[1] or "").strip() for r in c.execute("SELECT customer_number, price_list FROM fx_customers")}
    except Exception:
        plist = {}
    rmap, sysr = crm.ref_map(c), crm.system_refs()
    rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
    money = "COALESCE(NULLIF(total,0), COALESCE(NULLIF(delivered,0), ordered, 0) * COALESCE(price,0), 0)" if {"price", "total", "delivered"} <= rcols else "0"
    qty = "COALESCE(NULLIF(delivered,0), ordered, 0)" if "delivered" in rcols else "COALESCE(ordered,0)"
    kg = defaultdict(float)
    arts = defaultdict(lambda: defaultdict(lambda: {"qty": 0.0, "kg": 0.0, "value": 0.0, "unit": ""}))   # vecka -> artikel
    for k in range(0, len(docs), 500):
        part = docs[k:k + 500]
        for r in c.execute(f"SELECT doc, article_number a, unit u, {qty} q, {money} v FROM fx_order_rows WHERE doc IN ({','.join('?' * len(part))}) AND article_number<>''", part):
            a = r["a"]
            if a in marks or exc(a) or not r["q"] or r["q"] <= 0:
                continue
            w = wts.get(a)
            if w:
                kg[r["doc"]] += r["q"] * w
            x = arts[orders[r["doc"]]["week"]][a]
            x["qty"] += r["q"]; x["kg"] += r["q"] * w if w else 0; x["value"] += r["v"] or 0; x["unit"] = x["unit"] or (r["u"] or "")

    def placer(ref):
        if not ref:
            return "(ingen referens)", "okänd"
        if crm._norm(ref) == crm._norm("B2B"):
            return "Kunden själv (B2B)", "kund"
        return rmap.get(crm._norm(ref), ref), ("övrig" if crm.is_system_ref(ref, sysr) else "säljare")

    per_week = defaultdict(list)
    for o in orders.values():
        o["value"], o["kg"] = vals.get(o["doc"], 0.0), kg.get(o["doc"], 0.0)
        o["list"] = plist.get(o["cn"]) or "(ingen prislista)"
        o["by"], o["by_kind"] = placer(o["ref"])
        per_week[o["week"]].append(o)

    def summ(os_):
        return {"orders": len(os_), "customers": len({o["cn"] for o in os_}), "value": round(sum(o["value"] for o in os_)), "kg": round(sum(o["kg"] for o in os_))}

    def split(os_, key):
        g = defaultdict(list)
        for o in os_:
            g[o[key]].append(o)
        return sorted(({"name": k, **summ(v)} for k, v in g.items()), key=lambda x: -x["value"])

    w = cur - timedelta(weeks=BACK)
    while w <= last:
        os_ = per_week.get(w, [])
        if os_ or w <= cur:
            self_n = sum(1 for o in os_ if o["by_kind"] == "kund")
            out["weeks"].append({"week": w.isoformat(), "nr": w.isocalendar()[1], "to": (w + timedelta(days=4)).isoformat(), "future": w > cur, **summ(os_),
                                 "by_customer_self": self_n, "by_seller": sum(1 for o in os_ if o["by_kind"] == "säljare")})
        w += timedelta(weeks=1)

    os_ = per_week.get(sel, [])
    prev = [sel - timedelta(weeks=k) for k in range(1, BACK + 1)]
    cust = defaultdict(list)
    for o in os_:
        cust[o["cn"]].append(o)
    customers = sorted(({"customer_number": cn, "name": v[0]["name"], "list": v[0]["list"], **summ(v), "by": sorted({o["by"] for o in v})} for cn, v in cust.items()),
                       key=lambda x: -x["value"])
    hist = defaultdict(list)
    for pw in prev:
        for o in per_week.get(pw, []):
            hist[o["cn"]].append(o)
    missing = sorted(({"customer_number": cn, "name": v[0]["name"], "list": v[0]["list"], "weeks": len({o["week"] for o in v}), "orders": len(v),
                       "avg_value": round(sum(o["value"] for o in v) / len({o["week"] for o in v})), "last": max(o["week"] for o in v).isoformat()}
                      for cn, v in hist.items() if cn not in cust and len(v) >= 2), key=lambda x: -x["avg_value"])
    arows = []
    for a, x in arts.get(sel, {}).items():
        pq = [arts.get(pw, {}).get(a, {}).get("qty", 0.0) for pw in prev]
        avg = sum(pq) / len(pq)
        arows.append({"article": a, "name": names.get(a) or a, "unit": x["unit"], "qty": round(x["qty"], 1), "kg": round(x["kg"], 1), "value": round(x["value"]),
                      "avg_qty": round(avg, 1), "weeks_sold": sum(1 for v in pq if v), "diff_pct": round((x["qty"] / avg - 1) * 100) if avg > 0 else None})
    arows.sort(key=lambda r: -r["value"])
    out["week"] = {"week": sel.isoformat(), "nr": sel.isocalendar()[1], "to": (sel + timedelta(days=4)).isoformat(), **summ(os_),
                   "by_list": split(os_, "list"), "by_placer": split(os_, "by"), "buyers": customers, "missing": missing[:60], "articles": arows[:80]}
    return out


def api(h, u):
    with srv.db_lock:
        out = build(srv.db(), week=h.query.get("vecka"))
    h.send_json(out)


# ====================================================================== kampanjregister (lägga upp kampanjer)
# Mattias 2026-12-07: "Ja jag måste ju kunna skapa dom". Säljledaren lägger upp en kampanj per vecka och prislista:
# artiklar, rabatt i procent, rekommenderat utpris, minsta order och antal i back. Ordinarie pris hämtas alltid från
# prislistan i Fortnox (fx_prices) – det skrivs aldrig in för hand och ändras aldrig härifrån. Kampanjnetto = ordinarie × (1 − rabatt).
# Registret är steg 1. Det skapar inga ordrar och skriver ingenting till Fortnox; beställning och order kommer i senare steg.
ADMIN = ("calls_admin", "mgmt_view", "manage_users")
VAT_FOOD = 12.0   # rek. utpris är butikens pris inkl. moms (livsmedel 12 %) – samma räknesätt som i B2B-portalen
SCHEMA = """
CREATE TABLE IF NOT EXISTS camp (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, price_list TEXT NOT NULL, date_from TEXT NOT NULL, date_to TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'utkast', note TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, updated_at TEXT, updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS camp_rows (
  id INTEGER PRIMARY KEY, camp_id INTEGER NOT NULL REFERENCES camp(id), article_number TEXT NOT NULL,
  discount_pct REAL NOT NULL DEFAULT 0, rec_price REAL, min_order REAL, per_back REAL, message TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 0,
  UNIQUE(camp_id, article_number)
);
"""
STATUS = {"utkast": "Utkast", "publicerad": "Publicerad", "avslutad": "Avslutad"}


def _prices(c, price_list):
    """Ordinarie pris per artikel i prislistan (lägsta från-antal), annars artikelns försäljningspris i Fortnox."""
    out = {}
    try:
        for r in c.execute("SELECT article_number, price FROM fx_prices WHERE price_list=? AND price IS NOT NULL ORDER BY from_qty DESC", (price_list,)):
            out[r[0]] = (r[1], "prislista")
    except Exception:
        pass
    return out


def _camp_dict(c, r, full=False):
    d = {k: r[k] for k in ("id", "name", "price_list", "date_from", "date_to", "status", "note", "updated_at")}
    d["status_sv"] = STATUS.get(r["status"], r["status"])
    d["week"] = (_d(r["date_from"]) or date.today()).isocalendar()[1]
    rows = c.execute("SELECT * FROM camp_rows WHERE camp_id=? ORDER BY sort, id", (r["id"],)).fetchall()
    d["rows_n"] = len(rows)
    if full:
        pr = _prices(c, r["price_list"])
        arts = {a[0]: a for a in c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles")}
        d["rows"] = []
        for x in rows:
            a = arts.get(x["article_number"])
            price, src = pr.get(x["article_number"], (a["sales_price"] if a and a["sales_price"] else None, "artikelpris" if a and a["sales_price"] else None))
            net = round(price * (1 - (x["discount_pct"] or 0) / 100), 2) if price is not None else None
            ex = (x["rec_price"] / (1 + VAT_FOOD / 100)) if x["rec_price"] else None
            d["rows"].append({"article": x["article_number"], "name": a["description"] if a else "(artikeln finns inte i Fortnox)", "unit": a["unit"] if a else "",
                              "active": bool(a and a["active"]), "price": price, "price_source": src, "discount_pct": x["discount_pct"], "net": net,
                              "rec_price": x["rec_price"], "margin_pct": round((ex - net) / ex * 100, 2) if ex and net is not None else None,
                              "min_order": x["min_order"], "per_back": x["per_back"], "message": x["message"]})
    return d


def camp_list(h, u):
    with srv.db_lock:
        c = srv.db()
        rows = c.execute("SELECT * FROM camp ORDER BY date_from DESC, price_list, id DESC").fetchall()
        try:
            lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_prices WHERE price_list<>''")} |
                           {r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_customers WHERE price_list<>''")})
        except Exception:
            lists = []
        h.send_json({"campaigns": [_camp_dict(c, r) for r in rows], "price_lists": lists, "can_edit": any(srv.can(u, p) for p in ADMIN), "status": STATUS})


def camp_get(h, u, cid):
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM camp WHERE id=?", (int(cid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Kampanjen finns inte")
        h.send_json(_camp_dict(c, r, True))


def _head(d, cur=None):
    name = srv.txt(d, "name", 120) if "name" in d else (cur["name"] if cur else "")
    pl = (str(d.get("price_list")).strip() if "price_list" in d else (cur["price_list"] if cur else ""))[:40]
    f, t = _d(str(d.get("date_from") or (cur["date_from"] if cur else ""))), _d(str(d.get("date_to") or (cur["date_to"] if cur else "")))
    if not name:
        raise srv.ApiError(400, "Kampanjen behöver ett namn, t.ex. Vecka 3")
    if not pl:
        raise srv.ApiError(400, "Välj prislista")
    if not f or not t or t < f:
        raise srv.ApiError(400, "Ange giltighetstid: från och med, till och med (ÅÅÅÅ-MM-DD)")
    st = d.get("status", cur["status"] if cur else "utkast")
    if st not in STATUS:
        raise srv.ApiError(400, "Okänd status")
    return name, pl, f.isoformat(), t.isoformat(), st, (srv.txt(d, "note", 500) if "note" in d else (cur["note"] if cur else ""))


def _num(v, field, lo=None, hi=None):
    if v in (None, ""):
        return None
    try:
        x = float(str(v).replace(",", ".").replace(" ", ""))
    except ValueError:
        raise srv.ApiError(400, f"{field}: skriv ett tal")
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        raise srv.ApiError(400, f"{field}: måste ligga mellan {lo:g} och {hi:g}")
    return x


def _check_rows(c, rows):
    """Kontrollerar alla rader INNAN något skrivs – ett stoppat sparande får aldrig lämna kampanjen halvsparad."""
    seen, out = set(), []
    for i, x in enumerate(rows or []):
        art = str(x.get("article") or "").strip()
        if not art:
            continue
        if art in seen:
            raise srv.ApiError(400, f"Artikel {art} står två gånger i kampanjen")
        seen.add(art)
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
            raise srv.ApiError(400, f"Artikel {art} finns inte bland Fortnox-artiklarna")
        out.append((art, _num(x.get("discount_pct"), f"Rabatt på {art}", 0, 100) or 0, _num(x.get("rec_price"), f"Rek. utpris på {art}", 0, 100000),
                    _num(x.get("min_order"), f"Min order på {art}", 0, 100000), _num(x.get("per_back"), f"Antal i back på {art}", 0, 100000),
                    str(x.get("message") or "").strip()[:200], i))
    return out


def _save_rows(c, cid, checked):
    c.execute("DELETE FROM camp_rows WHERE camp_id=?", (cid,))
    c.executemany("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, per_back, message, sort) VALUES(?,?,?,?,?,?,?,?)",
                  [(cid, *r) for r in checked])


def camp_create(h, u):
    """Ny kampanj. Body: {name, price_list, date_from, date_to, copy_from?} – copy_from tar raderna från en befintlig kampanj."""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        name, pl, f, t, st, note = _head(d)
        checked = _check_rows(c, d["rows"]) if "rows" in d and not d.get("copy_from") else None
        cid = c.execute("INSERT INTO camp(name, price_list, date_from, date_to, status, note, created_at, created_by, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (name, pl, f, t, "utkast", note, srv.now(), u["id"], srv.now(), u["id"])).lastrowid
        if d.get("copy_from"):
            c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, per_back, message, sort) "
                      "SELECT ?, article_number, discount_pct, rec_price, min_order, per_back, message, sort FROM camp_rows WHERE camp_id=?", (cid, int(d["copy_from"])))
        elif checked is not None:
            _save_rows(c, cid, checked)
        c.commit()
        h.send_json(_camp_dict(c, c.execute("SELECT * FROM camp WHERE id=?", (cid,)).fetchone(), True), 201)


def camp_update(h, u, cid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM camp WHERE id=?", (int(cid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Kampanjen finns inte")
        name, pl, f, t, st, note = _head(d, cur)
        checked = _check_rows(c, d["rows"]) if "rows" in d else None
        c.execute("UPDATE camp SET name=?, price_list=?, date_from=?, date_to=?, status=?, note=?, updated_at=?, updated_by=? WHERE id=?",
                  (name, pl, f, t, st, note, srv.now(), u["id"], cur["id"]))
        if checked is not None:
            _save_rows(c, cur["id"], checked)
        c.commit()
        h.send_json(_camp_dict(c, c.execute("SELECT * FROM camp WHERE id=?", (cur["id"],)).fetchone(), True))


def camp_delete(h, u, cid):
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM camp WHERE id=?", (int(cid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Kampanjen finns inte")
        if cur["status"] != "utkast":
            raise srv.ApiError(400, "Bara utkast går att ta bort. Sätt kampanjen som Avslutad i stället.")
        c.execute("DELETE FROM camp_rows WHERE camp_id=?", (cur["id"],))
        c.execute("DELETE FROM camp WHERE id=?", (cur["id"],))
        c.commit()
    h.send_json({"ok": True})


def camp_articles(h, u):
    """Artiklar att välja bland, med ordinarie pris i vald prislista."""
    pl = str(h.query.get("lista") or "")
    with srv.db_lock:
        c = srv.db()
        pr = _prices(c, pl)
        h.send_json([{"article": r[0], "name": r[1], "unit": r[2], "price": pr.get(r[0], (r[3], None))[0], "in_list": r[0] in pr}
                     for r in c.execute("SELECT article_number, description, unit, sales_price FROM fx_articles WHERE active=1 ORDER BY description")])


ROUTES = [("GET", r"/api/kampanj", api, PERMS),
          ("GET", r"/api/kampanjer", camp_list, PERMS),
          ("GET", r"/api/kampanjer/artiklar", camp_articles, PERMS),
          ("GET", r"/api/kampanjer/(\d+)", camp_get, PERMS),
          ("POST", r"/api/kampanjer", camp_create, ADMIN),
          ("PUT", r"/api/kampanjer/(\d+)", camp_update, ADMIN),
          ("DELETE", r"/api/kampanjer/(\d+)", camp_delete, ADMIN)]
