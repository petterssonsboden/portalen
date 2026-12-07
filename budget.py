"""Budget, budgetförslag och löpande prognos (Petterssons 4.0, V1).

Tre saker hålls tydligt isär:
- **Statistisk prognos** – räknas om automatiskt (forecast()).
- **Föreslagen budget** – genererade scenarier (proposals()); sparas bara om någon väljer att spara en version (utkast).
- **Beslutad budget** – en version som godkänts och aktiverats manuellt. Bara den aktiva versionen används av
  skärmar, ledning och mål (kpi.budget). Aktiveras aldrig automatiskt.

Underlag: fakturerad nettoförsäljning exkl. moms efter krediteringar (sales.py) när kundfakturor finns,
annars orderingång (kpi.lines). Vilket underlag som använts står i varje analys och version.
Månadsfördelning = årsbelopp × säsongsindex (per arbetsdag) × arbetsdagar i målmånaden – aldrig lika per månad.
"""
import json
import math
import statistics
import time
from collections import defaultdict
from datetime import date, timedelta

srv = None
_cache = {"key": None, "data": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS bud_versions (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  year INTEGER NOT NULL,
  scenario TEXT NOT NULL DEFAULT '',
  basis TEXT NOT NULL DEFAULT 'orders',      -- invoiced | orders
  status TEXT NOT NULL DEFAULT 'draft',      -- draft | approved | active | archived
  params TEXT NOT NULL DEFAULT '{}',
  analysis TEXT NOT NULL DEFAULT '{}',
  created_at TEXT, created_by INTEGER,
  approved_at TEXT, approved_by INTEGER,
  activated_at TEXT, activated_by INTEGER
);
CREATE TABLE IF NOT EXISTS bud_lines (
  version_id INTEGER NOT NULL REFERENCES bud_versions(id),
  scope TEXT NOT NULL,                       -- company | seller:<namn> | group:<namn> | county:<län>
  period TEXT NOT NULL,                      -- YYYY-MM
  amount REAL NOT NULL,
  PRIMARY KEY (version_id, scope, period)
);
CREATE TABLE IF NOT EXISTS bud_log (
  id INTEGER PRIMARY KEY, at TEXT, user_id INTEGER, version_id INTEGER, action TEXT, detail TEXT
);
"""
STATUS_SV = {"draft": "Utkast", "approved": "Godkänd", "active": "Aktiv (beslutad)", "archived": "Arkiverad"}
SCEN_SV = {"cautious": "Försiktig", "realistic": "Realistisk", "offensive": "Offensiv", "target": "Målscenario 50 Mkr 2028",
           "custom": "Egen nivå", "manual": "Manuell"}
LONG_GOAL = (2028, 50_000_000)
MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]
SEASON_NOTES = {3: "påsk (mars/april)", 4: "påsk/valborg", 5: "valborg, grillsäsongen startar", 6: "grillsäsong, midsommar",
                7: "semesterperiod", 8: "grillsäsong/semester", 9: "älgjakt", 10: "älgjakt", 11: "julhandeln startar", 12: "julhandel"}


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    # tidigare manuell budget (kpi_budget) flyttas en gång till utkastversioner – kpi_budget lämnas orörd
    if not conn.execute("SELECT 1 FROM settings WHERE key='bud_migrated_v1'").fetchone():
        try:
            rows = conn.execute("SELECT scope, period, amount FROM kpi_budget WHERE metric='orders'").fetchall()
        except Exception:
            rows = []
        by_y = defaultdict(list)
        for sc, per, amt in rows:
            by_y[int(per[:4])].append((sc, per, amt))
        for y, lst in sorted(by_y.items()):
            vid = conn.execute("INSERT INTO bud_versions(name,year,scenario,basis,status,params,created_at) VALUES(?,?,?,?,?,?,?)",
                               (f"Tidigare manuell budget {y}", y, "manual", "orders", "draft", json.dumps({"source": "kpi_budget"}), srv.now())).lastrowid
            for sc, per, amt in lst:
                conn.execute("INSERT OR REPLACE INTO bud_lines(version_id,scope,period,amount) VALUES(?,?,?,?)", (vid, sc, per, amt))
        conn.execute("INSERT INTO settings(key,value) VALUES('bud_migrated_v1','1')")
    conn.commit()


# ------------------------------------------------------------------ underlag
def _kpi():
    import kpi
    return kpi


def series(c):
    """Daglig försäljning + transaktioner (för avvikelser, kunder, artiklar). Fakturor om de finns, annars ordrar."""
    import sales
    kpi = _kpi()
    inv = sales.has_invoices(c)
    key = (inv, c.execute("SELECT COUNT(*) FROM fx_orders").fetchone()[0],
           c.execute("SELECT COUNT(*), SUM(rows_fetched) FROM fx_cinvoices").fetchone()[:] if inv else 0, int(time.time() // 120))
    if _cache["key"] == key:
        return _cache["data"]
    docs = []      # (datum, doc, kundnr, värde)
    arts = []      # (datum, kundnr, artikel, antal, värde)
    if inv:
        for x in sales.invoices(c):
            docs.append((x["d"], x["doc"], x["cn"], x["net"]))
        for d, cn, art, q, v, acc, doc in sales.article_lines(c):
            arts.append((d, cn, art, q, v))
        basis = "invoiced"
    else:
        per = defaultdict(lambda: [None, None, 0.0])
        for od, dd, doc, cn, art, q, v, kg in kpi.lines(c):
            p = per[doc]
            p[0], p[1] = od, cn
            p[2] += v
            arts.append((od, cn, art, q, v))
        docs = [(p[0], doc, p[1], p[2]) for doc, p in per.items()]
        basis = "orders"
    data = {"basis": basis, "docs": docs, "arts": arts}
    _cache.update(key=key, data=data)
    return data


def _outliers(docs):
    """Avvikande engångsbeställningar: > median × 8 OCH > 3 % av månadens försäljning."""
    if len(docs) < 20:
        return set(), []
    med = statistics.median([abs(v) for _, _, _, v in docs if v]) or 1
    month = defaultdict(float)
    for d, _, _, v in docs:
        month[d[:7]] += v
    out, lst = set(), []
    for d, doc, cn, v in docs:
        if v > med * 8 and v > 0.03 * max(month[d[:7]], 1):
            out.add(doc)
            lst.append({"date": d, "doc": doc, "customer_number": cn, "value": round(v), "x_median": round(v / med, 1),
                        "share_of_month": round(v / max(month[d[:7]], 1) * 100, 1)})
    return out, sorted(lst, key=lambda x: -x["value"])


def _daily(docs, skip=()):
    dd = defaultdict(float)
    for d, doc, cn, v in docs:
        if doc not in skip:
            dd[d] += v
    return dd


def _ly(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d - timedelta(days=365)


def season_index(dd, today):
    """Säsongsindex per månad, per arbetsdag (1.0 = genomsnittlig arbetsdag). Snitt över alla hela kalenderår i
    historiken; finns inget helt år används de senaste 12 månaderna, och saknade månader får 1.0."""
    kpi = _kpi()
    months = defaultdict(float)
    for d, v in dd.items():
        months[d[:7]] += v
    if not months:
        return [1.0] * 12, "ingen historik"
    first = min(months)
    years = [y for y in range(int(first[:4]), today.year) if f"{y}-01" >= first and all(f"{y}-{m:02d}" in months for m in range(1, 13))]
    idx_sets = []
    for y in years:
        pw = []
        for m in range(1, 13):
            wd = kpi.workdays(date(y, m, 1), kpi.month_end(date(y, m, 1))) or 1
            pw.append(months[f"{y}-{m:02d}"] / wd)
        mean = sum(pw) / 12 or 1
        idx_sets.append([p / mean for p in pw])
    if idx_sets:
        return [sum(s[m] for s in idx_sets) / len(idx_sets) for m in range(12)], f"hela år {years[0]}–{years[-1]}" if len(years) > 1 else f"helåret {years[0]}"
    pw = {}
    d = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    for _ in range(12):
        k = d.strftime("%Y-%m")
        if k in months:
            wd = kpi.workdays(d, kpi.month_end(d)) or 1
            pw[d.month] = months[k] / wd
        d = (d - timedelta(days=1)).replace(day=1)
    mean = (sum(pw.values()) / len(pw)) if pw else 1
    return [pw.get(m, mean) / mean if mean else 1.0 for m in range(1, 13)], "senaste 12 månaderna (inget helt kalenderår finns)"


def spread(amount, year, idx):
    """Årsbelopp → 12 månader efter säsongsindex × arbetsdagar i målåret. Summan blir exakt årsbeloppet."""
    kpi = _kpi()
    w = [idx[m - 1] * kpi.workdays(date(year, m, 1), kpi.month_end(date(year, m, 1))) for m in range(1, 13)]
    tw = sum(w) or 1
    vals = [round(amount * x / tw) for x in w]
    vals[11] += round(amount) - sum(vals)
    return {f"{year}-{m:02d}": vals[m - 1] for m in range(1, 13)}


def _sum(dd, a, b):
    A, B = a.isoformat(), b.isoformat()
    return sum(v for k, v in dd.items() if A <= k <= B)


def _expected_share(idx, a, b):
    """Hur stor del av ett normalår perioden a..b motsvarar (säsongs- och arbetsdagsjusterat)."""
    kpi = _kpi()
    y = a.year
    tot = sum(idx[m - 1] * kpi.workdays(date(y, m, 1), kpi.month_end(date(y, m, 1))) for m in range(1, 13)) or 1
    s, d = 0.0, a
    while d <= b:
        if kpi.is_workday(d):
            s += idx[d.month - 1]
        d += timedelta(days=1)
    return s / tot


# ------------------------------------------------------------------ analys
def analyse(c, today=None):
    today = today or date.today()
    kpi = _kpi()
    S = series(c)
    docs = S["docs"]
    skip, outl = _outliers(docs)
    dd_all = _daily(docs)
    dd = _daily(docs, skip)
    if not dd_all:
        return {"available": False, "basis": S["basis"]}
    first = min(dd_all)
    idx, idx_src = season_index(dd, today)
    years, quarters, months, weeks = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float)
    for d, v in dd_all.items():
        years[d[:4]] += v
        quarters[f"{d[:4]}-K{(int(d[5:7]) - 1) // 3 + 1}"] += v
        months[d[:7]] += v
        dt = date.fromisoformat(d)
        iso = dt.isocalendar()
        weeks[f"{iso[0]}-v{iso[1]:02d}"] += v
    r12a = _ly(today) + timedelta(days=1)
    r12 = _sum(dd, r12a, today)
    prev12 = _sum(dd, _ly(r12a), _ly(today))
    have24 = first <= _ly(r12a).isoformat()
    g12 = (r12 / prev12 - 1) if have24 and prev12 else None
    trends = {}
    for n in (30, 90, 180, 365):
        a = today - timedelta(days=n - 1)
        v = _sum(dd, a, today)
        share = _expected_share(idx, a, today) if n < 365 else 1
        lyv = _sum(dd, _ly(a), _ly(today)) if first <= _ly(a).isoformat() else None
        trends[str(n)] = {"value": round(v), "annualized_raw": round(v * 365 / n), "annualized_season": round(v / share) if share else None,
                          "ly": round(lyv) if lyv is not None else None, "vs_ly_pct": round((v / lyv - 1) * 100, 1) if lyv else None}
    # per arbetsdag per månad (senaste 24 mån)
    per_wd = []
    d = today.replace(day=1)
    for _ in range(24):
        k = d.strftime("%Y-%m")
        wd = kpi.workdays(d, min(kpi.month_end(d), today)) if k == today.strftime("%Y-%m") else kpi.workdays(d, kpi.month_end(d))
        per_wd.append({"m": k, "value": round(months.get(k, 0)), "workdays": wd, "per_workday": round(months.get(k, 0) / wd) if wd else 0})
        d = (d - timedelta(days=1)).replace(day=1)
    per_wd.reverse()
    # kunder: nya/förlorade per år
    cust_years = defaultdict(set)
    for dte, doc, cn, v in docs:
        if v > 0:
            cust_years[cn].add(int(dte[:4]))
    ys = sorted({y for s in cust_years.values() for y in s})
    cust = []
    for y in ys:
        act = {cn for cn, s in cust_years.items() if y in s}
        new = {cn for cn in act if min(cust_years[cn]) == y and y > ys[0]}
        lost = {cn for cn, s in cust_years.items() if (y - 1) in s and y not in s and y <= today.year}
        cust.append({"year": y, "active": len(act), "new": len(new), "lost": len(lost) if y > ys[0] else None})
    # dimensioner: senaste 12 mån mot föregående 12
    dims, uncat = _dimensions(c, S, today, skip)
    pv = _price_volume(S["arts"], today)
    # säsongsbeskrivning
    ranked = sorted(range(12), key=lambda m: -idx[m])
    season_txt = (f"Starkast per arbetsdag: {', '.join(MON[m] for m in ranked[:3])}; svagast: {', '.join(MON[m] for m in ranked[-3:])}. "
                  + "; ".join(f"{MON[m - 1]} {idx[m - 1]:.2f} ({SEASON_NOTES[m]})" for m in sorted(SEASON_NOTES) if True)
                  + ". Påsk och midsommar flyttar mellan åren – arbetsdagarna i målåret räknas om, och helgdagarna tas bort (kpi.holidays).")
    return {"available": True, "basis": S["basis"], "basis_sv": "fakturerad nettoförsäljning exkl. moms efter krediteringar" if S["basis"] == "invoiced" else "orderingång exkl. moms (fakturor saknas)",
            "history_from": first, "today": today.isoformat(),
            "years": [{"y": y, "v": round(v), "partial": y == str(today.year) or y == first[:4]} for y, v in sorted(years.items())],
            "quarters": [{"q": q, "v": round(v)} for q, v in sorted(quarters.items())][-12:],
            "months": [{"m": m, "v": round(v)} for m, v in sorted(months.items())][-36:],
            "weeks": [{"w": w, "v": round(v)} for w, v in sorted(weeks.items())][-26:],
            "per_workday": per_wd, "r12": round(r12), "prev12": round(prev12) if have24 else None, "growth_r12_pct": round(g12 * 100, 1) if g12 is not None else None,
            "trends": trends, "season_index": [round(x, 3) for x in idx], "season_source": idx_src, "season_text": season_txt,
            "outliers": outl[:30], "outlier_value": round(sum(x["value"] for x in outl)), "customers": cust, "dims": dims, "uncat": uncat, "price_volume": pv}


def _dimensions(c, S, today, skip):
    import insikter
    import sales
    try:
        import crm
        cus = crm._customers(c)
        cls = crm._class_rows(c)
        cl = {cn: crm.classify(cu, cls.get(cn)) for cn, cu in cus.items()}
    except Exception:
        cus, cl = {}, {}
    own = insikter._owners(c, today)
    grp = sales.groups(c)
    a1, b1 = (_ly(today) + timedelta(days=1)).isoformat(), today.isoformat()
    a0, b0 = (_ly(_ly(today)) + timedelta(days=1)).isoformat(), _ly(today).isoformat()
    acc = {k: defaultdict(lambda: [0.0, 0.0]) for k in ("seller", "chain", "county", "group")}
    per_cust = defaultdict(lambda: [0.0, 0.0])
    for d, doc, cn, v in S["docs"]:
        if doc in skip:
            continue
        k = 0 if a1 <= d <= b1 else 1 if a0 <= d <= b0 else None
        if k is None:
            continue
        acc["seller"][own.get(cn) or "(saknar säljare)"][k] += v
        per_cust[cn][k] += v
        x = cl.get(cn) or {}
        acc["chain"][x.get("chain") or x.get("store_type") or "Övriga"][k] += v
        acc["county"][x.get("county") or "Okänt län"][k] += v
    for d, cn, art, q, v in S["arts"]:
        k = 0 if a1 <= d <= b1 else 1 if a0 <= d <= b0 else None
        if k is not None:
            acc["group"][grp.get(art) or "Okategoriserad"][k] += v
    dims = {name: sorted(({"key": key, "r12": round(v[0]), "prev12": round(v[1]), "growth_pct": round((v[0] / v[1] - 1) * 100, 1) if v[1] else None}
                          for key, v in dct.items()), key=lambda x: -x["r12"]) for name, dct in acc.items()}
    return dims, _uncategorized(per_cust, cus, cl)


UNCAT_LISTS = [
    ("county_unknown", "Okänt län", "Kunden saknar postnummer (leveransadress) och län är inte satt för hand."),
    ("county_other", "Övriga Sverige", "Postnumret ligger utanför Norrbotten–Gävleborg. Stämmer det inte: sätt län för hand."),
    ("chain_none", "Saknar kedja och butikstyp", "Namnet säger inget om kedja/butikstyp. Hamnar under 'Övriga' i kedjetabellen."),
]


def _uncategorized(per_cust, cus, cl, limit=60):
    """Kunderna bakom 'Okänt län', 'Övriga Sverige' och 'Övriga' (kedja), störst försäljning först – så att de går att kategorisera."""
    out = []
    for key, title, why in UNCAT_LISTS:
        rows = []
        for cn, (v1, v0) in per_cust.items():
            if v1 <= 0 and v0 <= 0:
                continue
            x = cl.get(cn) or {}
            hit = (not x.get("county")) if key == "county_unknown" else x.get("county") == "Övriga Sverige" if key == "county_other" \
                else not (x.get("chain") or x.get("store_type"))
            if hit:
                cu = cus.get(cn) or {}
                rows.append({"customer_number": cn, "name": cu.get("name") or cn, "zip": cu.get("zip") or "", "city": cu.get("city") or "",
                             "r12": round(v1), "prev12": round(v0)})
        rows.sort(key=lambda r: (-r["r12"], -r["prev12"]))
        out.append({"key": key, "title": title, "why": why, "count": len(rows), "r12": round(sum(r["r12"] for r in rows)),
                    "rows": rows[:limit]})
    return out


def _price_volume(arts, today):
    """Pris- och volymeffekt senaste 12 mån mot föregående 12 (artiklar som såldes båda perioderna)."""
    a1, b1 = (_ly(today) + timedelta(days=1)).isoformat(), today.isoformat()
    a0, b0 = (_ly(_ly(today)) + timedelta(days=1)).isoformat(), _ly(today).isoformat()
    s = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])  # q1, v1, q0, v0
    for d, cn, art, q, v in arts:
        if a1 <= d <= b1:
            s[art][0] += q; s[art][1] += v
        elif a0 <= d <= b0:
            s[art][2] += q; s[art][3] += v
    price = vol = 0.0
    n = 0
    for art, (q1, v1, q0, v0) in s.items():
        if q1 > 0 and q0 > 0 and v1 > 0 and v0 > 0:
            p1, p0 = v1 / q1, v0 / q0
            price += (p1 - p0) * q1
            vol += (q1 - q0) * p0
            n += 1
    if not n:
        return None
    base = sum(v[3] for v in s.values() if v[2] > 0 and v[0] > 0) or 1
    return {"articles": n, "price_effect": round(price), "volume_effect": round(vol), "price_pct": round(price / base * 100, 1), "volume_pct": round(vol / base * 100, 1),
            "text": "Prisökningar står för " + ("mer" if abs(price) > abs(vol) else "mindre") + " av förändringen än ökad volym."}


# ------------------------------------------------------------------ förslag
def _years_between(a, b):
    return (b - a).days / 365.25


def proposals(c, year, custom_amount=None, custom_growth=None, today=None):
    today = today or date.today()
    an = analyse(c, today)
    if not an.get("available"):
        raise srv.ApiError(400, "Ingen försäljningshistorik finns att räkna på än")
    idx = an["season_index"]
    base = an["r12"]  # rullande 12 mån exkl. avvikande engångsbeställningar
    mid_base = today - timedelta(days=182)
    dist = _years_between(mid_base, date(year, 7, 1))
    g12 = an["growth_r12_pct"] / 100 if an["growth_r12_pct"] is not None else None
    t90 = an["trends"]["90"]["annualized_season"]
    g90 = (t90 / base - 1) if base and t90 else None
    if g12 is not None and g90 is not None:
        g_trend, src = 0.6 * g12 + 0.4 * g90, f"60 % R12-tillväxt ({g12 * 100:+.1f} %) + 40 % säsongsjusterad 90-dagarstrend ({g90 * 100:+.1f} %)"
    elif g12 is not None:
        g_trend, src = g12, f"R12-tillväxt {g12 * 100:+.1f} %"
    elif g90 is not None:
        g_trend, src = g90, f"säsongsjusterad 90-dagarstrend {g90 * 100:+.1f} % (mindre än två års historik)"
    else:
        g_trend, src = 0.0, "ingen trend kan beräknas – 0 %"
    clamp = lambda x, lo, hi: max(lo, min(hi, x))
    g_r = clamp(g_trend, -0.05, 0.20)
    g_c = clamp(min(g_trend * 0.5, 0.03), -0.05, 0.03)
    g_o = max(g_r, 0) + 0.10
    gy, gamt = LONG_GOAL
    dist_goal = _years_between(mid_base, date(gy, 7, 1))
    g_t = (gamt / base) ** (1 / dist_goal) - 1 if base > 0 and dist_goal > 0 else None
    out = []

    def mk(key, g, assumption):
        amt = base * (1 + g) ** dist if g is not None else None
        if amt is None:
            return
        out.append({"scenario": key, "name": SCEN_SV[key], "growth_pct": round(g * 100, 1), "amount": round(amt), "months": spread(amt, year, idx),
                    "assumption": assumption})
    mk("cautious", g_c, f"Försiktig utveckling av befintlig försäljning: halva trenden, högst +3 % och lägst −5 % per år. Trend: {src}.")
    mk("realistic", g_r, f"Nuvarande trend ({src}), begränsad till −5 … +20 % per år.")
    mk("offensive", g_o, "Realistisk trend (minst 0 %) + 10 procentenheter från aktiv merförsäljning, nya kunder och geografisk expansion.")
    if g_t is not None:
        mk("target", g_t, f"Nödvändig årlig tillväxt från dagens R12 ({base:,.0f} kr) för att nå {gamt / 1e6:.0f} Mkr {gy}.".replace(",", " "))
    if custom_amount:
        a = float(custom_amount)
        out.append({"scenario": "custom", "name": SCEN_SV["custom"], "growth_pct": round(((a / base) ** (1 / dist) - 1) * 100, 1) if base and dist > 0 else None,
                    "amount": round(a), "months": spread(a, year, idx), "assumption": "Egen årsomsättning, fördelad efter säsong och arbetsdagar."})
    elif custom_growth not in (None, ""):
        mk("custom", float(custom_growth) / 100, f"Egen tillväxt {float(custom_growth):+.1f} % per år från R12.")
    return {"year": year, "basis": an["basis"], "basis_sv": an["basis_sv"], "base_r12": base, "season_index": idx, "season_source": an["season_source"],
            "outlier_value": an["outlier_value"], "scenarios": out, "growth_needed_2028_pct": round(g_t * 100, 1) if g_t is not None else None,
            "note": "Basen är rullande 12 månader utan avvikande engångsbeställningar. Föreslagen budget – inte beslutad förrän den godkänts och aktiverats."}


def _shares(c, today):
    """Andelar per säljare, produktgrupp och län (senaste 12 mån), säljare justerade för trend (90 d mot 90 d innan, ±10 %)."""
    an = analyse(c, today)
    S = series(c)
    skip, _ = _outliers(S["docs"])
    import insikter
    own = insikter._owners(c, today)
    a90, b90 = (today - timedelta(days=89)).isoformat(), today.isoformat()
    p90a, p90b = (today - timedelta(days=179)).isoformat(), (today - timedelta(days=90)).isoformat()
    r90, p90 = defaultdict(float), defaultdict(float)
    for d, doc, cn, v in S["docs"]:
        if doc in skip:
            continue
        s = own.get(cn) or "(saknar säljare)"
        if a90 <= d <= b90:
            r90[s] += v
        elif p90a <= d <= p90b:
            p90[s] += v
    out = {}
    for dim, prefix in (("seller", "seller:"), ("group", "group:"), ("county", "county:")):
        rows = an["dims"][dim]
        w = {}
        for x in rows:
            if x["r12"] <= 0:
                continue
            adj = 1.0
            if dim == "seller" and p90.get(x["key"]):
                adj = 1 + max(-0.1, min(0.1, (r90[x["key"]] / p90[x["key"]] - 1) * 0.5))
            w[prefix + x["key"]] = x["r12"] * adj
        tot = sum(w.values()) or 1
        out[dim] = {k: v / tot for k, v in w.items()}
    return out


def _lines_from(company, shares):
    lines = [("company", p, a) for p, a in company.items()]
    for dim, sh in shares.items():
        keys = list(sh)
        for p, a in company.items():
            vals = [round(a * sh[k]) for k in keys]
            if vals:
                vals[-1] += round(a) - sum(vals)  # summan per dimension = företagets månad
            lines += [(k, p, v) for k, v in zip(keys, vals)]
    return lines


# ------------------------------------------------------------------ prognos
def forecast(c, year=None, today=None):
    today = today or date.today()
    year = year or today.year
    kpi = _kpi()
    S = series(c)
    skip, _ = _outliers(S["docs"])
    dd = _daily(S["docs"])
    dd_x = _daily(S["docs"], skip)
    idx, _src = season_index(dd_x, today)
    # run-rate per säsongsjusterad arbetsdag, senaste 90 dagarna
    a = today - timedelta(days=89)
    wsum, d = 0.0, a
    while d <= today:
        if kpi.is_workday(d):
            wsum += idx[d.month - 1]
        d += timedelta(days=1)
    rate = _sum(dd_x, a, today) / wsum if wsum else 0
    act = c.execute("SELECT id, name FROM bud_versions WHERE year=? AND status='active'", (year,)).fetchone()
    bud = {r[0]: r[1] for r in c.execute("SELECT period, amount FROM bud_lines WHERE version_id=? AND scope='company'", (act[0],))} if act else {}
    rows, tot_act, tot_fc, tot_bud, tot_ly = [], 0.0, 0.0, 0.0, 0.0
    for m in range(1, 13):
        ms, me = date(year, m, 1), kpi.month_end(date(year, m, 1))
        per = ms.strftime("%Y-%m")
        actual = _sum(dd, ms, min(me, today)) if ms <= today else 0.0
        if me < today or ms > today and year < today.year:
            fc = actual
        else:
            start = max(ms, today + timedelta(days=1))
            rest = kpi.workdays(start, me) if start <= me else 0
            fc = actual + rate * idx[m - 1] * rest
        ly = _sum(dd, _ly(ms), _ly(me))
        b = bud.get(per)
        rows.append({"m": per, "actual": round(actual), "forecast": round(fc), "budget": round(b) if b is not None else None, "ly": round(ly),
                     "vs_budget": round(fc - b) if b is not None else None, "vs_ly": round(fc - ly), "closed": me < today})
        tot_act += actual; tot_fc += fc; tot_ly += ly; tot_bud += b or 0
    rest_wd = kpi.workdays(today + timedelta(days=1), date(year, 12, 31)) + (1 if kpi.is_workday(today) else 0) if year == today.year else (
        kpi.workdays(date(year, 1, 1), date(year, 12, 31)) if year > today.year else 0)
    gy, gamt = LONG_GOAL
    return {"year": year, "basis": S["basis"], "rows": rows, "actual_ytd": round(tot_act), "expected_year": round(tot_fc), "budget_year": round(tot_bud) if bud else None,
            "budget_version": {"id": act[0], "name": act[1]} if act else None, "ly_year": round(tot_ly),
            "left_to_budget": round(max(0, tot_bud - tot_act)) if bud else None,
            "per_workday_needed": round(max(0, tot_bud - tot_act) / rest_wd) if bud and rest_wd else None, "workdays_left": rest_wd,
            "run_rate_per_workday": round(rate), "long_goal": {"year": gy, "amount": gamt},
            "note": "Prognos = utfall hittills + säsongsjusterad takt senaste 90 dagarna × återstående arbetsdagar. Räknas om automatiskt; beslutad budget ändras inte."}


# ------------------------------------------------------------------ versioner
def _log(c, u, vid, action, detail=""):
    c.execute("INSERT INTO bud_log(at,user_id,version_id,action,detail) VALUES(?,?,?,?,?)", (srv.now(), u["id"] if u else None, vid, action, detail[:500]))


def _version(c, vid, full=True):
    r = c.execute("SELECT v.*, ua.username AS approved_by_name, ub.username AS created_by_name FROM bud_versions v "
                  "LEFT JOIN users ua ON ua.id=v.approved_by LEFT JOIN users ub ON ub.id=v.created_by WHERE v.id=?", (vid,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Budgetversionen finns inte")
    v = dict(r)
    v["params"] = json.loads(v["params"] or "{}")
    v.pop("analysis", None)
    v["status_sv"] = STATUS_SV.get(v["status"], v["status"])
    v["scenario_sv"] = SCEN_SV.get(v["scenario"], v["scenario"])
    v["total"] = round(c.execute("SELECT COALESCE(SUM(amount),0) FROM bud_lines WHERE version_id=? AND scope='company'", (vid,)).fetchone()[0])
    if full:
        lines = defaultdict(dict)
        for sc, per, amt in c.execute("SELECT scope, period, amount FROM bud_lines WHERE version_id=? ORDER BY scope, period", (vid,)):
            lines[sc][per] = round(amt)
        v["lines"] = lines
    return v


def api_analyse(h, u):
    with srv.db_lock:
        h.send_json(analyse(srv.db()))


def api_proposals(h, u):
    d = h.body() if h.command == "POST" else {}
    qs = getattr(h, "query", {}) or {}
    if d.get("years"):
        years = [int(y) for y in d["years"]]
    elif d.get("year") or qs.get("year"):
        years = [int(d.get("year") or qs.get("year"))]
    else:
        years = [date.today().year + 1, date.today().year + 2]
    with srv.db_lock:
        c = srv.db()
        out = [proposals(c, y, d.get("amount"), d.get("growth")) for y in years]
    h.send_json({"proposals": out})


def api_save(h, u):
    d = h.body()
    year = int(d.get("year") or 0)
    scen = d.get("scenario") or "realistic"
    if not 2000 < year < 2100:
        raise srv.ApiError(400, "Ange ett år")
    today = date.today()
    with srv.db_lock:
        c = srv.db()
        pr = proposals(c, year, d.get("amount") if scen == "custom" else None, d.get("growth") if scen == "custom" else None)
        sc = next((s for s in pr["scenarios"] if s["scenario"] == scen), None)
        if not sc:
            raise srv.ApiError(400, "Scenariot finns inte")
        shares = _shares(c, today)
        name = srv.txt(d, "name", 120) or f"Budget {year} – {sc['name']}"
        params = {"assumption": sc["assumption"], "growth_pct": sc["growth_pct"], "base_r12": pr["base_r12"], "season_source": pr["season_source"],
                  "shares": shares, "generated": srv.now()}
        vid = c.execute("INSERT INTO bud_versions(name,year,scenario,basis,status,params,analysis,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                        (name, year, scen, pr["basis"], "draft", json.dumps(params, ensure_ascii=False), json.dumps({"season_index": pr["season_index"]}),
                         srv.now(), u["id"])).lastrowid
        for scope, per, amt in _lines_from(sc["months"], shares):
            c.execute("INSERT OR REPLACE INTO bud_lines(version_id,scope,period,amount) VALUES(?,?,?,?)", (vid, scope, per, amt))
        _log(c, u, vid, "skapad", f"{name}: {sc['amount']}")
        c.commit()
        h.send_json(_version(c, vid))


def api_list(h, u):
    with srv.db_lock:
        c = srv.db()
        vs = [_version(c, r[0], False) for r in c.execute("SELECT id FROM bud_versions ORDER BY year DESC, id DESC")]
        log = [dict(r) for r in c.execute("SELECT l.at, l.action, l.detail, l.version_id, us.username FROM bud_log l LEFT JOIN users us ON us.id=l.user_id ORDER BY l.id DESC LIMIT 40")]
    h.send_json({"versions": vs, "log": log, "status_sv": STATUS_SV})


def api_get(h, u, vid):
    with srv.db_lock:
        h.send_json(_version(srv.db(), vid))


def api_update(h, u, vid):
    """Ändra företagets månader (bara utkast). Säljare/grupper/län räknas om med versionens andelar."""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        v = _version(c, vid, False)
        if v["status"] != "draft":
            raise srv.ApiError(400, "Bara utkast kan ändras. Skapa en ny version för att ändra en godkänd eller aktiv budget.")
        if d.get("name"):
            c.execute("UPDATE bud_versions SET name=? WHERE id=?", (srv.txt(d, "name", 120), vid))
        months = d.get("months") or {}
        if months:
            cur = {r[0]: r[1] for r in c.execute("SELECT period, amount FROM bud_lines WHERE version_id=? AND scope='company'", (vid,))}
            for per, amt in months.items():
                per = str(per)[:7]
                if not per.startswith(str(v["year"])):
                    continue
                cur[per] = float(str(amt).replace(" ", "").replace(",", ".") or 0)
            c.execute("DELETE FROM bud_lines WHERE version_id=?", (vid,))
            shares = v["params"].get("shares") or {}
            for scope, per, amt in _lines_from(cur, shares):
                c.execute("INSERT OR REPLACE INTO bud_lines(version_id,scope,period,amount) VALUES(?,?,?,?)", (vid, scope, per, amt))
            _log(c, u, vid, "ändrad", json.dumps(months, ensure_ascii=False))
        c.commit()
        h.send_json(_version(c, vid))


def api_approve(h, u, vid):
    with srv.db_lock:
        c = srv.db()
        v = _version(c, vid, False)
        if v["status"] != "draft":
            raise srv.ApiError(400, "Bara utkast kan godkännas")
        c.execute("UPDATE bud_versions SET status='approved', approved_at=?, approved_by=? WHERE id=?", (srv.now(), u["id"], vid))
        _log(c, u, vid, "godkänd", v["name"])
        c.commit()
        h.send_json(_version(c, vid, False))


def api_activate(h, u, vid):
    d = h.body()
    if not d.get("confirm"):
        raise srv.ApiError(400, "Bekräfta aktiveringen")
    with srv.db_lock:
        c = srv.db()
        v = _version(c, vid, False)
        if v["status"] != "approved":
            raise srv.ApiError(400, "Budgeten måste godkännas innan den kan aktiveras")
        old = c.execute("SELECT id, name FROM bud_versions WHERE year=? AND status='active'", (v["year"],)).fetchall()
        for o in old:
            c.execute("UPDATE bud_versions SET status='archived' WHERE id=?", (o[0],))
            _log(c, u, o[0], "arkiverad", f"ersatt av {v['name']}")
        c.execute("UPDATE bud_versions SET status='active', activated_at=?, activated_by=? WHERE id=?", (srv.now(), u["id"], vid))
        _log(c, u, vid, "aktiverad", v["name"])
        c.commit()
        h.send_json(_version(c, vid, False))


def api_archive(h, u, vid):
    with srv.db_lock:
        c = srv.db()
        v = _version(c, vid, False)
        c.execute("UPDATE bud_versions SET status='archived' WHERE id=?", (vid,))
        _log(c, u, vid, "arkiverad", v["name"])
        c.commit()
        h.send_json(_version(c, vid, False))


def api_export(h, u, vid):
    import xlsxio
    with srv.db_lock:
        c = srv.db()
        v = _version(c, vid)
    pers = [f"{v['year']}-{m:02d}" for m in range(1, 13)]
    head = ["Rad"] + MON + ["Totalt"]

    def rows(prefix):
        out = [head]
        for sc in sorted(k for k in v["lines"] if (k == "company" if prefix == "company" else k.startswith(prefix))):
            vals = [v["lines"][sc].get(p, 0) for p in pers]
            out.append([sc.split(":", 1)[-1] if prefix != "company" else "Hela företaget"] + vals + [sum(vals)])
        return out
    info = [["Fält", "Värde"], ["Namn", v["name"]], ["År", v["year"]], ["Scenario", v["scenario_sv"]], ["Status", v["status_sv"]],
            ["Underlag", "Fakturerad nettoförsäljning exkl. moms" if v["basis"] == "invoiced" else "Orderingång exkl. moms"],
            ["Antaganden", v["params"].get("assumption", "")], ["Säsongsunderlag", v["params"].get("season_source", "")],
            ["Skapad", f"{v['created_at']} {v.get('created_by_name') or ''}"], ["Godkänd", f"{v.get('approved_at') or '–'} {v.get('approved_by_name') or ''}"]]
    data = xlsxio.write_xlsx([("Företaget", rows("company")), ("Per säljare", rows("seller:")), ("Per produktgrupp", rows("group:")),
                              ("Per län", rows("county:")), ("Info", info)])
    h.send_bytes(data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"budget-{v['year']}-{vid}.xlsx")


def api_forecast(h, u):
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        h.send_json(forecast(srv.db(), int(qs["year"]) if qs.get("year") else None))


def api_active(h, u):
    """Aktiv (beslutad) budget, read-only. ?year=Å ger den årets version med rader; utan år listas alla aktiva."""
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        c = srv.db()
        if qs.get("year"):
            r = c.execute("SELECT id FROM bud_versions WHERE status='active' AND year=?", (int(qs["year"]),)).fetchone()
            v = _version(c, r[0], True) if r else None
            out = {"year": int(qs["year"]), "version": None, "lines": {}}
            if v:
                lines = v.pop("lines")
                out.update(version=v, lines={"company": lines.get("company", {})})
            h.send_json(out)
            return
        vs = [_version(c, r[0], False) for r in c.execute("SELECT id FROM bud_versions WHERE status='active' ORDER BY year")]
    h.send_json({"active": vs})


EDIT, VIEW = "budget_admin", ("mgmt_view", "budget_admin")
ROUTES = [
    ("GET", r"/api/budget/analys", api_analyse, VIEW),
    ("GET", r"/api/budget/forslag", api_proposals, VIEW),
    ("POST", r"/api/budget/forslag", api_proposals, VIEW),
    ("GET", r"/api/budget/prognos", api_forecast, VIEW),
    ("GET", r"/api/budget/aktiv", api_active, ("mgmt_view", "budget_admin", "display_admin")),
    ("GET", r"/api/budget/versioner", api_list, VIEW),
    ("POST", r"/api/budget/versioner", api_save, EDIT),
    ("GET", r"/api/budget/versioner/(\d+)", api_get, VIEW),
    ("PUT", r"/api/budget/versioner/(\d+)", api_update, EDIT),
    ("POST", r"/api/budget/versioner/(\d+)/godkann", api_approve, EDIT),
    ("POST", r"/api/budget/versioner/(\d+)/aktivera", api_activate, EDIT),
    ("POST", r"/api/budget/versioner/(\d+)/arkivera", api_archive, EDIT),
    ("GET", r"/api/budget/versioner/(\d+)/export", api_export, VIEW),
]
