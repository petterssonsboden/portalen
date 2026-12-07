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


ROUTES = [("GET", r"/api/kampanj", api, PERMS)]
