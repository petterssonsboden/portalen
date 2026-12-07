"""Tre skärmvyer som ersätter de gamla skyltarna (Mattias 2026-12-07):

  week        Veckans försäljning – orderingång denna vecka per produktgrupp, vikt, och månaden hittills
  orderdepth  Orderdjup           – kommande ordrar per artikel (antal och kg), leveransdag från i dag och framåt
  sellers     Säljare försäljning – i dag / vecka / månad per Vår referens, delat i K (Korder), Ö (övrigt) och T (totalt)

Allt räknas i Python ur lokal data (Fortnox-ordrar som redan är hämtade). Inga AI-anrop, inga skrivningar, inget anrop till Fortnox.
Samma regler som övriga säljsiffror: kpi.lines() (makulerade ordrar, Korder-rader och uteslutna artiklar räknas inte i värdet).
Produktgrupp = lagerkategorin på den lagerartikel som är kopplad till Fortnox-artikeln (sales.groups); saknas koppling: "Okategoriserad".
Vikt räknas bara där artikelns vikt är känd – skärmen visar hur stor del av värdet som har vikt.
"""
from collections import defaultdict
from datetime import date, timedelta


def _d(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def week(c, today=None):
    import kpi
    import sales
    today = today or date.today()
    w0 = today - timedelta(days=today.weekday())
    w1, m0 = w0 + timedelta(days=6), today.replace(day=1)
    grp = sales.groups(c)
    g = defaultdict(float)
    wk = {"value": 0.0, "kg": 0.0, "kg_value": 0.0}
    mo = {"value": 0.0, "kg": 0.0, "kg_value": 0.0}
    for od, dd, doc, cust, art, q, v, kg in kpi.lines(c):
        d = _d(od)
        if not d:
            continue
        for lo, hi, acc in ((w0, w1, wk), (m0, today, mo)):
            if lo <= d <= hi:
                acc["value"] += v
                if kg is not None:
                    acc["kg"] += kg
                    acc["kg_value"] += v
        if w0 <= d <= w1:
            g[grp.get(art) or "Okategoriserad"] += v
    cov = lambda a: round(a["kg_value"] / a["value"] * 100) if a["value"] else 0
    return {"from": w0.isoformat(), "to": w1.isoformat(), "week": w0.isocalendar()[1],
            "groups": [{"name": k, "value": round(v)} for k, v in sorted(g.items(), key=lambda x: -x[1])],
            "total": round(wk["value"]), "kg": round(wk["kg"]), "kg_coverage": cov(wk),
            "month": {"value": round(mo["value"]), "kg": round(mo["kg"]), "kg_coverage": cov(mo), "from": m0.isoformat()}}


def orderdepth(c, today=None, limit=24):
    """Kommande ordrar per artikel: leveransdag (utleverans från fabriken) från i dag och framåt, ej makulerade."""
    import kpi
    today = today or date.today()
    try:
        import insikter
        skip = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        skip = set()
    wts = kpi._weights(c)
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    rows, last, docs = {}, today, set()
    for r in c.execute("SELECT o.doc, o.delivery_date d, r.article_number a, r.description t, r.unit u, COALESCE(r.ordered,0) q FROM fx_order_rows r "
                       "JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND o.delivery_date>=? AND r.article_number<>''", (today.isoformat(),)):
        if r["a"] in skip or not r["q"] or r["q"] <= 0:
            continue
        x = rows.setdefault(r["a"], {"article": r["a"], "name": names.get(r["a"]) or r["t"] or r["a"], "unit": r["u"] or "", "qty": 0.0, "kg": None})
        x["qty"] += r["q"]
        if r["a"] in wts:
            x["kg"] = (x["kg"] or 0.0) + r["q"] * wts[r["a"]]
        docs.add(r["doc"])
        d = _d(r["d"])
        if d and d > last:
            last = d
    out = sorted(rows.values(), key=lambda x: (-(x["kg"] if x["kg"] is not None else -1), -x["qty"]))
    for x in out:
        x["qty"] = round(x["qty"], 1)
        x["kg"] = None if x["kg"] is None else round(x["kg"], 1)
    return {"from": today.isoformat(), "to": last.isoformat(), "orders": len(docs), "articles": len(out),
            "kg": round(sum(x["kg"] or 0 for x in out)), "no_weight": sum(1 for x in out if x["kg"] is None),
            "rows": out[:limit], "more": max(0, len(out) - limit)}


def sellers(c, today=None):
    """Orderingång per Vår referens: i dag, veckan och månaden, delat i K (order med artikeln Korder) och Ö (övriga).
    Ordervärde = orderns total i Fortnox. Systemreferenser (B2B) och Mattias visas som egna rader, märkta, och räknas inte som säljare."""
    import crm
    today = today or date.today()
    w0, m0 = today - timedelta(days=today.weekday()), today.replace(day=1)
    lo = min(w0, m0).isoformat()
    rmap, sysr = crm.ref_map(c), crm.system_refs()
    try:
        import insikter
        marks = list(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        marks = []
    kdocs = set()
    if marks:
        kdocs = {r[0] for r in c.execute("SELECT DISTINCT r.doc FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.order_date>=? AND r.article_number IN (%s)"
                                         % ",".join("?" * len(marks)), (lo, *marks))}
    blank = lambda: {p: {"k": 0.0, "o": 0.0} for p in ("today", "week", "month")}
    per, system = defaultdict(blank), set()
    for r in c.execute("SELECT doc, order_date, TRIM(COALESCE(our_ref,'')) ref, total FROM fx_orders WHERE cancelled=0 AND order_date>=?", (lo,)):
        d = _d(r["order_date"])
        if not d or d > today:
            continue
        ref = r["ref"] or "(ingen referens)"
        if r["ref"] and crm.is_system_ref(ref, sysr):
            name = "B2B" if crm._norm(ref) == crm._norm("B2B") else ref
            system.add(name)
        else:
            name = rmap.get(crm._norm(ref), ref)
        k = "k" if r["doc"] in kdocs else "o"
        v = r["total"] or 0
        if d == today:
            per[name]["today"][k] += v
        if d >= w0:
            per[name]["week"][k] += v
        if d >= m0:
            per[name]["month"][k] += v
    rows = []
    for name, x in per.items():
        row = {"seller": name, "system": name in system or name == "(ingen referens)"}
        for p in ("today", "week", "month"):
            row[p] = {"k": round(x[p]["k"]), "o": round(x[p]["o"]), "t": round(x[p]["k"] + x[p]["o"])}
        rows.append(row)
    rows.sort(key=lambda r: (r["system"], -r["month"]["t"]))
    tot = {p: {k: sum(r[p][k] for r in rows) for k in ("k", "o", "t")} for p in ("today", "week", "month")}
    return {"today": today.isoformat(), "rows": rows[:12], "total": tot}
