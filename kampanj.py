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


def for_forecast(c, monday, today=None):
    """Underlag till produktionsprognosen (Mattias 2026-12-07: "kampanjerna borde synas i prognosen").
    Returnerar {artikel: {"lists": [{"list", "discount_pct"}], "avg_qty": snitt per kampanjvecka, "weeks": antal veckor}}:
      lists   – kedjor (prislistor) där artikeln ligger på en AKTIV kampanj i Lagersaldo den veckan
      avg_qty – vad som brukar säljas på kampanjorder (raden KORDER) per kampanjvecka, de veckor artikeln haft kampanjorder
                bland de åtta senaste kampanjveckorna. Fakta ur ordrarna – läggs aldrig på behovet automatiskt.
    Tom dict om kampanjregistret saknas."""
    out = {}
    try:
        for r in c.execute("SELECT r.article_number a, k.price_list pl, r.discount_pct d FROM camp_rows r JOIN camp k ON k.id=r.camp_id "
                           "WHERE k.status='publicerad' AND k.date_from=? ORDER BY k.price_list", (monday.isoformat(),)):
            out.setdefault(r["a"], {"lists": [], "avg_qty": None, "weeks": 0})["lists"].append({"list": r["pl"], "discount_pct": r["d"]})
    except Exception:
        return {}
    if not out:
        return out
    try:
        import insikter
        marks = list(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        marks = []
    if not marks:
        return out
    cur = camp_week(today or date.today())
    lo = cur - timedelta(weeks=BACK)
    q, arts = ",".join("?" * len(marks)), list(out)
    per = defaultdict(lambda: defaultdict(float))
    try:
        for r in c.execute(f"SELECT o.delivery_date dd, r.article_number a, SUM(COALESCE(r.ordered,0)) q FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc "
                           f"WHERE o.cancelled=0 AND o.delivery_date>=? AND r.article_number IN ({','.join('?' * len(arts))}) "
                           f"AND o.doc IN (SELECT doc FROM fx_order_rows WHERE article_number IN ({q})) GROUP BY 1, 2", ((lo - timedelta(days=3)).isoformat(), *arts, *marks)):
            d = _d(r["dd"])
            if d and lo <= camp_week(d) < cur and r["q"]:
                per[r["a"]][camp_week(d)] += r["q"]
    except Exception:
        return out
    for a, wk in per.items():
        out[a]["weeks"] = len(wk)
        out[a]["avg_qty"] = round(sum(wk.values()) / len(wk), 1)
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
                              "min_order": x["min_order"], "per_back": x["per_back"], "message": x["message"],
                              "deli": bool(a) and _kind(c, x["article_number"], a["description"], a["unit"])})   # DELI = lösvikt (Mattias 2026-12-09)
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


# ---------------------------------------------------------------------- veckovy (enkel administration)
# Mattias 2026-12-07: det första gränssnittet (välj kampanj, öppna, spara) var för svårt. Så här vill han ha det, som i B2B-portalen:
# välj prislista och veckor, alla veckor ligger under varandra som ett kalkylblad, man skriver direkt i de gula rutorna och
# det sparas på en gång. En artikel läggs till genom att skriva artikelnumret på sista raden. Veckan finns utan att man "skapar" den.
def _yw(s, default):
    """'2026-50' -> måndagen i den veckan."""
    try:
        y, w = str(s).replace("V", "").replace("v", "").split("-")
        return date.fromisocalendar(int(y), int(w), 1)
    except Exception:
        return default


def _week_camp(c, pl, mon, create_by=None):
    r = c.execute("SELECT * FROM camp WHERE price_list=? AND date_from=? ORDER BY id LIMIT 1", (pl, mon.isoformat())).fetchone()
    if not r and create_by is not None:
        cid = c.execute("INSERT INTO camp(name, price_list, date_from, date_to, status, note, created_at, created_by, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (f"Vecka {mon.isocalendar()[1]}", pl, mon.isoformat(), (mon + timedelta(days=4)).isoformat(), "publicerad", "", srv.now(), create_by, srv.now(), create_by)).lastrowid
        r = c.execute("SELECT * FROM camp WHERE id=?", (cid,)).fetchone()
    return r


def _pack_sizes(c):
    """Antal i back per artikel ur artikelkortet i Fortnox (PACK_SIZE=18 i anteckningen, Mattias 2026-12-07)."""
    try:
        import signage
        return {a: f["pack"] for a, f in signage.article_flags(c).items() if f.get("pack")}
    except Exception:
        return {}


def _art_info(c):
    """Vikt (gram) ur artikelkortet och senast använda 'antal i back' per artikel – fylls i automatiskt på nya rader."""
    import json
    w = {}
    try:
        has = "detail" in {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
        for nr, raw, det in c.execute("SELECT article_number, raw, %s FROM fx_articles" % ("detail" if has else "NULL")):
            for src in (det, raw):
                try:
                    v = (json.loads(src or "{}") or {}).get("Weight")
                    if v not in (None, "") and float(v) > 0:
                        w[nr] = float(v)
                        break
                except (ValueError, TypeError):
                    pass
    except Exception:
        pass
    back = {r[0]: (r[1], r[2]) for r in c.execute("SELECT article_number, per_back, min_order FROM camp_rows WHERE per_back IS NOT NULL OR min_order IS NOT NULL ORDER BY id")}
    return w, back


def weeks_get(h, u):
    """GET /api/kampanjer/veckor?lista=ICA&fran=2026-50&till=2027-03 – alla veckor i intervallet, med eller utan kampanj."""
    q = h.query
    today = date.today()
    mon0 = today - timedelta(days=today.weekday())
    with srv.db_lock:
        c = srv.db()
        try:
            lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_prices WHERE price_list<>''")} |
                           {r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_customers WHERE price_list<>''")} |
                           {r[0] for r in c.execute("SELECT DISTINCT price_list FROM camp")})
        except Exception:
            lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM camp")})
        pl = str(q.get("lista") or "").strip() or (lists[0] if lists else "")
        f, t = _yw(q.get("fran"), mon0), _yw(q.get("till"), mon0 + timedelta(weeks=7))
        if t < f:
            f, t = t, f
        t = min(t, f + timedelta(weeks=26))
        weights, back = _art_info(c)
        packs = _pack_sizes(c)
        rl = row_lists(c, pl)
        out, w = [], f
        while w <= t:
            r = _week_camp(c, pl, w)
            d = _camp_dict(c, r, True) if r else {"id": None, "rows": [], "status": "publicerad"}
            on = defaultdict(list)   # artikel -> prislistor där den ligger samma vecka (bockarna på raden)
            for a_, pl_ in c.execute("SELECT r.article_number, k.price_list FROM camp_rows r JOIN camp k ON k.id=r.camp_id WHERE k.date_from=?", (w.isoformat(),)):
                on[a_].append(pl_)
            for x in d["rows"]:
                x["lists"] = sorted(set(on.get(x["article"], [])))
                x["weight"] = weights.get(x["article"])
                x["pack_size"] = packs.get(x["article"])
                if packs.get(x["article"]):   # artikelkortets PACK_SIZE visas alltid – det är den som gäller vid beställning
                    x["per_back"] = packs[x["article"]]
            y, wn, _ = w.isocalendar()
            out.append({"monday": w.isoformat(), "to": (w + timedelta(days=4)).isoformat(), "year": y, "week": wn, "id": d["id"], "active": d["status"] == "publicerad",
                        "ended": d["status"] == "avslutad", "rows": d["rows"]})
            w += timedelta(weeks=1)
        yw = lambda d_: "%d-%02d" % d_.isocalendar()[:2]
        h.send_json({"price_list": pl, "price_lists": lists, "from": yw(f), "to": yw(t), "weeks": out, "can_edit": any(srv.can(u, p) for p in ADMIN), "can_clear": srv.can(u, "manage_users"), "row_lists": rl,
                     "defaults": {**{a: {"per_back": v[0], "min_order": v[1]} for a, v in back.items()},
                                  **{a: {"per_back": pk, "min_order": (back.get(a) or (None, None))[1]} for a, pk in packs.items()}}})


SUGGEST_MAX_DISCOUNT = 11.0   # rabatt föreslås bara om den var LÄGRE än så här många procent (inställningen camp_suggest_max_discount)


def suggest(c, art, pl):
    """Förslag när en artikel läggs på en kampanjvecka igen (Mattias 2026-12-08), så att man slipper skriva om det:
    minsta beställning, förslag till utpris, meddelande och antal i back = det artikeln hade senast (samma prislista i första hand,
    senaste ifyllda värdet per fält). Rabatten föreslås bara om den var lägre än 11 %: var den senaste högre används den senaste
    tidigare rabatten som var under 11 %. Rabatten hämtas bara från samma prislista (kedja). Finns ingen sådan föreslås ingen rabatt. Förslagen går att ändra som vanligt."""
    try:
        mx = float(str(srv.get_setting("camp_suggest_max_discount", SUGGEST_MAX_DISCOUNT)).replace(",", "."))
    except (ValueError, TypeError):
        mx = SUGGEST_MAX_DISCOUNT
    rows = c.execute("SELECT r.discount_pct, r.rec_price, r.min_order, r.per_back, r.message, k.price_list pl FROM camp_rows r JOIN camp k ON k.id=r.camp_id WHERE r.article_number=? "
                     "ORDER BY (k.price_list=?) DESC, k.date_from DESC, r.id DESC", (art, pl)).fetchall()
    out = {"discount_pct": None, "rec_price": None, "min_order": None, "per_back": None, "message": None}
    for r in rows:
        for k in ("rec_price", "min_order", "per_back"):
            if out[k] is None and r[k] is not None:
                out[k] = r[k]
        if out["message"] is None and (r["message"] or "").strip():
            out["message"] = r["message"]
        if out["discount_pct"] is None and r["pl"] == pl and r["discount_pct"] and 0 < r["discount_pct"] < mx:   # rabatten skiljer sig mellan kedjor: bara samma prislista
            out["discount_pct"] = r["discount_pct"]
    return out


DEFAULT_DISCOUNT = 3.0       # rabatt när artikeln aldrig haft någon tidigare (inställningen camp_default_discount, Mattias 2026-12-09)
DEFAULT_STORE_MARGIN = 22.0  # butikens marginal i förslag brutto när inget tidigare finns (inställningen camp_default_store_margin)


def defaults(v, ordp, pack=None):
    """Standardvärden för en ny kampanjrad där tidigare villkor saknas (Mattias 2026-12-09):
    rabatt 3 %, min order = antal i back, förslag brutto = utpris inkl. moms som ger butiken ca 22 % marginal, avrundat till hel krona.
    v ändras på plats; returnerar de fält som fick standardvärde."""
    used = []
    if not v.get("discount_pct"):
        v["discount_pct"] = _setnum("camp_default_discount", DEFAULT_DISCOUNT)
        used.append("discount_pct")
    if v.get("per_back") in (None, "") and pack:
        v["per_back"] = pack
    if v.get("min_order") in (None, "") and v.get("per_back"):
        v["min_order"] = v["per_back"]
        used.append("min_order")
    if v.get("rec_price") in (None, "") and ordp:
        m = _setnum("camp_default_store_margin", DEFAULT_STORE_MARGIN)
        net = ordp * (1 - (v["discount_pct"] or 0) / 100)
        if 0 <= m < 100 and net > 0:
            v["rec_price"] = float(round(net / (1 - m / 100) * (1 + VAT_FOOD / 100)))
            used.append("rec_price")
    return used


def rule_bulk(desc, unit):
    """Lösvikt eller konsumentpackat (Mattias 2026-12-09). Benämningen går före enheten, eftersom många konsumentpackade varor säljs per kg:
    1. LÖSVIKT / LV → lösvikt.
    2. KP / K.P / PLB / "x 8 ST" / "4P" / PACK / BITPACK / FÖRP → konsumentpackat.
    3. Vikt i benämningen (t.ex. CA 400 GR, 2500G, ca 4kg): under 1,5 kg → konsumentpackat, 1,5 kg och mer → lösvikt (hela bitar till disken).
    4. Annars enheten: kg → lösvikt, annat → konsumentpackat."""
    import re as _re
    d = f" {(desc or '').upper()} "
    if _re.search(r"LÖSVIKT|LOSVIKT|\bLV\b", d):
        return True
    if _re.search(r"\bK\.?P\b|\bPLB\b|\bX\s*\d+\s*ST\b|\d+\s*P\b|PACK\b|\bFÖRP", d):
        return False
    w = [float(n.replace(",", ".")) * (1 if u.startswith("K") else 0.001)
         for n, u in _re.findall(r"(\d+(?:[.,]\d+)?)\s*(KG|KILO|GR|GRAM|G)\b", d)]
    if w:
        return max(w) >= 1.5
    return (unit or "").strip().lower() in ("kg", "kilo")


def is_bulk(desc, unit):
    """Bara regeln (benämning/enhet). Valet i listan Lösvikt/paketerat och TYP= i Fortnox går före – se artkind.is_bulk."""
    return rule_bulk(desc, unit)


def _kind(c, art, desc, unit, km=None):
    try:
        import artkind
        return artkind.is_bulk(c, art, desc, unit, km)
    except Exception:
        return rule_bulk(desc, unit)


def _setnum(key, default):
    try:
        return float(str(srv.get_setting(key, default)).replace(",", "."))
    except (ValueError, TypeError):
        return float(default)


def week_suggestions(c, pl, mon, today=None, busy=None):
    """Förslag på artiklar till en kampanjvecka (Mattias 2026-12-08). Räknas ur kampanjordrarna (order med raden KORDER) hos kedjans
    kunder – ingenting skickas till någon AI-tjänst och ingenting sparas förrän användaren lägger till förslaget.
    - Rangordning: det som sålt mest på kampanjorder de senaste 26 veckorna (exkl. moms, utan emballage).
    - Mellanrum: samma artikel föreslås inte om den legat (eller ligger) på kampanj i prislistan inom camp_ai_min_gap veckor (4).
    - Högtid: sålde artikeln minst camp_ai_season_factor (1,5) gånger sitt veckosnitt samma vecka förra året (±1 vecka) får den
      komma oftare och går före övriga.
    - Antal: camp_ai_kp (7) konsumentpackade och camp_ai_bulk (2) lösvikt (enhet kg).
    Villkoren (rabatt under 11 %, utpris, min order, meddelande) är de från förra gången artikeln låg på kampanj. Saknas de gäller
    standardvärdena (defaults): rabatt 3 %, min order = antal i back, förslag brutto för ca 22 % butiksmarginal."""
    today = today or date.today()
    gap, factor = int(_setnum("camp_ai_min_gap", 4)), _setnum("camp_ai_season_factor", 1.5)
    n_kp, n_bulk = int(_setnum("camp_ai_kp", 7)), int(_setnum("camp_ai_bulk", 2))
    try:
        import insikter
        marks, exc = list(insikter._mark_articles(c, "korder", "korder")), insikter.excluder()
    except Exception:
        marks, exc = [], (lambda a_: False)
    out = {"monday": mon.isoformat(), "price_list": pl, "has_mark": bool(marks), "rows": [], "min_gap": gap, "season_factor": factor, "kp": n_kp, "bulk": n_bulk, "basis": "kedjan"}
    if not marks:
        return out
    cur = camp_week(today)
    lo = mon - timedelta(weeks=60)
    try:
        chain = {r[0] for r in c.execute("SELECT customer_number FROM fx_customers WHERE TRIM(COALESCE(price_list,''))=?", (pl,))}
    except Exception:
        chain = set()
    q = ",".join("?" * len(marks))
    docs, alld = {}, {}
    for r in c.execute(f"SELECT o.doc, o.customer_number cn, o.delivery_date dd FROM fx_orders o WHERE o.cancelled=0 AND o.delivery_date>=? "
                       f"AND o.doc IN (SELECT doc FROM fx_order_rows WHERE article_number IN ({q}))", (lo.isoformat(), *marks)):
        d = _d(r["dd"])
        if d and camp_week(d) <= cur:
            alld[r["doc"]] = camp_week(d)
            if r["cn"] in chain:
                docs[r["doc"]] = camp_week(d)
    if not docs:   # kedjan har inga kampanjordrar ännu: då används alla kedjors kampanjordrar, och det sägs
        docs, out["basis"] = alld, "alla kedjor"
    rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
    money = "COALESCE(NULLIF(total,0), COALESCE(NULLIF(delivered,0), ordered, 0) * COALESCE(price,0), 0)" if {"price", "total", "delivered"} <= rcols else "0"
    val = defaultdict(lambda: defaultdict(float))   # artikel -> kampanjvecka -> kr
    dl = list(docs)
    for k in range(0, len(dl), 500):
        part = dl[k:k + 500]
        for r in c.execute(f"SELECT doc, article_number a, {money} v FROM fx_order_rows WHERE doc IN ({','.join('?' * len(part))}) AND article_number<>''", part):
            if r["a"] in marks or exc(r["a"]) or not r["v"] or r["v"] <= 0:
                continue
            val[r["a"]][docs[r["doc"]]] += r["v"]
    arts = {r["article_number"]: r for r in c.execute("SELECT article_number, description, unit, sales_price FROM fx_articles WHERE active=1")}
    prices = _prices(c, pl)
    packs = _pack_sizes(c)
    camps = defaultdict(list)   # artikel -> måndagar den ligger på kampanj i prislistan
    for r in c.execute("SELECT r.article_number a, k.date_from f FROM camp_rows r JOIN camp k ON k.id=r.camp_id WHERE k.price_list=?", (pl,)):
        d = _d(r["f"])
        if d:
            camps[r["a"]].append(d - timedelta(days=d.weekday()))
    for m, arts_b in (busy or {}).items():
        if m != mon:
            for a in arts_b:
                camps[a].append(m)
    recent_lo, ly = cur - timedelta(weeks=26), mon - timedelta(weeks=52)
    cand = []
    for a, weeks in val.items():
        art = arts.get(a)
        if not art or mon in camps.get(a, ()):
            continue
        recent = sum(v for w, v in weeks.items() if w > recent_lo)
        if recent <= 0:
            continue
        yr = [v for w, v in weeks.items() if w > cur - timedelta(weeks=52)]
        avg = sum(yr) / 52.0
        season_v = max((weeks.get(ly + timedelta(weeks=k), 0.0) for k in (-1, 0, 1)), default=0.0)
        season = bool(avg > 0 and season_v >= factor * avg and season_v > 0)
        near = [m for m in camps.get(a, ()) if abs((m - mon).days) < gap * 7]
        if near and not season:
            continue
        if any(abs((m - mon).days) < max(1, gap - 1) * 7 for m in near):   # även vid högtid minst 3 veckor emellan (Mattias 2026-12-09: "3–4 veckor")
            continue
        last = max((m for m in camps.get(a, ()) if m < mon), default=None)
        bulk = _kind(c, a, art["description"], art["unit"])
        why = [f"sålt för {round(recent):,} kr på kampanjorder senaste 26 veckorna".replace(",", " ")]
        if season:
            why.append(f"högtid: sålde {season_v / avg:.1f} gånger sitt veckosnitt samma vecka förra året".replace(".", ","))
        why.append(f"senast på kampanj v{last.isocalendar()[1]} ({(mon - last).days // 7} veckor före)" if last else "har inte legat på kampanj i prislistan")
        if near and season:
            why.append(f"tätare än {gap} veckor – tillåtet vid högtid")
        sg = suggest(c, a, pl)
        pk = packs.get(a)
        if pk:
            sg["per_back"] = pk
        price0 = prices.get(a, (art["sales_price"] or None, None))[0]
        std = defaults(sg, price0)
        cand.append({"standard": std, "per_back": sg["per_back"], "article": a, "name": art["description"] or "", "unit": art["unit"] or "", "bulk": bulk, "season": season, "recent": round(recent, 2),
                     "score": max(recent, season_v) if season else recent, "why": why, "price": prices.get(a, (art["sales_price"] or None, None))[0],
                     "discount_pct": sg["discount_pct"], "rec_price": sg["rec_price"], "min_order": sg["min_order"], "message": sg["message"] or ""})
    cand.sort(key=lambda x: (not x["season"], -x["score"], x["article"]))   # högtidsvaror först, sedan det som sålt mest
    kp, bl = [x for x in cand if not x["bulk"]][:n_kp], [x for x in cand if x["bulk"]][:n_bulk]
    out["rows"] = kp + bl
    return out


def _busy(v):
    """'2026-12-14:1091,1094;2026-12-21:1007' → {måndag: {artiklar}} (förslag som visas för andra veckor på sidan)."""
    out = {}
    for part in str(v or "").split(";")[:20]:
        if ":" not in part:
            continue
        m, arts = part.split(":", 1)
        d = _d(m)
        if d:
            out.setdefault(d - timedelta(days=d.weekday()), set()).update(a.strip() for a in arts.split(",")[:50] if a.strip())
    return out


def suggestions_get(h, u):
    """GET /api/kampanjer/forslag?lista=ICA&monday=2026-12-28"""
    pl, mon = str(h.query.get("lista") or "").strip(), _d(str(h.query.get("monday") or ""))
    if not pl or not mon:
        raise srv.ApiError(400, "Prislista och vecka behövs")
    with srv.db_lock:
        h.send_json(week_suggestions(srv.db(), pl, mon - timedelta(days=mon.weekday()), busy=_busy(h.query.get("upptagna"))))


def row_put(h, u):
    """Sparar EN rad direkt (en ruta ändrad). Body: {lista, monday, article, discount_pct|price, rec_price, min_order, per_back, message}.
    Veckans kampanj skapas om den inte finns. Anges price räknas rabatten ut mot ordinarie pris i prislistan – priset i Fortnox ändras aldrig."""
    d = h.body()
    pl, mon, art = str(d.get("lista") or "").strip(), _d(str(d.get("monday") or "")), str(d.get("article") or "").strip()
    if not pl or not mon or not art:
        raise srv.ApiError(400, "Prislista, vecka och artikel behövs")
    mon = mon - timedelta(days=mon.weekday())
    with srv.db_lock:
        c = srv.db()
        a = c.execute("SELECT article_number, sales_price FROM fx_articles WHERE article_number=?", (art,)).fetchone()
        if not a:
            raise srv.ApiError(400, f"Artikel {art} finns inte bland Fortnox-artiklarna")
        ordp = _prices(c, pl).get(art, (a["sales_price"] or None, None))[0]
        cur_camp = _week_camp(c, pl, mon)
        cur = c.execute("SELECT * FROM camp_rows WHERE camp_id=? AND article_number=?", (cur_camp["id"], art)).fetchone() if cur_camp else None
        v = {k: (cur[k] if cur else None) for k in ("discount_pct", "rec_price", "min_order", "per_back", "message")}
        if not cur:   # ny rad: förslag från förra gången artikeln låg på en kampanj (Mattias 2026-12-08)
            v.update(suggest(c, art, pl))
            pk = _pack_sizes(c).get(art)  # PACK_SIZE på artikelkortet i Fortnox går före det som skrevs in senast
            if pk:
                v["per_back"] = pk
        if "price" in d and d["price"] not in (None, ""):
            p = _num(d["price"], "Pris", 0, 1000000)
            if not ordp:
                raise srv.ApiError(400, f"Artikel {art} saknar ordinarie pris i prislistan {pl} – ange rabatten i procent i stället")
            if p > ordp:
                raise srv.ApiError(400, f"Kampanjpriset {p:g} är högre än ordinarie pris {ordp:g}")
            v["discount_pct"] = round((1 - p / ordp) * 100, 4)
        elif "discount_pct" in d:
            v["discount_pct"] = _num(d["discount_pct"], "Rabatt", 0, 100) or 0
        for k, lbl in (("rec_price", "Förslag brutto"), ("min_order", "Min order"), ("per_back", "Antal i back")):
            if k in d:
                v[k] = _num(d[k], lbl, 0, 1000000)
        if "message" in d:
            v["message"] = str(d["message"] or "").strip()[:200]
        if not cur:   # det som saknas från tidigare: standardrabatt, min order = antal i back, förslag brutto för ca 22 % butiksmarginal
            defaults(v, ordp)
        camp = cur_camp or _week_camp(c, pl, mon, create_by=u["id"])
        if cur:
            c.execute("UPDATE camp_rows SET discount_pct=?, rec_price=?, min_order=?, per_back=?, message=? WHERE id=?",
                      (v["discount_pct"] or 0, v["rec_price"], v["min_order"], v["per_back"], v["message"] or "", cur["id"]))
        else:
            n = c.execute("SELECT COALESCE(MAX(sort),-1)+1 FROM camp_rows WHERE camp_id=?", (camp["id"],)).fetchone()[0]
            c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, per_back, message, sort) VALUES(?,?,?,?,?,?,?,?)",
                      (camp["id"], art, v["discount_pct"] or 0, v["rec_price"], v["min_order"], v["per_back"], v["message"] or "", n))
        c.execute("UPDATE camp SET updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], camp["id"]))
        c.commit()
        weights, _ = _art_info(c)
        row = next(x for x in _camp_dict(c, c.execute("SELECT * FROM camp WHERE id=?", (camp["id"],)).fetchone(), True)["rows"] if x["article"] == art)
        row["weight"] = weights.get(art)
        row["lists"] = sorted({r_[0] for r_ in c.execute("SELECT k.price_list FROM camp_rows r JOIN camp k ON k.id=r.camp_id WHERE k.date_from=? AND r.article_number=?", (mon.isoformat(), art))})
        h.send_json({"id": camp["id"], "row": row})


def row_lists(c, pl=None):
    """Prislistor som visas som bockar på varje kampanjrad: de med minst tre aktiva kunder, störst först (och alltid den valda)."""
    out = [r[0] for r in c.execute("SELECT price_list, COUNT(*) n FROM fx_customers WHERE active=1 AND TRIM(COALESCE(price_list,''))<>'' "
                                   "GROUP BY price_list HAVING n>=3 ORDER BY n DESC, price_list")]
    if pl and pl not in out:
        out.insert(0, pl)
    return out


def row_list_toggle(h, u):
    """PUT /api/kampanjer/rad/prislista {lista, monday, article, prislista, on} – lägger samma artikel med samma villkor i en annan
    prislistas kampanj samma vecka (bock på raden), eller tar bort den därifrån. Förslag brutto räknas om mot den prislistans pris."""
    d = h.body() or {}
    src, mon, art, dst = str(d.get("lista") or "").strip(), _d(str(d.get("monday") or "")), str(d.get("article") or "").strip(), str(d.get("prislista") or "").strip()
    if not src or not mon or not art or not dst:
        raise srv.ApiError(400, "Prislista, vecka, artikel och prislista att lägga till behövs")
    if dst == src:
        raise srv.ApiError(400, "Artikeln ligger redan i den här prislistan")
    mon = mon - timedelta(days=mon.weekday())
    with srv.db_lock:
        c = srv.db()
        if dst not in row_lists(c, src) and not c.execute("SELECT 1 FROM fx_prices WHERE price_list=? LIMIT 1", (dst,)).fetchone():
            raise srv.ApiError(400, f"Prislistan {dst} finns inte")
        sc = _week_camp(c, src, mon)
        sr = c.execute("SELECT * FROM camp_rows WHERE camp_id=? AND article_number=?", (sc["id"], art)).fetchone() if sc else None
        dc = _week_camp(c, dst, mon)
        cur = c.execute("SELECT * FROM camp_rows WHERE camp_id=? AND article_number=?", (dc["id"], art)).fetchone() if dc else None
        if not d.get("on"):
            if cur:
                c.execute("DELETE FROM camp_rows WHERE id=?", (cur["id"],))
                c.execute("UPDATE camp SET updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], dc["id"]))
                c.commit()
            return h.send_json({"ok": True, "on": False})
        if not sr:
            raise srv.ApiError(400, "Artikeln finns inte på veckans kampanj")
        if cur:
            return h.send_json({"ok": True, "on": True})
        a = c.execute("SELECT sales_price FROM fx_articles WHERE article_number=?", (art,)).fetchone()
        ordp = _prices(c, dst).get(art, (None, None))[0]
        if not ordp:
            raise srv.ApiError(400, f"Artikel {art} har inget pris i prislistan {dst}")
        v = {"discount_pct": sr["discount_pct"], "rec_price": None, "min_order": sr["min_order"], "per_back": sr["per_back"], "message": sr["message"]}
        defaults(v, ordp)
        dc = dc or _week_camp(c, dst, mon, create_by=u["id"])
        n = c.execute("SELECT COALESCE(MAX(sort),-1)+1 FROM camp_rows WHERE camp_id=?", (dc["id"],)).fetchone()[0]
        c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, per_back, message, sort) VALUES(?,?,?,?,?,?,?,?)",
                  (dc["id"], art, v["discount_pct"] or 0, v["rec_price"], v["min_order"], v["per_back"], v["message"] or "", n))
        c.execute("UPDATE camp SET updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], dc["id"]))
        c.commit()
    h.send_json({"ok": True, "on": True})


def row_delete(h, u):
    """DELETE /api/kampanjer/rad?id=<kampanj>&artikel=<nr>"""
    with srv.db_lock:
        c = srv.db()
        c.execute("DELETE FROM camp_rows WHERE camp_id=? AND article_number=?", (int(h.query.get("id") or 0), str(h.query.get("artikel") or "")))
        c.commit()
    h.send_json({"ok": True})


def week_action(h, u):
    """POST /api/kampanjer/vecka {lista, monday, active?: bool, copy_prev?: true} – aktiv av/på, eller kopiera förra veckans rader hit."""
    d = h.body()
    pl, mon = str(d.get("lista") or "").strip(), _d(str(d.get("monday") or ""))
    if not pl or not mon:
        raise srv.ApiError(400, "Prislista och vecka behövs")
    mon = mon - timedelta(days=mon.weekday())
    with srv.db_lock:
        c = srv.db()
        camp = _week_camp(c, pl, mon, create_by=u["id"])
        if d.get("clear") and not srv.can(u, "manage_users"):
            raise srv.ApiError(403, "Bara administratör kan tömma en kampanjvecka")
        if d.get("clear"):   # töm veckan (Mattias 2026-12-09 "rensa kampanjveckorna så vi kan börja om") – bara om ingen kampanjorder lagts på den
            n_ord = c.execute("SELECT COUNT(*) FROM camp_orders WHERE camp_id=? AND status<>'makulerad'", (camp["id"],)).fetchone()[0]
            if n_ord:
                raise srv.ApiError(400, f"Det finns {n_ord} kampanjorder på veckan – veckan kan inte tömmas. Ta bort artiklar en och en i stället.")
            c.execute("DELETE FROM camp_rows WHERE camp_id=?", (camp["id"],))
        if d.get("copy_prev"):
            prev = _week_camp(c, pl, mon - timedelta(weeks=1))
            if not prev or not c.execute("SELECT 1 FROM camp_rows WHERE camp_id=?", (prev["id"],)).fetchone():
                raise srv.ApiError(400, "Förra veckan har ingen kampanj att kopiera")
            if c.execute("SELECT 1 FROM camp_rows WHERE camp_id=?", (camp["id"],)).fetchone():
                raise srv.ApiError(400, "Veckan har redan artiklar – ta bort dem först om du vill kopiera")
            c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, per_back, message, sort) "
                      "SELECT ?, article_number, discount_pct, rec_price, min_order, per_back, message, sort FROM camp_rows WHERE camp_id=?", (camp["id"], prev["id"]))
        if "active" in d:
            c.execute("UPDATE camp SET status=? WHERE id=?", ("publicerad" if d["active"] else "utkast", camp["id"]))
        c.execute("UPDATE camp SET updated_at=?, updated_by=? WHERE id=?", (srv.now(), u["id"], camp["id"]))
        c.commit()
    h.send_json({"ok": True, "id": camp["id"]})


ROUTES = [("GET", r"/api/kampanj", api, PERMS),
          ("GET", r"/api/kampanjer/veckor", weeks_get, PERMS),
          ("GET", r"/api/kampanjer/forslag", suggestions_get, ADMIN),
          ("PUT", r"/api/kampanjer/rad", row_put, ADMIN),
          ("PUT", r"/api/kampanjer/rad/prislista", row_list_toggle, ADMIN),
          ("DELETE", r"/api/kampanjer/rad", row_delete, ADMIN),
          ("POST", r"/api/kampanjer/vecka", week_action, ADMIN),
          ("GET", r"/api/kampanjer", camp_list, PERMS),
          ("GET", r"/api/kampanjer/artiklar", camp_articles, PERMS),
          ("GET", r"/api/kampanjer/(\d+)", camp_get, PERMS),
          ("POST", r"/api/kampanjer", camp_create, ADMIN),
          ("PUT", r"/api/kampanjer/(\d+)", camp_update, ADMIN),
          ("DELETE", r"/api/kampanjer/(\d+)", camp_delete, ADMIN)]
