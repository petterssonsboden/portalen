"""Försäljningsanalys för fria frågor (MCP-verktyget forsaljningsanalys, Mattias 2026-12-08).

En funktion med filter, uppdelning och jämförelse. Samma beräkningsgrund i båda perioderna:
- "fakturerat" (standard): kund- och kreditfakturor från Fortnox (sales._load). Krediteringar ingår med minus.
- "order": orderrader per leveransdag (kpi.lines), makulerade ordrar räknas inte.
Alltid exkl. moms och utan emballage, frakt, kundersättningar och korder-raden (samma regler som säljinsikterna).
Öppna ordrar (inte fakturerade) redovisas separat. Lagersaldot används inte.

Produktgrupp = CATEGORY på artikelkortet i Fortnox (t.ex. KORV:PRINSKORVKP – grupp KORV, undergrupp PRINSKORVKP).
Julartiklar = artiklar med JUL som grupp eller undergrupp (SÄSONG:JUL, KORV:JUL).
Bara läsning.
"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

srv = None
SPLITS = ("total", "artikel", "kund", "kedja", "saljare", "vecka", "manad", "dag", "produktgrupp", "region")
CAT_RE = re.compile(r"CATEGORY[ \t]*=[ \t]*([^:;,\s\"\\=]+)(?::([^;,\s\"\\]+))?", re.I)


def _d(v, name):
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        raise ValueError(f"{name} ska vara ett datum ÅÅÅÅ-MM-DD")


def _ly(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def _week(s):
    m = re.fullmatch(r"\s*(\d{4})\s*-?\s*[Vv]?(\d{1,2})\s*", str(s or ""))
    if not m:
        raise ValueError("Vecka anges som ÅÅÅÅ-VV, t.ex. 2026-50")
    return date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)


def periods(a, today):
    """(från, till, jämför_från, jämför_till, beskrivning). Hela veckor: samma veckonummer föregående år."""
    if a.get("vecka_fran"):
        w1 = _week(a["vecka_fran"])
        w2 = _week(a.get("vecka_till") or a["vecka_fran"])
        f, t = w1, w2 + timedelta(days=6)
        y1, n1, _ = w1.isocalendar()
        y2, n2, _ = w2.isocalendar()
        try:
            cf, ct = date.fromisocalendar(y1 - 1, n1, 1), date.fromisocalendar(y2 - 1, n2, 7)
        except ValueError:
            cf, ct = _ly(f), _ly(t)
        how = f"hela veckor {y1}-V{n1:02d}–{y2}-V{n2:02d} mot samma veckonummer {y1 - 1}"
    else:
        t = _d(a["till"], "till") if a.get("till") else today
        f = _d(a["fran"], "fran") if a.get("fran") else t.replace(day=1)
        cf, ct = _ly(f), _ly(t)
        how = "samma datum föregående år"
    if f > t:
        raise ValueError("Från-datum ligger efter till-datum")
    j = str(a.get("jamfor") or "fjol").lower()
    if j == "budget":   # budgeten jämförs separat; ingen fjolårsperiod
        cf = ct = None
        how = "budget"
    elif j in ("ingen", "nej", "none"):
        cf = ct = None
        how = "ingen jämförelse"
    elif j == "period":
        cf, ct = _d(a.get("jamfor_fran"), "jamfor_fran"), _d(a.get("jamfor_till"), "jamfor_till")
        how = "vald jämförelseperiod"
    return f, t, cf, ct, how


def categories(c):
    """{artikel: (grupp, undergrupp)} ur CATEGORY på artikelkortet."""
    import signage
    out = {}
    for nr, raw, det in c.execute("SELECT article_number, raw, detail FROM fx_articles"):
        for src in (det, raw):
            m = CAT_RE.search(signage.note_text(src)) if src else None
            if m:
                out[nr] = (m.group(1).strip().upper(), (m.group(2) or "").strip().upper())
                break
    return out


def _excl(c):
    import insikter
    rules = insikter.get_rules()
    exc = insikter.excluder(rules)
    words = [w.lower() for w in rules.get("exclude_words", insikter.DEFAULT_RULES["exclude_words"]) if w]
    km = insikter._mark_articles(c, "korder", "korder")
    comp = {x["doc"] for x in insikter.comp_data(c)}
    return lambda art, desc="", doc=None: (not art or art in km or exc(art) or any(w in (desc or "").lower() for w in words) or (doc in comp))


def lines(c, basis):
    """[(datum, kund, artikel, antal, belopp, doc)] enligt vald grund – samma uteslutningar i båda."""
    ex = _excl(c)
    desc = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    if basis == "order":
        import kpi
        return [(dd, str(cn), art, q, v, doc) for od, dd, doc, cn, art, q, v, kg in kpi.lines(c)]
    import sales
    _, rows = sales._load(c)
    return [(d, str(cn), art, q, v, doc) for d, cn, art, q, v, acc, doc in rows if not ex(art, desc.get(art, ""), doc)]


def coverage(c, basis):
    if basis == "order":
        r = c.execute("SELECT MIN(order_date), MAX(order_date) FROM fx_orders WHERE cancelled=0").fetchone()
    else:
        r = c.execute("SELECT MIN(invoice_date), MAX(invoice_date) FROM fx_cinvoices WHERE cancelled=0 AND invoice_date<>''").fetchone()
    return (r[0], r[1]) if r else (None, None)


def analyse(c, a, names_ok=True, today=None):
    today = today or date.today()
    basis = "order" if str(a.get("grund") or "").lower().startswith("order") else "fakturerat"
    f, t, cf, ct, how = periods(a, today)
    split = str(a.get("uppdelning") or "total").lower()
    if split not in SPLITS:
        raise ValueError("uppdelning ska vara en av: " + ", ".join(SPLITS))
    if split == "kund" and not names_ok:
        raise ValueError("Uppdelning per kund kräver behörighet att se kunder i Portalen (Sälj eller Fortnox-kunder).")
    arts = {r[0]: {"name": r[1] or "", "unit": (r[2] or "").lower()} for r in c.execute("SELECT article_number, description, unit FROM fx_articles")}
    import kpi
    w = kpi._weights(c)
    cats = categories(c)
    cust = {r[0]: {"name": r[1] or "", "chain": (r[2] or "").strip() or "(utan prislista)", "zip": r[3] or r[4] or ""}
            for r in c.execute("SELECT customer_number, name, price_list, delivery_zip, zip FROM fx_customers")}
    region = {}
    import crm as _crm
    try:
        manual = {r[0]: r[1] for r in c.execute("SELECT customer_number, county FROM crm_class WHERE COALESCE(county,'')<>''")}
    except Exception:
        manual = {}
    for cn_, x_ in cust.items():   # län: manuellt satt i kundregistret, annars ungefärligt ur postnumret
        region[cn_] = manual.get(cn_) or _crm.county_from_zip(x_["zip"]) or "(okänt län)"
    import insikter, crm
    sysr = crm.system_refs()   # B2B och Mattias räknas aldrig som säljare
    own = {cn: s for cn, s in insikter._owners(c, today).items() if not crm.is_system_ref(s, sysr)}

    # ---- filter
    sel_arts, notes = None, []
    nrs = [x.strip() for x in str(a.get("artikel") or "").replace(";", ",").split(",") if x.strip()]
    if nrs:
        sel_arts = set(nrs)
    q = str(a.get("artikelnamn") or "").strip().lower()
    if q:
        words = q.split()
        hit = {nr for nr, x in arts.items() if all(wd in x["name"].lower() for wd in words)}
        sel_arts = hit if sel_arts is None else sel_arts & hit
    g = str(a.get("produktgrupp") or "").strip().upper()
    if g:
        hit = {nr for nr, (m, s) in cats.items() if g in (m, s) or g == f"{m}:{s}"}
        sel_arts = hit if sel_arts is None else sel_arts & hit
    camp = None
    if a.get("kampanj"):
        kv = str(a["kampanj"]).strip()
        r = c.execute("SELECT * FROM camp WHERE id=?", (int(kv),)).fetchone() if kv.isdigit() else None
        if not r:
            raise ValueError("Kampanjen finns inte – ange kampanjens id (se kampanjvecka eller Portalens kampanjregister)")
        camp = dict(r)
        hit = {x[0] for x in c.execute("SELECT article_number FROM camp_rows WHERE camp_id=?", (camp["id"],))}
        sel_arts = hit if sel_arts is None else sel_arts & hit
        if not a.get("kedja"):
            a = {**a, "kedja": camp["price_list"]}
        notes.append(f"Kampanj {camp['name']} ({camp['price_list']}, {camp['date_from']}–{camp['date_to']}, {camp['status']}): kampanjartiklarna hos kunder på prislistan {camp['price_list']}. "
                     "Försäljningen gäller alla priser, inte bara kampanjordrar – kampanjordrarna med raden KORDER visas av verktyget kampanjvecka.")
    chain = str(a.get("kedja") or "").strip().lower()
    kund = str(a.get("kund") or "").strip().lower()
    if kund and not names_ok and not kund.isdigit():
        raise ValueError("Sökning på kundnamn kräver behörighet att se kunder i Portalen")
    sel_c = None
    if kund:
        sel_c = {cn for cn, x in cust.items() if kund == cn.lower() or (names_ok and all(wd in x["name"].lower() for wd in kund.split()))}
    seller = str(a.get("saljare") or "").strip().lower()

    def keep_c(cn):
        if sel_c is not None and cn not in sel_c:
            return False
        if chain and cust.get(cn, {}).get("chain", "").lower() != chain:
            return False
        if seller and seller not in (own.get(cn) or "").lower():
            return False
        return True

    # ---- summering
    def key_of(d, cn, art):
        if split == "total":
            return "total"
        if split == "artikel":
            return art
        if split == "kund":
            return cn
        if split == "kedja":
            return cust.get(cn, {}).get("chain", "(okänd kund)")
        if split == "saljare":
            return own.get(cn) or "(saknar säljare)"
        if split == "region":
            return region.get(cn, "(okänd kund)")
        if split == "produktgrupp":
            m, s = cats.get(art, ("(utan produktgrupp)", ""))
            return f"{m}:{s}" if s else m
        dd = date.fromisoformat(d[:10])
        if split == "vecka":
            y, n, _ = dd.isocalendar()
            return f"V{n:02d}"   # veckonummer – jämförelseperioden läggs på samma veckonummer
        if split == "manad":
            return dd.strftime("%m")
        return dd.strftime("%m-%d")

    agg = defaultdict(lambda: [[0.0, 0.0, 0.0, 0.0, set()], [0.0, 0.0, 0.0, 0.0, set()]])   # kr, antal, kg, kr med kg, kunder
    explain = bool(a.get("forklaring")) and cf is not None
    ex = {k: defaultdict(lambda: [0.0, 0.0]) for k in ("kund", "kedja", "artikel")} if explain else None
    matched = set()
    F, T = f.isoformat(), t.isoformat()
    CF, CT = (cf.isoformat(), ct.isoformat()) if cf else (None, None)
    no_kg = 0.0
    all_tot = [0.0, 0.0]   # bolagets försäljning i samma period och kundurval, utan artikelfilter
    for d, cn, art, qn, v, doc in lines(c, basis):
        if not d:
            continue
        k = 0 if F <= d[:10] <= T else 1 if CF and CF <= d[:10] <= CT else None
        if k is None or not keep_c(cn):
            continue
        all_tot[k] += v
        if sel_arts is not None and art not in sel_arts:
            continue
        matched.add(art)
        if explain:
            ex["kund"][cn][k] += v
            ex["kedja"][cust.get(cn, {}).get("chain", "(okänd kund)")][k] += v
            ex["artikel"][art][k] += v
        x = agg[key_of(d, cn, art)][k]
        x[0] += v
        x[1] += qn
        kg = qn * w[art] if art in w and w[art] > 0 else None
        if kg is not None:
            x[2] += kg
            x[3] += v
        elif k == 0:
            no_kg += v
        x[4].add(cn)

    def fmt(keyv, cur, prev):
        r = {"nyckel": keyv}
        if split == "artikel":
            r["benamning"] = arts.get(keyv, {}).get("name", "")
            m, s = cats.get(keyv, ("", ""))
            r["produktgrupp"] = f"{m}:{s}" if s else m
        elif split == "kund":
            r["butik"] = cust.get(keyv, {}).get("name", "")
            r["kedja"] = cust.get(keyv, {}).get("chain", "")
        r.update({"kr": round(cur[0]), "antal": round(cur[1], 1), "kg": round(cur[2], 1) if cur[2] else None,
                  "kr_per_kg": round(cur[3] / cur[2], 2) if cur[2] >= 0.5 else None, "kunder": len(cur[4])})
        if cf:
            r.update({"jmf_kr": round(prev[0]), "jmf_kg": round(prev[2], 1) if prev[2] else None, "jmf_kr_per_kg": round(prev[3] / prev[2], 2) if prev[2] >= 0.5 else None,
                      "forandring_kr": round(cur[0] - prev[0]), "forandring_kg": round(cur[2] - prev[2], 1) if (cur[2] or prev[2]) else None,
                      "forandring_pct": round((cur[0] - prev[0]) / prev[0] * 100, 1) if prev[0] else None,
                      "jmf_kunder": len(prev[4])})
        return r

    rows = [fmt(k, v[0], v[1]) for k, v in agg.items()]
    if split == "kund" and a.get("endast_tappade"):
        rows = [r for r in rows if r.get("jmf_kr", 0) > 0 and r["kr"] <= 0]
    order = str(a.get("sortering") or "").lower()
    if split == "kund" and a.get("endast_tappade"):
        rows.sort(key=lambda r: -(r.get("jmf_kr") or 0))
    elif split in ("vecka", "manad", "dag"):
        rows.sort(key=lambda r: r["nyckel"])
    elif order == "okning":
        rows.sort(key=lambda r: -(r.get("forandring_kr") or 0))
    elif order == "minskning":
        rows.sort(key=lambda r: (r.get("forandring_kr") or 0))
    elif order == "okning_kg":
        rows.sort(key=lambda r: -(r.get("forandring_kg") or 0))
    elif order == "minskning_kg":
        rows.sort(key=lambda r: (r.get("forandring_kg") or 0))
    else:
        rows.sort(key=lambda r: -abs(r["kr"]))
    if split == "kund" and not names_ok:
        rows = [{k: v for k, v in r.items() if k not in ("butik",)} for r in rows]
    tot = [[sum(v[i][j] for v in agg.values()) for j in range(4)] + [set().union(*[v[i][4] for v in agg.values()]) if agg else set()] for i in (0, 1)]
    total = fmt("total", tot[0], tot[1])
    total.pop("nyckel", None)
    # vad förklarar förändringen: de som bidrog mest upp och ner, med andel av den totala förändringen
    forkl = None
    if explain:
        diff = total.get("forandring_kr") or 0
        forkl = {"total_forandring_kr": diff, "forklaring": "De kunder, kedjor och artiklar som ändrats mest i kronor mellan perioderna. Andel = del av den totala förändringen."}
        for dim, d_ in ex.items():
            lst = [(k, v[0] - v[1], v[0], v[1]) for k, v in d_.items()]
            def row(k, ch, cur_, prev_):
                r = {"nyckel": k, "forandring_kr": round(ch), "kr": round(cur_), "jmf_kr": round(prev_), "andel_av_forandringen_pct": round(ch / diff * 100, 1) if diff else None}
                if dim == "artikel":
                    r["benamning"] = arts.get(k, {}).get("name", "")
                if dim == "kund":
                    if names_ok:
                        r["butik"] = cust.get(k, {}).get("name", "")
                    else:
                        r.pop("nyckel")
                        r["kund"] = "(dold – kräver behörighet)"
                return r
            forkl[dim] = {"okade_mest": [row(*x) for x in sorted(lst, key=lambda x: -x[1])[:5] if x[1] > 0],
                          "minskade_mest": [row(*x) for x in sorted(lst, key=lambda x: x[1])[:5] if x[1] < 0]}
    # budget: bara den aktiva (beslutade) budgeten, för hela bolaget eller per säljare
    bud = None
    if str(a.get("jamfor") or "").lower() == "budget":
        import kpi as _kb
        scope = "company"
        if seller:
            scope = next((f"seller:{s}" for s in set(own.values()) if seller in s.lower()), "company")
        b = _kb.budget(c, "sales", f, t, scope)
        if b is None:
            bud = {"status": "saknas", "text": "Det finns ingen aktiverad budget för perioden – jämförelsen kan inte göras. En budgetversion måste godkännas och aktiveras i Portalen."}
        elif sel_arts is not None or chain or kund or (seller and scope == "company"):
            bud = {"status": "ej_jamforbar", "text": "Budgeten finns bara för hela bolaget och per säljare – den går inte att jämföra med ett urval av artiklar, kedjor eller kunder.", "budget_kr": round(b), "budget_for": scope}
        else:
            bud = {"status": "ok", "budget_for": scope, "budget_kr": round(b), "utfall_kr": total["kr"], "avvikelse_kr": round(total["kr"] - b),
                   "avvikelse_pct": round((total["kr"] - b) / b * 100, 1) if b else None,
                   "text": "Aktiv budget, månadsbelopp fördelade på arbetsdagar. Budgeten avser fakturerad försäljning." if basis == "fakturerat" else "Aktiv budget jämförd med ordervärde – budgeten avser fakturerad försäljning, tolka med försiktighet."}
    start = max(0, int(a.get("radstart") or 0))
    n = max(1, min(200, int(a.get("antal_rader") or 50)))
    # öppna ordrar (inte fakturerade) med leveransdag i perioden – separat, aldrig i summan ovan
    open_v = None
    if basis == "fakturerat" and f <= today + timedelta(days=60) and t >= today - timedelta(days=60):
        import kpi as _k
        docs = {r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE cancelled=0 AND COALESCE(invoice_ref,'')='' AND delivery_date BETWEEN ? AND ?", (F, T))}
        ov = [(cn, art, v) for od, dd, doc, cn, art, qn, v, kg in _k.lines(c) if doc in docs and (sel_arts is None or art in sel_arts) and keep_c(str(cn))]
        open_v = {"ordrar": len(docs), "kr": round(sum(x[2] for x in ov)), "definition": "Ordrar med leveransdag i perioden som ännu inte fakturerats (ordervärde, samma uteslutningar). Ingår inte i summan."}
    cov = coverage(c, basis)
    missing = []
    if cov[0] and F < cov[0]:
        missing.append(f"Perioden börjar före äldsta {'faktura' if basis == 'fakturerat' else 'order'} i underlaget ({cov[0]}) – siffror före dess saknas, de är inte noll")
    if cf and cov[0] and CF < cov[0]:
        missing.append(f"Jämförelseperioden börjar före äldsta underlag ({cov[0]}) – jämförelsen är ofullständig")
    g_ = srv.get_setting
    sync = (g_("fx_inv_last_sync", "") if basis == "fakturerat" else g_("fx_ord_last_sync", "")) or g_("fx_last_sync", "")
    matched_list = sorted(({"artikel": nr, "benamning": arts.get(nr, {}).get("name", ""), "produktgrupp": ":".join(x for x in cats.get(nr, ("", "")) if x)}
                           for nr in (sel_arts if sel_arts is not None else set())), key=lambda x: x["artikel"])
    return {"grund": "fakturerad nettoförsäljning (kund- och kreditfakturor)" if basis == "fakturerat" else "ordervärde per leveransdag",
            "period": {"fran": F, "till": T}, "jamforelse": {"fran": CF, "till": CT, "hur": how} if cf else None,
            "filter": {k: a.get(k) for k in ("artikel", "artikelnamn", "produktgrupp", "kund", "kedja", "saljare", "kampanj") if a.get(k)},
            "artikelurval": (matched_list[:300] if sel_arts is not None else "alla artiklar"),
            "artiklar_med_forsaljning": len(matched), "uppdelning": split, "totalt": total,
            "hela_forsaljningen_samma_urval": ({"kr": round(all_tot[0]), "jmf_kr": round(all_tot[1]) if cf else None,
                                                "andel_av_hela_pct": round(total["kr"] / all_tot[0] * 100, 1) if all_tot[0] else None,
                                                "forklaring": "All försäljning i samma period och kund-/kedje-/säljarurval, utan artikelfilter – hålls isär från artikelurvalet."}
                                               if sel_arts is not None else None),
            "rader": rows[start:start + n], "rader_totalt": len(rows), "radstart": start, "nasta_radstart": start + n if start + n < len(rows) else None,
            "oppna_ordrar": open_v, "saknat_underlag": missing or None, "budget": bud, "vad_forklarar_forandringen": forkl,
            "kg_saknas_for_kr": round(no_kg) if no_kg else 0,
            "definition": "Exkl. moms och utan emballage, frakt, kundersättningar och korder-raden. Krediteringar ingår med minus i fakturerat. "
                          "Kg = antal × artikelns vikt i Fortnox (kg-artiklar direkt); belopp utan känd vikt ingår i kr men inte i kg och kr/kg. "
                          "Kedja = kundens prislista. Säljare = ansvarig säljare enligt kundfördelningen. Lagersaldot används inte.",
            "noteringar": notes or None, "kalla": "Portalens kopia av Fortnox", "senast_hamtat_fran_fortnox": sync or None,
            "underlag_fran_till": {"fran": cov[0], "till": cov[1]}, "berakning_gjord": datetime.now().strftime("%Y-%m-%d %H:%M")}


# ------------------------------------------------------------------ kampanjutfall (etapp 2)
def campaign_outcome(c, camp_id, names_ok=True, today=None, weeks_ref=4, weeks_after=4):
    """Utfall för en kampanj i kampanjregistret: villkor, deltagande butiker, volym och pris per artikel, rabatt, kundersättningar,
    jämförelse med referensperioden före kampanjen och återköp efteråt. Vår försäljning till butiken (ordervärde per leveransdag) –
    butikens försäljning till konsument finns inte i Portalen. Bara läsning."""
    import kampanj, kpi, insikter
    today = today or date.today()
    r = c.execute("SELECT * FROM camp WHERE id=?", (int(camp_id),)).fetchone()
    if not r:
        raise ValueError("Kampanjen finns inte – ange id ur kampanjregistret")
    d = kampanj._camp_dict(c, r, True)
    mon = date.fromisoformat(r["date_from"]) - timedelta(days=date.fromisoformat(r["date_from"]).weekday())
    w_from, w_to = mon - timedelta(days=3), mon + timedelta(days=4)   # kampanjreglerna: fredagen före till fredagen i veckan
    ref_from, ref_to = w_from - timedelta(weeks=weeks_ref), w_from - timedelta(days=1)
    aft_from, aft_to = w_to + timedelta(days=1), w_to + timedelta(weeks=weeks_after)
    pl = r["price_list"]
    custs = {x[0]: x[1] for x in c.execute("SELECT customer_number, name FROM fx_customers WHERE price_list=?", (pl,))}
    arts = {x["article"]: x for x in d["rows"]}
    w = kpi._weights(c)
    korder = insikter._mark_articles(c, "korder", "korder")
    kdocs = set()
    if korder:
        kdocs = {x[0] for x in c.execute("SELECT DISTINCT doc FROM fx_order_rows WHERE article_number IN (%s)" % ",".join("?" * len(korder)), tuple(korder))}
    per = {a: {"camp": [0.0, 0.0, set()], "ref": [0.0, 0.0, set()], "after_cust": set()} for a in arts}
    stores, kstores = set(), set()
    for od, dd, doc, cn, art, q, v, kg in kpi.lines(c):
        if str(cn) not in custs or art not in arts or not dd:
            continue
        dd = dd[:10]
        if w_from.isoformat() <= dd <= w_to.isoformat():
            x = per[art]["camp"]
            stores.add(str(cn))
            if doc in kdocs:
                kstores.add(str(cn))
        elif ref_from.isoformat() <= dd <= ref_to.isoformat():
            x = per[art]["ref"]
        elif aft_from.isoformat() <= dd <= aft_to.isoformat():
            per[art]["after_cust"].add(str(cn))
            continue
        else:
            continue
        x[0] += v
        x[1] += q
        x[2].add(str(cn))
    rows, tot = [], {"kr": 0.0, "rabatt_kr": 0.0}
    for a, x in arts.items():
        cp, rf = per[a]["camp"], per[a]["ref"]
        ref_week = rf[1] / weeks_ref if weeks_ref else 0
        disc = (x["price"] - x["net"]) * cp[1] if x.get("price") is not None and x.get("net") is not None else None
        tot["kr"] += cp[0]
        tot["rabatt_kr"] += disc or 0
        real = (x["price"] - cp[0] / cp[1]) * cp[1] if cp[1] and x.get("price") is not None else None   # vad som faktiskt gavs i rabatt enligt orderpriserna
        tot["rabatt_faktisk"] = tot.get("rabatt_faktisk", 0.0) + (real or 0)
        buyers = cp[2]
        rebuy = per[a]["after_cust"] & buyers
        kgpu = w.get(a)
        rows.append({"artikel": a, "benamning": x["name"], "enhet": x["unit"], "ordinarie_pris": x["price"], "rabatt_pct": x["discount_pct"], "kampanjpris": x["net"],
                     "minimiantal": x["min_order"], "rek_utpris": x["rec_price"],
                     "kampanj_kr": round(cp[0]), "kampanj_antal": round(cp[1], 1), "kampanj_kg": round(cp[1] * kgpu, 1) if kgpu else None,
                     "snittpris_kampanj": round(cp[0] / cp[1], 2) if cp[1] else None, "butiker": len(buyers),
                     "referens_antal_per_vecka": round(ref_week, 1), "referens_kr_per_vecka": round(rf[0] / weeks_ref) if weeks_ref else None,
                     "lyft_antal": round(cp[1] - ref_week, 1), "lyft_pct": round((cp[1] - ref_week) / ref_week * 100, 1) if ref_week else None,
                     "rabatt_kr_enligt_villkor": round(disc) if disc is not None else None,
                     "rabatt_kr_enligt_orderpriser": round(real) if real is not None else None,
                     "aterkop": ({"butiker_som_kopte_igen": len(rebuy), "av_kampanjkopare": len(buyers),
                                  "andel_pct": round(len(rebuy) / len(buyers) * 100, 1) if buyers else None}
                                 if today > aft_to else {"status": f"Återköpet kan bedömas efter {aft_to.isoformat()}"})})
    comp = [x for x in insikter.comp_data(c) if x["customer_number"] in custs and w_from.isoformat() <= x["date"] <= w_to.isoformat()
            and any(i["article"] in arts for i in x["items"])]
    st = sorted(stores)
    return {"kampanj": {"id": r["id"], "namn": r["name"], "prislista": pl, "status": d["status_sv"], "vecka": d["week"], "datum": f"{r['date_from']}–{r['date_to']}"},
            "kampanjfonster_leveransdag": {"fran": w_from.isoformat(), "till": w_to.isoformat(), "regel": "Fredagen före kampanjveckan till och med fredagen i veckan (Portalens kampanjregler)"},
            "referensperiod": {"fran": ref_from.isoformat(), "till": ref_to.isoformat(), "beskrivning": f"{weeks_ref} veckor före kampanjfönstret, samma artiklar och prislista, snitt per vecka"},
            "aterkopsperiod": {"fran": aft_from.isoformat(), "till": aft_to.isoformat()},
            "villkor_och_utfall": rows,
            "deltagande_butiker": {"antal": len(st), "av_butiker_pa_prislistan": len(custs), "med_kampanjorder_korder": len(kstores),
                                   "butiker": ([{"kundnummer": cn, "butik": custs.get(cn, "")} for cn in st][:100] if names_ok else "(dolda – kräver behörighet)")},
            "status": "pågår – siffrorna är preliminära" if today <= w_to else "avslutad",
            "totalt": {"kampanj_kr": round(tot["kr"]), "rabatt_kr_enligt_villkor": round(tot["rabatt_kr"]), "rabatt_kr_enligt_orderpriser": round(tot.get("rabatt_faktisk", 0)),
                       "forklaring": "Enligt villkor = (ordinarie − kampanjpris) × antal. Enligt orderpriser = (ordinarie − snittpris på ordrarna) × antal; skiljer de sig har kampanjpriset inte lagts på alla ordrar."},
            "kundersattningar": {"antal": len(comp), "varde_kr_uppskattat": round(sum(x["value"] for x in comp)),
                                 "forklaring": "Ordrar med artikeln Kundersättning under kampanjfönstret hos butiker på prislistan som innehöll kampanjartiklar. Värdet uppskattas med senast betalda pris."},
            "saknas": ["Butikens försäljning till konsument finns inte i Portalen – siffrorna är vår försäljning till butiken.",
                       "Direkta kampanjkostnader (demo, material, annonser) är inte registrerade."],
            "definition": "Ordervärde per leveransdag, exkl. moms och utan emballage, frakt, kundersättningar och korder-raden. Lagersaldot används inte.",
            "kalla": "Portalens kampanjregister och kopia av Fortnox-ordrarna", "berakning_gjord": datetime.now().strftime("%Y-%m-%d %H:%M")}
