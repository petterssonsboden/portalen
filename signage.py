"""Tre skärmvyer som ersätter de gamla skyltarna (Mattias 2026-12-07):

  week        Veckans försäljning – allt som är sålt med leveransdag i veckan (även olevererat) per produktgrupp, vikt, och månaden
  orderdepth  Orderdjup           – kommande ordrar per artikel (antal och kg), leveransdag från i dag och framåt
  sellers     Säljare försäljning – i dag / vecka / månad per Vår referens, delat i K (Korder), Ö (övrigt) och T (totalt)

Allt räknas i Python ur lokal data (Fortnox-ordrar som redan är hämtade). Inga AI-anrop, inga skrivningar, inget anrop till Fortnox.
Samma regler som övriga säljsiffror: kpi.lines() (makulerade ordrar, Korder-rader och uteslutna artiklar räknas inte i värdet).
Produktgrupp = CATEGORY på artikeln i Fortnox (product_groups); finns ingen sådan alls används lagerkategorin (sales.groups).
Vikt räknas bara där artikelns vikt är känd – skärmen visar hur stor del av värdet som har vikt.
"""
from collections import defaultdict
from datetime import date, timedelta


def _d(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


CAT_RE = None


def product_groups(c):
    """Artikel -> produktgrupp ur Fortnox-artikeln (Mattias 2026-12-07): på artikelkortet står t.ex. CATEGORY=KORV:PARISAREKP.
    Gruppen är delen före kolon (KORV), delen efter är undergruppen. Texten letas upp i hela artikelkortet (fx_articles.detail,
    hämtas vid Fortnox-hämtningen) och i artikellistans uppgifter – vilket fält den står i spelar ingen roll.
    Returnerar ({artikel: grupp}, beskrivning av källan eller None om ingen artikel har CATEGORY)."""
    import json
    import re
    global CAT_RE
    # Anteckningen har en nyckel per rad (CATEGORY=…, PACK_SIZE=…, VIP=…). Värdet läses bara på samma rad: en tom CATEGORY= får inte
    # sluka nästa rad (2026-12-08: skärmen visade grupperna "\NPACK_SIZE=\NVIP=TRUE" och "\NVIP=TRUE").
    CAT_RE = CAT_RE or re.compile(r"CATEGORY[ \t]*=[ \t]*([^:;,\s\"\\=]+)(?::([^;,\s\"\\]+))?", re.I)
    out, total, fetched = {}, 0, 0
    try:
        has_detail = "detail" in {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
        rows = c.execute("SELECT article_number, raw, %s FROM fx_articles" % ("detail" if has_detail else "NULL")).fetchall()
    except Exception:
        return {}, None
    for nr, raw, det in rows:
        total += 1
        fetched += 1 if det else 0
        for src in (det, raw):
            m = CAT_RE.search(note_text(src)) if src else None
            if m:
                out[nr] = m.group(1).strip().upper()
                break
    if not out:
        return {}, None
    return out, f"CATEGORY på artikeln i Fortnox ({len(out)} av {total} artiklar)"


def groups_status(c):
    """Hur långt hämtningen av artikelkort har kommit – visas på skärmen så länge den inte är klar."""
    try:
        n, d = c.execute("SELECT COUNT(*), SUM(detail IS NOT NULL) FROM fx_articles WHERE active=1").fetchone()
        return {"articles": n or 0, "fetched": d or 0}
    except Exception:
        return None


def week(c, today=None):
    import kpi
    import sales
    today = today or date.today()
    w0 = today - timedelta(days=today.weekday())
    w1, m0 = w0 + timedelta(days=6), today.replace(day=1)
    m1 = (m0.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)   # månadens sista dag
    grp, field = product_groups(c)
    if not field:
        grp = sales.groups(c)   # reserv: lagerkategorin på den kopplade lagerartikeln
    g = defaultdict(float)
    wk = {"value": 0.0, "kg": 0.0, "kg_value": 0.0}
    mo = {"value": 0.0, "kg": 0.0, "kg_value": 0.0}
    for od, dd, doc, cust, art, q, v, kg in kpi.lines(c):
        d = _d(dd) or _d(od)   # leveransdag: allt som är sålt för veckan/månaden räknas, även det som inte är levererat än
        if not d:
            continue
        for lo, hi, acc in ((w0, w1, wk), (m0, m1, mo)):
            if lo <= d <= hi:
                acc["value"] += v
                if kg is not None:
                    acc["kg"] += kg
                    acc["kg_value"] += v
        if w0 <= d <= w1:
            g[grp.get(art) or ("OKATEGORISERAD" if field else "Okategoriserad")] += v
    pk = packed(c, m0, m1)
    cov = lambda a: round(a["kg_value"] / a["value"] * 100) if a["value"] else 0
    return {"from": w0.isoformat(), "to": w1.isoformat(), "week": w0.isocalendar()[1], "group_field": field, "group_status": groups_status(c),
            "groups": [{"name": k, "value": round(v)} for k, v in sorted(g.items(), key=lambda x: -x[1])],
            "total": round(wk["value"]), "kg": round(wk["kg"]), "kg_coverage": cov(wk),
            "month": {"value": round(mo["value"]), "kg": round(mo["kg"]), "kg_coverage": cov(mo), "from": m0.isoformat(), "to": m1.isoformat(), **pk}}


def packed(c, lo, hi):
    """Beställd och packad vikt ur orderraderna (Mattias 2026-12-07: "finns i ordern"): beställt antal och levererat antal × artikelns vikt.
    Packad vikt och viktskillnad räknas bara på ordrar som är klara (inte Ej klar, rader hämtade) – innan dess är inget packat.
    Viktskillnad = packad minus beställd vikt på de klara ordrarna. Ordrar med leveransdag lo–hi, ej makulerade."""
    import kpi
    try:
        import insikter
        skip = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        skip = set()
    out = {"ordered_kg": 0.0, "packed_kg": 0.0, "diff_kg": 0.0, "packed_orders": 0}
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")} | {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
        if not {"not_completed", "rows_fetched", "delivered", "ordered"} <= cols:
            return {k: None for k in out}
        wts, docs = kpi._weights(c), set()
        for r in c.execute("SELECT o.doc, o.not_completed nc, o.rows_fetched rf, r.article_number a, COALESCE(r.ordered,0) q, COALESCE(r.delivered,0) dq FROM fx_order_rows r "
                           "JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND COALESCE(NULLIF(o.delivery_date,''), o.order_date)>=? AND COALESCE(NULLIF(o.delivery_date,''), o.order_date)<=? "
                           "AND r.article_number<>''", (lo.isoformat(), hi.isoformat())):
            w = wts.get(r["a"])
            if w is None or r["a"] in skip:
                continue
            out["ordered_kg"] += r["q"] * w
            if r["rf"] and not r["nc"]:
                out["packed_kg"] += r["dq"] * w
                out["diff_kg"] += (r["dq"] - r["q"]) * w
                docs.add(r["doc"])
        out["packed_orders"] = len(docs)
    except Exception:
        return {k: None for k in out}
    return {k: round(v) for k, v in out.items()}


def orderdepth(c, today=None, limit=24):
    """Allt som ligger på order och inte är levererat, per artikel (Mattias 2026-12-07): alla ordrar som inte är makulerade och
    inte klara för fakturering (Ej klar/hänglåset kvar), oavsett leveransdag – även gårdagens. Fakturerade ordrar räknas aldrig.
    Saknas uppgiften om Ej klar (äldre data) visas i stället ordrar med leveransdag från i dag."""
    import kpi
    today = today or date.today()
    try:
        import insikter
        skip = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        skip = set()
    wts = kpi._weights(c)
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    rows, first, last, docs = {}, None, None, set()
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
    except Exception:
        cols = set()
    if {"not_completed", "rows_fetched"} <= cols:
        cond, args = "NOT (o.rows_fetched=1 AND o.not_completed=0)" + (" AND COALESCE(o.invoice_ref,'') IN ('','0')" if "invoice_ref" in cols else ""), ()
    else:
        cond, args = "o.delivery_date>=?", (today.isoformat(),)
    for r in c.execute("SELECT o.doc, o.delivery_date d, r.article_number a, r.description t, r.unit u, COALESCE(r.ordered,0) q FROM fx_order_rows r "
                       "JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND " + cond + " AND r.article_number<>''", args):
        if r["a"] in skip or not r["q"] or r["q"] <= 0:
            continue
        x = rows.setdefault(r["a"], {"article": r["a"], "name": names.get(r["a"]) or r["t"] or r["a"], "unit": r["u"] or "", "qty": 0.0, "kg": None})
        x["qty"] += r["q"]
        if r["a"] in wts:
            x["kg"] = (x["kg"] or 0.0) + r["q"] * wts[r["a"]]
        docs.add(r["doc"])
        d = _d(r["d"])
        if d:
            first, last = min(first or d, d), max(last or d, d)
    out = sorted(rows.values(), key=lambda x: (-(x["kg"] if x["kg"] is not None else -1), -x["qty"]))
    flags = article_flags(c)
    for x in out:
        f = flags.get(x["article"]) or {}
        x["vip"] = bool(f.get("vip"))
        x["crates"] = round(x["qty"] / f["pack"], 1) if f.get("pack") and x["unit"].strip().lower() not in ("kg", "kilo") else None
        x["qty"] = round(x["qty"], 1)
        x["kg"] = None if x["kg"] is None else round(x["kg"], 1)
    return {"from": (first or today).isoformat(), "to": (last or today).isoformat(), "orders": len(docs), "articles": len(out),
            "kg": round(sum(x["kg"] or 0 for x in out)), "no_weight": sum(1 for x in out if x["kg"] is None),
            "rows": out[:limit], "more": max(0, len(out) - limit)}


def note_text(src):
    """All text ur ett sparat artikel- eller kundkort, med riktiga radbrytningar. Kortet ligger som JSON: då läses alla
    textvärden ut (anteckningar har en nyckel per rad). Går det inte att tolka används texten som den står."""
    import json
    if not src:
        return ""
    try:
        d, out = json.loads(src), []

        def walk(v):
            if isinstance(v, str):
                out.append(v)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(d)
        return "\n".join(out).replace("\r", "\n")
    except (ValueError, TypeError):
        return str(src).replace("\\r", "\n").replace("\\n", "\n").replace("\\t", " ")


def article_flags(c):
    """Uppgifter som står som NYCKEL=värde på artikelkortet i Fortnox (Mattias 2026-12-07): VIP=true = viktig vara att hålla koll på,
    PACK_SIZE=18 = antal per back. Letas upp i hela artikelkortet (detail) och i artikellistans uppgifter, som CATEGORY.
    Returnerar {artikel: {"vip": bool, "pack": tal|None}} för artiklar som har någon av uppgifterna."""
    import re
    # Artikelkortet ligger sparat som JSON: radbrytningar i anteckningen står som \\n och \\r\\n. De görs om till riktiga
    # radbrytningar först – annars hittas bara nycklar som står först i anteckningen (fel upptäckt 2026-12-07).
    vip_re = re.compile(r"(?<![A-Za-z0-9_])VIP\s*=\s*(true|false|ja|nej|yes|no|1|0)(?![A-Za-z0-9_])", re.I)
    pack_re = re.compile(r"(?<![A-Za-z0-9_])PACK_SIZE\s*=\s*(\d+(?:[.,]\d+)?)", re.I)
    out = {}
    try:
        has_detail = "detail" in {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
        rows = c.execute("SELECT article_number, raw, %s FROM fx_articles" % ("detail" if has_detail else "NULL")).fetchall()
    except Exception:
        return out
    for nr, raw, det in rows:
        vip = pack = None
        for src in (det, raw):
            if not src:
                continue
            src = note_text(src)
            if vip is None:
                m = vip_re.search(src)
                vip = None if not m else m.group(1).lower() in ("true", "ja", "yes", "1")
            if pack is None:
                m = pack_re.search(src)
                pack = float(m.group(1).replace(",", ".")) if m else None
        if vip is not None or pack:
            out[nr] = {"vip": bool(vip), "pack": pack or None}
    return out


def vip(c, today=None, limit=34):
    """Viktiga varor (Mattias 2026-12-07, samma uppställning som skärmen i gamla B2B-portalen): artiklar med VIP=true på
    artikelkortet, per leveransdag: antal och vikt. Med är allt som ligger på order och inte är klart – samma regel som
    orderdjupet: ej makulerat, ej klart för fakturering, ej fakturerat, oavsett leveransdag (även försenat). Saknas uppgiften
    om Ej klar visas ordrar med leveransdag från i dag. Backar = antal / PACK_SIZE när enheten inte är kg."""
    import kpi
    today = today or date.today()
    flags = article_flags(c)
    vips = {a for a, f in flags.items() if f["vip"]}
    out = {"today": today.isoformat(), "vip_articles": len(vips), "days": [], "rows": 0, "more": 0, "kg": 0, "no_weight": 0}
    if not vips:
        return out
    wts = kpi._weights(c)
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
    except Exception:
        cols = set()
    if {"not_completed", "rows_fetched"} <= cols:
        cond, args = "NOT (o.rows_fetched=1 AND o.not_completed=0)" + (" AND COALESCE(o.invoice_ref,'') IN ('','0')" if "invoice_ref" in cols else ""), ()
    else:
        cond, args = "COALESCE(NULLIF(o.delivery_date,''), o.order_date)>=?", (today.isoformat(),)
    days = {}
    for r in c.execute("SELECT COALESCE(NULLIF(o.delivery_date,''), o.order_date) d, r.article_number a, r.description t, r.unit u, COALESCE(r.ordered,0) q FROM fx_order_rows r "
                       "JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND " + cond + " AND r.article_number<>''", args):
        if r["a"] not in vips or not r["q"] or r["q"] <= 0:
            continue
        x = days.setdefault((r["d"] or "")[:10], {}).setdefault(r["a"], {"article": r["a"], "name": names.get(r["a"]) or r["t"] or r["a"], "unit": r["u"] or "", "qty": 0.0})
        x["qty"] += r["q"]
    n = 0
    for d in sorted(days):
        rows = []
        for a, x in days[d].items():
            w, pack = wts.get(a), flags[a]["pack"]
            x["kg"] = None if w is None else round(x["qty"] * w, 2)
            x["crates"] = round(x["qty"] / pack, 1) if pack and x["unit"].strip().lower() not in ("kg", "kilo") else None
            x["qty"] = round(x["qty"], 2)
            out["kg"] += x["kg"] or 0
            out["no_weight"] += 1 if x["kg"] is None else 0
            rows.append(x)
        rows.sort(key=lambda x: (-(x["kg"] if x["kg"] is not None else -1), -x["qty"], x["name"]))
        keep = rows[:max(0, limit - n)]
        out["more"] += len(rows) - len(keep)
        n += len(keep)
        if keep:
            out["days"].append({"date": d, "late": bool(d) and d < today.isoformat(), "rows": keep})
    out["rows"], out["kg"] = n, round(out["kg"])
    return out


def doc_values(c, docs):
    """{order: ordervärde exkl. moms och utan emballage/frakt} – regeln för HELA systemet (Mattias 2026-12-07:
    "det ska alltid vara utan emballage och moms när vi räknar på något").
    Värdet är summan av orderns rader, utom uteslutna artiklar enligt säljreglerna (emballage, frakt m.m. – insikter.excluder och
    exclude_words) och Korder-raden. Radens belopp är Fortnox radsumma, annars antal × pris. Är ordern lagd med priser inkl. moms
    (VATIncluded) räknas momsen av med orderns egen kvot Net/Total. Har ordern inga rader med pris hämtade än används orderns
    nettobelopp (Net); finns inte det heller återstår bara orderns total, som då är inkl. moms."""
    docs = [d for d in dict.fromkeys(docs) if d]
    out = {}
    if not docs:
        return out
    try:
        import insikter
        rules = insikter.get_rules()
        exc = insikter.excluder(rules)
        words = [w.lower() for w in rules.get("exclude_words", insikter.DEFAULT_RULES["exclude_words"]) if w]
    except Exception:
        exc, words = (lambda a: False), ["emballage"]
    try:
        import insikter
        marks = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        marks = set()
    try:
        ocols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
        rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
    except Exception:
        return out
    sums, priced, meta = defaultdict(float), set(), {}
    qty = "COALESCE(NULLIF(delivered,0), ordered, 0)" if "delivered" in rcols else "COALESCE(ordered,0)"
    for k in range(0, len(docs), 500):
        part = docs[k:k + 500]
        marksq = ",".join("?" * len(part))
        if {"price", "total"} <= rcols:
            for r in c.execute(f"SELECT doc, article_number a, description t, {qty} q, price, total FROM fx_order_rows WHERE doc IN ({marksq})", part):
                if r["price"] is None and r["total"] is None:
                    continue
                priced.add(r["doc"])
                a, t = r["a"] or "", (r["t"] or "").lower()
                if not a or a in marks or exc(a) or any(w in t for w in words):
                    continue
                sums[r["doc"]] += r["total"] if r["total"] else (r["q"] or 0) * (r["price"] or 0)
        raw = "json_extract(raw,'$.Net'), json_extract(raw,'$.Total'), json_extract(raw,'$.VATIncluded')" if "raw" in ocols else "NULL, NULL, NULL"
        try:
            for r in c.execute(f"SELECT doc, total, {raw} FROM fx_orders WHERE doc IN ({marksq})", part):
                meta[r[0]] = (r[1], r[2], r[3], r[4])
        except Exception:   # trasig JSON i någon order – räkna utan momsuppgiften
            for r in c.execute(f"SELECT doc, total FROM fx_orders WHERE doc IN ({marksq})", part):
                meta[r[0]] = (r[1], None, None, None)
    num = lambda x: float(x) if isinstance(x, (int, float)) or (isinstance(x, str) and x.replace(".", "", 1).replace("-", "", 1).isdigit()) else None
    for d in docs:
        total, net, tot, vati = meta.get(d, (None, None, None, None))
        net, tot = num(net), num(tot)
        if d in priced:
            v = sums.get(d, 0.0)
            if vati in (1, True, "true") and net and tot:
                v *= net / tot
        else:
            v = net if net is not None else (total or 0)
        out[d] = v
    return out


def order_values(c, lo):
    """Funktion doc -> ordervärde (se doc_values) för alla ordrar lagda från och med lo."""
    los = lo if isinstance(lo, str) else lo.isoformat()
    vals = doc_values(c, [r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE order_date>=?", (los,))])
    return lambda doc, total=None, raw=None: vals.get(doc, 0.0)


def sellers(c, today=None):
    """Orderingång per Vår referens: i dag, veckan och månaden, delat i K (kampanjorder = order med raden KORDER) och Ö (övriga: defektering m.m.).
    Ordervärde exkl. moms och utan emballage/frakt – se doc_values. Systemreferenser (B2B) och Mattias visas som egna rader, märkta, och räknas inte som säljare."""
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
    val = order_values(c, lo)
    has_raw = "raw" in {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
    for r in c.execute("SELECT doc, order_date, TRIM(COALESCE(our_ref,'')) ref, total, %s raw FROM fx_orders WHERE cancelled=0 AND order_date>=?" % ("raw" if has_raw else "NULL"), (lo,)):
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
        v = val(r["doc"], r["total"], r["raw"])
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
