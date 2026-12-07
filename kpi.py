"""Gemensam nyckeltalsmotor + budget/mål (Petterssons 4.0, Fas 2).

Alla vyer, informationsskärmar och rapporter ska hämta sina siffror härifrån så att definitionerna är desamma
(PLATTFORM.md §5):
- Orderingång = orderrader exkl. moms, ej makulerade, per orderdatum. Kundersättningar, korder-raden, 0-kronorsrader,
  emballage/dolda artiklar och dolda kunder räknas inte.
- Kg räknas bara för rader där artikelns vikt är känd (enhet kg, eller vikt i Fortnox). Täckningsgrad redovisas.
- Arbetsdagar = måndag–fredag utom svenska helgdagar (inkl. midsommar-, jul- och nyårsafton).
"""
import json
import time
from collections import defaultdict
from datetime import date, timedelta

srv = None
_cache = {"key": None, "data": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS kpi_budget (
  scope TEXT NOT NULL,            -- 'company' eller 'seller:<namn>'
  metric TEXT NOT NULL,           -- 'orders' (orderingång kr), 'kg', 'new_customers', 'placements'
  period TEXT NOT NULL,           -- 'YYYY-MM'
  amount REAL NOT NULL,
  updated_at TEXT, updated_by INTEGER,
  PRIMARY KEY (scope, metric, period)
);
"""
METRICS = {"orders": "Orderingång (kr)", "kg": "Beställd volym (kg)", "new_customers": "Nya kunder (st)", "placements": "Nya artikelplaceringar (st)"}
LONG_GOAL = {"year": 2028, "amount": 50_000_000}


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    conn.commit()


# ------------------------------------------------------------------ kalender
def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(y, month, day)


_hol = {}


def holidays(y):
    if y not in _hol:
        e = _easter(y)
        mid = next(date(y, 6, d) for d in range(19, 26) if date(y, 6, d).weekday() == 4)  # midsommarafton
        _hol[y] = {date(y, 1, 1), date(y, 1, 6), e - timedelta(days=2), e + timedelta(days=1), date(y, 5, 1),
                   e + timedelta(days=39), date(y, 6, 6), mid, date(y, 12, 24), date(y, 12, 25), date(y, 12, 26), date(y, 12, 31)}
    return _hol[y]


def is_workday(d):
    return d.weekday() < 5 and d not in holidays(d.year)


def workdays(a, b):
    """Antal arbetsdagar a..b (inklusive)."""
    n, d = 0, a
    while d <= b:
        n += is_workday(d)
        d += timedelta(days=1)
    return n


def week_start(d):
    return d - timedelta(days=d.weekday())


def month_end(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


# ------------------------------------------------------------------ data
def _weights(c):
    """Artikel -> kg per enhet (bara där det är känt)."""
    out = {}
    has_detail = "detail" in {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
    for nr, unit, raw, det in c.execute("SELECT article_number, unit, raw, %s FROM fx_articles" % ("detail" if has_detail else "NULL")):
        u = (unit or "").strip().lower()
        if u in ("kg", "kilo", "kilogram"):
            out[nr] = 1.0
            continue
        w = 0
        for src in (raw, det):   # artikellistan först, annars hela artikelkortet (där vikten står)
            try:
                w = (json.loads(src or "{}") or {}).get("Weight")
                w = float(w) if w not in (None, "") else 0
            except (ValueError, TypeError):
                w = 0
            if w > 0:
                break
        if w > 0:
            out[nr] = w / 1000.0  # Fortnox anger vikt i gram
    try:
        for nr, kg in c.execute("SELECT fx_article, kg_per_unit FROM items WHERE fx_article IS NOT NULL AND kg_per_unit>0"):
            out.setdefault(nr, kg)
    except Exception:
        pass
    return out


def lines(c):
    """Alla räknade orderrader: (orderdatum, leveransdatum, doc, kund, artikel, antal, värde, kg|None).
    Samma regler som säljinsikterna (insikter.excluder m.m.)."""
    import insikter
    rules = insikter.get_rules()
    exc = insikter.excluder(rules)
    ex_words = [w.lower() for w in rules.get("exclude_words", insikter.DEFAULT_RULES["exclude_words"]) if w]
    hidden = {str(x) for x in rules.get("hidden_customers") or []}
    comp = {x["doc"] for x in insikter.comp_data(c)}
    kmarks = insikter._mark_articles(c, "korder", "korder")
    std = {r[0]: r[1] or 0 for r in c.execute("SELECT article_number, sales_price FROM fx_articles")}
    wts = _weights(c)
    out = []
    for r in c.execute("SELECT o.doc, o.customer_number, o.order_date, COALESCE(NULLIF(o.delivery_date,''), o.order_date) dd, "
                       "r.article_number, r.description, COALESCE(NULLIF(r.delivered,0), r.ordered, 0) q, r.price, r.total "
                       "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND r.article_number<>''"):
        art, desc = r["article_number"], (r["description"] or "").lower()
        if r["doc"] in comp or art in kmarks or str(r["customer_number"]) in hidden or exc(art) or any(w in desc for w in ex_words):
            continue
        q = r["q"] or 0
        if q <= 0:
            continue
        if r["total"] is not None:
            v = r["total"] or (q * r["price"] if r["price"] else 0)
        elif r["price"] is not None:
            v = q * r["price"]
        else:
            v = q * std.get(art, 0)
        if not v:
            continue
        od = r["order_date"] or r["dd"]
        out.append((od, r["dd"], r["doc"], r["customer_number"], art, q, v, q * wts[art] if art in wts else None))
    return out


def _data(c):
    key = (c.execute("SELECT COUNT(*), MAX(fetched_at) FROM fx_orders").fetchone()[:], int(time.time() // 60), date.today())
    if _cache["key"] == key:
        return _cache["data"]
    ls = lines(c)
    _cache.update(key=key, data=ls)
    return ls


# ------------------------------------------------------------------ budget
def active_budget_rows(c, scope="company", years=None):
    """Månadsrader {YYYY-MM: belopp} från den AKTIVA (godkända och aktiverade) budgetversionen per år.
    Utkast och godkända men inte aktiverade versioner används aldrig."""
    try:
        q = ("SELECT l.period, l.amount FROM bud_lines l JOIN bud_versions v ON v.id=l.version_id "
             "WHERE v.status='active' AND l.scope=?")
        rows = {r[0]: r[1] for r in c.execute(q, (scope,))}
    except Exception:
        return {}
    if years:
        rows = {k: v for k, v in rows.items() if int(k[:4]) in years}
    return rows


def budget(c, metric, a, b, scope="company"):
    """Beslutad (aktiv) budget för perioden a..b. Månadsbudget fördelas på arbetsdagar inom månaden.
    Finns ingen aktiv budget för perioden → None (vyerna jämför då mot förra året)."""
    if metric not in ("orders", "sales"):
        return None
    rows = active_budget_rows(c, scope, set(range(a.year, b.year + 1)))
    if not rows:
        return None
    tot, d = 0.0, a.replace(day=1)
    while d <= b:
        per = d.strftime("%Y-%m")
        if per in rows:
            ms, me = max(d, a), min(month_end(d), b)
            wd_all = workdays(d, month_end(d)) or 1
            tot += rows[per] * workdays(ms, me) / wd_all
        d = month_end(d) + timedelta(days=1)
    return tot


def budget_put(h, u):
    d = h.body()
    scope = str(d.get("scope") or "company")[:80]
    metric = d.get("metric") or "orders"
    if metric not in METRICS:
        raise srv.ApiError(400, "Okänt nyckeltal")
    vals = d.get("months") or {}
    with srv.db_lock:
        c = srv.db()
        for per, amt in vals.items():
            per = str(per)[:7]
            if len(per) != 7 or per[4] != "-":
                continue
            if amt in (None, ""):
                c.execute("DELETE FROM kpi_budget WHERE scope=? AND metric=? AND period=?", (scope, metric, per))
            else:
                c.execute("INSERT INTO kpi_budget(scope,metric,period,amount,updated_at,updated_by) VALUES(?,?,?,?,?,?) "
                          "ON CONFLICT(scope,metric,period) DO UPDATE SET amount=excluded.amount, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                          (scope, metric, per, float(str(amt).replace(" ", "").replace(",", ".")), srv.now(), u["id"]))
        c.commit()
    h.send_json({"ok": True})


def budget_get(h, u):
    qs = getattr(h, "query", {}) or {}
    y = int(qs.get("year") or date.today().year)
    metric = qs.get("metric") or "orders"
    with srv.db_lock:
        c = srv.db()
        ls = _data(c)
        rows = [dict(r) for r in c.execute("SELECT scope, period, amount FROM kpi_budget WHERE metric=? AND period LIKE ?", (metric, f"{y}-%"))]
        scopes = sorted({r[0] for r in c.execute("SELECT DISTINCT scope FROM kpi_budget")} | {"company"})
        try:
            import crm
            sellers = [s["name"] for s in crm.sellers(c) if s["active"]]
        except Exception:
            sellers = []
    # utfall per månad (i år och förra året) + säsongsandelar för förslag
    act = defaultdict(float)
    for od, dd, doc, cn, art, q, v, kg in ls:
        if od[:4] in (str(y), str(y - 1), str(y - 2)):
            act[od[:7]] += (kg or 0) if metric == "kg" else v if metric == "orders" else 0
    ly = [act.get(f"{y - 1}-{m:02d}", 0) for m in range(1, 13)]
    ly2 = [act.get(f"{y - 2}-{m:02d}", 0) for m in range(1, 13)]
    base = [a + b for a, b in zip(ly, ly2)]
    tot = sum(base) or 0
    wds = [workdays(date(y, m, 1), month_end(date(y, m, 1))) for m in range(1, 13)]
    h.send_json({"year": y, "metric": metric, "metrics": METRICS, "budget": rows, "scopes": scopes, "sellers": sellers,
                 "actual": [act.get(f"{y}-{m:02d}", 0) for m in range(1, 13)], "last_year": ly,
                 "season_share": [b / tot for b in base] if tot and all(base) else [wd / sum(wds) for wd in wds],
                 "season_basis": "säsong (två senaste åren)" if tot and all(base) else "arbetsdagar (historik saknas för vissa månader)",
                 "workdays": [workdays(date(y, m, 1), month_end(date(y, m, 1))) for m in range(1, 13)]})


# ------------------------------------------------------------------ nyckeltal
def _sum(ls, a, b, key="od"):
    i = 0 if key == "od" else 1
    a, b = a.isoformat(), b.isoformat()
    v = kg = 0.0
    docs, kgcov = set(), [0, 0]
    custs = set()
    for x in ls:
        if a <= x[i] <= b:
            v += x[6]
            docs.add(x[2])
            custs.add(x[3])
            kgcov[1] += 1
            if x[7] is not None:
                kg += x[7]
                kgcov[0] += 1
    return {"value": round(v), "orders": len(docs), "kg": round(kg), "kg_coverage": round(kgcov[0] / kgcov[1] * 100) if kgcov[1] else 0,
            "avg": round(v / len(docs)) if docs else 0, "customers": len(custs)}


def _ly(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d - timedelta(days=365)


def overview(c, today=None):
    """Alla nyckeltal informationsskärmarna och ledningen behöver – från lokal data, aldrig direkt från Fortnox."""
    today = today or date.today()
    ls = _data(c)
    first = min((x[0] for x in ls), default=None)
    ws, ms, ys = week_start(today), today.replace(day=1), today.replace(month=1, day=1)
    per = {"today": (today, today), "week": (ws, today), "month": (ms, today), "year": (ys, today),
           "r12": (_ly(today) + timedelta(days=1), today)}
    k = {}
    for name, (a, b) in per.items():
        cur = _sum(ls, a, b)
        prev = _sum(ls, _ly(a), _ly(b))
        k[name] = {**cur, "ly": prev["value"], "ly_orders": prev["orders"], "from": a.isoformat(), "to": b.isoformat(),
                   "ly_ok": bool(first) and _ly(a).isoformat() >= first}
    # budget / mål
    goals = {}
    for name, (a, b) in (("today", (today, today)), ("week", (ws, ws + timedelta(days=6))), ("month", (ms, month_end(today))),
                         ("year", (ys, today.replace(month=12, day=31)))):
        g = budget(c, "orders", a, b)
        if g is not None:
            done = k[name]["value"]
            left_days = workdays(today + timedelta(days=1), b) + (1 if is_workday(today) else 0)
            goals[name] = {"goal": round(g), "done": done, "pct": round(done / g * 100) if g else None, "left": round(max(0, g - done)),
                           "workdays_left": left_days, "per_day_needed": round(max(0, g - done) / left_days) if left_days else None}
    # dagliga serier (senaste 30 dagar) och veckans dagar mot förra året
    daily = defaultdict(float)
    for x in ls:
        daily[x[0]] += x[6]
    last30 = [{"d": (today - timedelta(days=i)).isoformat(), "v": round(daily.get((today - timedelta(days=i)).isoformat(), 0))} for i in range(29, -1, -1)]
    # år och månader
    yearly = defaultdict(float)
    monthly = defaultdict(float)
    for x in ls:
        yearly[x[0][:4]] += x[6]
        monthly[x[0][:7]] += x[6]
    months24 = []
    d = today.replace(day=1)
    for _ in range(24):
        months24.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    months24.reverse()
    # prognos helår: hittills i år + resterande månader enligt förra årets utfall × årets tillväxt (YTD mot YTD förra året)
    growth = (k["year"]["value"] / k["year"]["ly"]) if k["year"]["ly"] and k["year"]["ly_ok"] else None
    rest_ly = sum(v for x, v in daily.items() if _ly(today).isoformat() < x <= f"{today.year - 1}-12-31")
    forecast = None
    if growth is not None:
        forecast = {"realistic": round(k["year"]["value"] + rest_ly * growth), "cautious": round(k["year"]["value"] + rest_ly * min(growth, 1.0) * 0.95),
                    "offensive": round(k["year"]["value"] + rest_ly * max(growth, 1.0) * 1.08), "growth_pct": round((growth - 1) * 100, 1),
                    "assumption": "Resten av året = förra årets utfall samma period × årets tillväxt hittills (försiktig: högst 0 % tillväxt −5 %, offensiv: minst 0 % +8 %)."}
    # rekord (inom tillgänglig historik)
    wk = defaultdict(float)
    for dd, v in daily.items():
        wk[week_start(date.fromisoformat(dd)).isoformat()] += v
    rec = {}
    for name, src, cur_key in (("day", daily, today.isoformat()), ("week", wk, ws.isoformat()), ("month", monthly, today.strftime("%Y-%m"))):
        past = {kk: vv for kk, vv in src.items() if kk != cur_key}
        best = max(past.items(), key=lambda kv: kv[1]) if past else None
        cur = src.get(cur_key, 0)
        rec[name] = {"best_key": best[0] if best else None, "best": round(best[1]) if best else 0, "current": round(cur),
                     "is_record": bool(best) and cur > best[1], "left": round(max(0, best[1] - cur)) if best else None}
    # kunder
    cust_first = {}
    cust_last_before = {}
    for x in sorted(ls, key=lambda x: x[0]):
        cust_first.setdefault(x[3], x[0])
    act365 = {x[3] for x in ls if x[0] > (today - timedelta(days=365)).isoformat()}
    new_month = [cn for cn, f in cust_first.items() if f >= ms.isoformat() and first and f > (date.fromisoformat(first) + timedelta(days=60)).isoformat()]
    new_year = [cn for cn, f in cust_first.items() if f >= ys.isoformat() and first and f > (date.fromisoformat(first) + timedelta(days=60)).isoformat()]
    # återaktiverade: köpt i år efter ett uppehåll på minst 180 dagar
    by_c = defaultdict(list)
    for x in ls:
        by_c[x[3]].append(x[0])
    react_year = 0
    for cn, ds in by_c.items():
        ds = sorted(set(ds))
        for p, q in zip(ds, ds[1:]):
            if q >= ys.isoformat() and (date.fromisoformat(q) - date.fromisoformat(p)).days >= 180:
                react_year += 1
                break
    # nya artikelplaceringar (kund × artikel köpt första gången) – kräver minst 90 dagars historik före
    fam_first = {}
    try:
        import insikter
        fam = insikter.family_fn(insikter.get_rules(), {x[4] for x in ls})
    except Exception:
        fam = lambda a: a
    for x in sorted(ls, key=lambda x: x[0]):
        fam_first.setdefault((x[3], fam(x[4])), x[0])
    ok_from = (date.fromisoformat(first) + timedelta(days=90)).isoformat() if first else "9999"
    plac_month = sum(1 for f in fam_first.values() if f >= ms.isoformat() and f >= ok_from)
    plac_week = sum(1 for f in fam_first.values() if f >= ws.isoformat() and f >= ok_from)
    plac_year = sum(1 for f in fam_first.values() if f >= ys.isoformat() and f >= ok_from)
    # toppartiklar denna månad
    art_m = defaultdict(float)
    for x in ls:
        if x[0] >= ms.isoformat():
            art_m[x[4]] += x[6]
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    top_art = [{"article": a, "name": names.get(a, a), "value": round(v)} for a, v in sorted(art_m.items(), key=lambda kv: -kv[1])[:8]]
    return {"today": today.isoformat(), "history_from": first, "k": k, "goals": goals, "last30": last30,
            "years": [{"y": y, "v": round(v), "partial": y == str(today.year) or (first and y == first[:4])} for y, v in sorted(yearly.items())],
            "months24": [{"m": m, "v": round(monthly.get(m, 0)), "ly": round(monthly.get(f"{int(m[:4]) - 1}{m[4:]}", 0))} for m in months24],
            "forecast": forecast, "records": rec, "long_goal": LONG_GOAL,
            "customers": {"active": len(act365), "new_month": len(new_month), "new_year": len(new_year), "reactivated_year": react_year},
            "placements": {"week": plac_week, "month": plac_month, "year": plac_year, "valid_from": ok_from},
            "top_articles": top_art,
            "budget_year": budget(c, "orders", ys, today.replace(month=12, day=31)),
            "sync": {"last": srv.get_setting("fx_last_sync", "") or srv.get_setting("fx_ord_last_sync", ""),
                     "orders_last": srv.get_setting("fx_ord_last_sync", "")}}


def seller_overview(c, today=None):
    """Per ansvarig säljare: orderingång vecka/månad/år mot förra året och mot säljarbudget (bara för behöriga vyer)."""
    today = today or date.today()
    ls = _data(c)
    import insikter
    own = insikter._owners(c, today)
    ws, ms, ys = week_start(today), today.replace(day=1), today.replace(month=1, day=1)
    acc = defaultdict(lambda: defaultdict(float))
    for x in ls:
        s = own.get(x[3]) or "(saknar säljare)"
        for nm, a in (("week", ws), ("month", ms), ("year", ys)):
            if x[0] >= a.isoformat() and x[0] <= today.isoformat():
                acc[s][nm] += x[6]
            if _ly(a).isoformat() <= x[0] <= _ly(today).isoformat():
                acc[s][nm + "_ly"] += x[6]
    out = []
    for s, v in acc.items():
        g = budget(c, "orders", ms, month_end(today), "seller:" + s)
        out.append({"seller": s, **{k: round(vv) for k, vv in v.items()}, "month_goal": round(g) if g else None,
                    "month_pct": round(v["month"] / g * 100) if g else None})
    return sorted(out, key=lambda x: -x.get("month", 0))


def api_overview(h, u):
    with srv.db_lock:
        h.send_json(overview(srv.db()))


ROUTES = [
    ("GET", r"/api/kpi/oversikt", api_overview, "sale"),
    ("GET", r"/api/kpi/budget", budget_get, "budget_admin"),
    ("PUT", r"/api/kpi/budget", budget_put, "budget_admin"),
]
