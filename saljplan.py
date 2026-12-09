"""Säljplan för ett ringdatum – underlaget till MCP-verktyget saljplan_for_datum (Mattias 2026-12-08).

Svarar på "Vilka kunder ska jag ringa i morgon och vad ska jag sälja till dem?" med en prioriterad lista per butik:
orderstopp, nästa planerade leverans, öppna ordrar och upp till tre artikelförslag med antal, pris och motivering.

Bara läsning. Modulen skapar inga ordrar, loggar inga samtal och ändrar ingenting i Portalen eller Fortnox.
Allt underlag återanvänds: ringlistan (ringlista.build_day), kundkortens leveransdagar (kampanjorder._customer), kampanjregistret
och kampanjreglerna (kampanjorder._rows/window), kundens pris (direktorder.Pricer), säljanalysens förslag och Portalens
kopia av ordrar från Fortnox.

Lagersaldot används INTE (Mattias 2026-12-08: "Lagersaldot i Portalen är ännu opålitligt. Ignorera det"). Varje
artikelförslag märks "Kontrollera tillgång före orderbekräftelse". Koppla in saldot först när det är verifierat.

Orderstopp (Mattias 2026-12-08): kundens registrerade regel först, sedan leveransformens, annars standard kl. 11.00
kalenderdagen före leverans. Källan anges alltid. Saknar kundkortet leveransdagar visas "Leveransdag saknas på kundkortet".
"""
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta

srv = None  # sätts av den som anropar (Portalens server eller MCP-tjänsten)

STD_STOP = dtime(11, 0)
CHECK = "Kontrollera tillgång före orderbekräftelse"
NO_DAYS = "Leveransdag saknas på kundkortet"
WD = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
HISTORY_DAYS = 365
MIN_ORDERS = 3          # så många köp av en artikel behövs för att räkna köpintervall och antal
OPEN_UNITS = {"emballage", "person", "info", "terminal", "levinfo", "km", ""}


def _modules():
    import ringlista, delivery, kampanjorder, kampanj, direktorder, insikter, signage, crm, worklist, kpi
    return ringlista, delivery, kampanjorder, kampanj, direktorder, insikter, signage, crm, worklist, kpi


def _iso(dt):
    return dt.strftime("%Y-%m-%d %H:%M") if dt else None


# ------------------------------------------------------------------ orderstopp och leverans
def stop_for(c, ctx, L, prof, form):
    """Orderstoppet för leverans L: (tid, källa, varning). Kundens regel först, sedan leveransformens, annars standard 11.00 dagen före."""
    _, delivery, *_ = _modules()
    ov = (prof or {}).get("stop_overrides") or {}
    t = ov.get("customer_last") or ov.get("internal")
    if t and re.fullmatch(r"\d{1,2}:\d{2}", t):
        h, m = map(int, t.split(":"))
        return datetime.combine(L - timedelta(days=1), dtime(h, m)), "kundregel (registrerad avvikelse på kundprofilen)", ""
    if form and form.get("stops"):
        lead = form.get("lead_days")
        if lead is not None:
            dep = delivery.shift_workdays(L, -lead) if lead else L
            for s in form["stops"]:
                if s["kind"] in ("customer_last", "internal") and s["out_weekday"] == dep.isoweekday() and s.get("time"):
                    day = delivery.shift_workdays(dep, s["day_offset"] or 0)
                    h, m = map(int, s["time"].split(":"))
                    return datetime.combine(day, dtime(h, m)), f"leveransformen {form['name']}", ""
    sd = L - timedelta(days=1)
    warn = ""
    if sd.weekday() >= 5 or not delivery.is_workday(sd):
        name = delivery.holiday_name(sd) or WD[sd.weekday()]
        warn = f"Standardstoppet infaller på {name} {sd.isoformat()} – kontrollera"
    return datetime.combine(sd, STD_STOP), "standardregeln (kl. 11.00 dagen före leverans)", warn


def next_delivery(c, ctx, cust, prof, form, ref):
    """Nästa planerade leverans enligt kundkortet där en order hinner in före stoppet (ref = när säljaren ringer)."""
    if not cust.get("delivery_days_stated"):
        return {"datum": None, "veckodag": None, "orderstopp": None, "orderstopp_kalla": None, "status": "saknas", "text": NO_DAYS,
                "ringlistans_leveransdagar": [WD[d - 1] for d in (prof or {}).get("delivery_days") or []] or None}
    _, delivery, *_ = _modules()
    cal = ctx.cal.get(None, {"closed": set(), "moved": {}, "extra": {}})
    fcal = ctx.cal.get(form["id"], {"closed": set(), "moved": {}, "extra": {}}) if form else {"closed": set(), "moved": {}, "extra": {}}
    closed = cal["closed"] | fcal["closed"]
    moved = {**cal["moved"], **fcal["moved"]}
    passed = None
    d = ref.date()
    for _ in range(28):
        d += timedelta(days=1)
        if d.weekday() not in cust["delivery_days"]:
            continue
        L, note = d, ""
        if d in moved:
            L, note = moved[d], f"flyttad från {d.isoformat()} enligt kalendern"
        elif d in closed:
            continue
        elif not delivery.is_workday(d):
            continue  # röd dag – ingen leverans
        stop, src, warn = stop_for(c, ctx, L, prof, form)
        if stop < ref:
            passed = passed or {"datum": L.isoformat(), "orderstopp": _iso(stop)}
            continue
        sd = stop.date()
        same = sd == ref.date()
        txt = f"Ring före kl. {stop:%H.%M} på {WD[sd.weekday()]} för leverans {WD[L.weekday()]}"
        return {"datum": L.isoformat(), "veckodag": WD[L.weekday()], "orderstopp": _iso(stop), "orderstopp_kalla": src,
                "stopp_pa_ringdagen": same, "status": "ok", "text": txt, "varning": warn or None, "kalender": note or None,
                "passerat_stopp": passed}
    return {"datum": None, "veckodag": None, "orderstopp": None, "orderstopp_kalla": None, "status": "saknas",
            "text": "Ingen leverans inom fyra veckor enligt kundkortet – kontrollera kundkort eller orderstopp"}


# ------------------------------------------------------------------ köphistorik och öppna ordrar
def history(c, cns, today, excl):
    """{kund: {artikel: stats}} ur Portalens kopia av Fortnox-ordrar (ej makulerade), senaste året."""
    out = defaultdict(dict)
    if not cns:
        return out
    since = (today - timedelta(days=HISTORY_DAYS)).isoformat()
    rows = defaultdict(lambda: defaultdict(list))
    q = ("SELECT o.customer_number, o.order_date, r.article_number, r.description, r.unit, COALESCE(r.ordered, r.delivered) qty, r.price "
         "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND o.order_date>=? AND o.customer_number IN (%s)")
    cl = list(cns)
    for i in range(0, len(cl), 400):
        part = cl[i:i + 400]
        for r in c.execute(q % ",".join("?" * len(part)), (since, *part)):
            if not r["article_number"] or (r["unit"] or "").strip().lower() in OPEN_UNITS or excl(r["article_number"]) or not r["qty"] or r["qty"] <= 0:
                continue
            rows[r["customer_number"]][r["article_number"]].append((r["order_date"], r["qty"], r["price"], r["description"], r["unit"]))
    for cn, arts in rows.items():
        for a, lst in arts.items():
            lst.sort()
            dates = sorted({x[0] for x in lst})
            per = defaultdict(float)
            for x in lst:
                per[x[0]] += x[1]
            qtys = sorted(per.values())
            gaps = [(date.fromisoformat(b) - date.fromisoformat(a2)).days for a2, b in zip(dates, dates[1:])]
            gaps = sorted(g for g in gaps if g > 0)
            last = lst[-1]
            out[cn][a] = {"orders": len(dates), "last": dates[-1], "last_qty": per[dates[-1]], "last_price": last[2], "name": last[3], "unit": last[4] or "st",
                          "median_qty": qtys[len(qtys) // 2] if len(dates) >= MIN_ORDERS else None,
                          "interval": gaps[len(gaps) // 2] if len(dates) >= MIN_ORDERS and gaps else None,
                          "days_since": (today - date.fromisoformat(dates[-1])).days}
    return out


def open_orders(c, cn, today, excl):
    """Öppna ordrar: Fortnox-ordrar som inte är makulerade och har leveransdag från ringdagen (eller saknar leveransdag och är
    nya), plus direktorder och kampanjordrar som sparats i Portalen men ännu inte lagts in i Fortnox."""
    out = []
    for o in c.execute("SELECT doc, order_date, delivery_date, our_ref FROM fx_orders WHERE customer_number=? AND cancelled=0 AND "
                       "(delivery_date>=? OR (COALESCE(delivery_date,'')='' AND order_date>=?)) ORDER BY delivery_date", (cn, today.isoformat(), (today - timedelta(days=7)).isoformat())):
        arts = {}
        for r in c.execute("SELECT article_number, description, unit, COALESCE(ordered, delivered) qty FROM fx_order_rows WHERE doc=?", (o["doc"],)):
            if r["article_number"] and not excl(r["article_number"]) and (r["unit"] or "").strip().lower() not in OPEN_UNITS and (r["qty"] or 0) > 0:
                arts[r["article_number"]] = arts.get(r["article_number"], 0) + r["qty"]
        out.append({"kalla": "Fortnox", "order": o["doc"], "orderdatum": o["order_date"], "leveransdag": o["delivery_date"] or None,
                    "var_referens": o["our_ref"] or "", "artiklar": arts})
    for tbl, rows_tbl, kind in (("do_orders", "do_rows", "Direktorder i Portalen"), ("camp_orders", "camp_order_rows", "Kampanjorder i Portalen")):
        try:
            for o in c.execute(f"SELECT id, delivery_date, created_at FROM {tbl} WHERE customer_number=? AND status<>'makulerad' AND delivery_date>=?", (cn, today.isoformat())):
                arts = {}
                for r in c.execute(f"SELECT article_number, qty FROM {rows_tbl} WHERE order_id=?", (o["id"],)):
                    if not excl(r["article_number"]):
                        arts[r["article_number"]] = arts.get(r["article_number"], 0) + (r["qty"] or 0)
                out.append({"kalla": kind, "order": f"{'D' if tbl == 'do_orders' else 'K'}{o['id']}", "orderdatum": (o["created_at"] or "")[:10],
                            "leveransdag": o["delivery_date"], "var_referens": "", "artiklar": arts})
        except Exception:
            pass
    return out


# ------------------------------------------------------------------ kampanj för leveransen
def campaign_weeks(L):
    """Kampanjveckor (måndagar) som leveransdagen L kan beställas till: fredagen före till och med fredagen i veckan."""
    mon = L - timedelta(days=L.weekday())
    if L.weekday() <= 3:
        return [mon]
    if L.weekday() == 4:
        return [mon, mon + timedelta(days=7)]
    return [mon + timedelta(days=7)]


def campaigns_for(c, cust, L, flags):
    _, _, ko, *_ = _modules()
    out = []
    for mon in campaign_weeks(L):
        if L not in ko.window(mon, cust["delivery_days"], L - timedelta(days=1)):
            continue
        camp_id, rows = ko._rows(c, cust, mon, flags)
        if not rows:
            continue
        y, w, _ = mon.isocalendar()
        placed = [dict(o) for o in c.execute("SELECT id, delivery_date FROM camp_orders WHERE customer_number=? AND week_monday=? AND status<>'makulerad'",
                                             (cust["customer_number"], mon.isoformat()))]
        out.append({"vecka": w, "ar": y, "mandag": mon.isoformat(), "camp_id": camp_id, "rows": rows, "kampanjorder_finns": bool(placed),
                    "kampanjordrar": [{"order": f"K{o['id']}", "leveransdag": o["delivery_date"]} for o in placed]})
    return out


# ------------------------------------------------------------------ förslag
def _n(v):
    return f"{v:,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",") if v is not None else ""


def _qty(base, unit, pack, min_order):
    """Föreslagen ordermängd: kundens vanliga antal (median per order), minst kampanjens minimiantal. Med antal per kartong
    visas kartonger: avrundat till närmaste hela kartong när kunden brukar ta minst tre fjärdedels kartong, annars kundens antal
    med kartongstorleken som upplysning. Returnerar (antal, text) eller (None, text) när historiken är för tunn."""
    q = base
    note = []
    if min_order and (q is None or q < min_order):
        q, note = min_order, ["kampanjens minimiantal"]
    if q is None:
        return None, "Lämnas öppet – för lite köphistorik"
    u = unit or "st"
    tail = f" ({', '.join(note)})" if note else ""
    if pack and pack > 0 and u.lower() != "kg":
        if q >= pack * 0.75:
            k = max(1, round(q / pack))
            if min_order and k * pack < min_order:
                k = math.ceil(min_order / pack)
            return k * pack, f"{k} kartong{'er' if k != 1 else ''} à {_n(pack)} {u} = {_n(k * pack)} {u}" + tail
        return round(q, 2), f"{_n(q)} {u} (en kartong är {_n(pack)} {u})" + tail
    return round(q, 2), f"{_n(q)} {u}" + tail


def proposals(c, cn, hist, camps, opened_arts, offers, pricer, flags, arts_active, listings=None):
    """Huvudartikel och upp till två merförsäljningsförslag. Lagersaldot används inte."""
    H = hist.get(cn, {})
    cand = []
    camp_rows = {}
    for cp in camps:
        for r in cp["rows"]:
            camp_rows.setdefault(r["article"], (cp, r))

    def last_txt(h):
        return {"datum": h["last"], "antal": h["last_qty"], "enhet": h["unit"], "pris": h["last_price"]} if h else None

    for a, h in H.items():
        if a in opened_arts or a not in arts_active:
            continue
        if h["interval"] and h["days_since"] >= h["interval"]:
            late = h["days_since"] - h["interval"]
            if h["days_since"] <= max(3 * h["interval"], h["interval"] + 30):   # påfyllnad: dags enligt kundens köpmönster
                score, kind = 60 + min(30, late) + min(10, h["orders"]), "påfyllnad"
                why = f"Brukar beställa var {h['interval']}:e dag – senast {h['last']} ({h['days_since']} dagar sedan)"
            else:   # har inte köpts på länge – vinn tillbaka, men inte före en aktuell påfyllnad
                score, kind = 35 + min(10, h["orders"]), "vinn tillbaka"
                why = f"Köpte {h['orders']} gånger senaste året (var {h['interval']}:e dag) men inte sedan {h['last']}"
            if a in camp_rows:
                cp, r = camp_rows[a]
                score += 25
                why += f"; kampanj vecka {cp['vecka']} gäller för leveransen"
            cand.append((score, a, kind, why, h))
    for L_ in (listings or []):   # bekräftad listning utan första order, eller sen med återköp (etapp 5) – går före vanlig påfyllnad
        a = L_["article_number"]
        if a in opened_arts or a not in arts_active or L_.get("state") not in ("forsta", "forsta_sen", "sen"):
            continue
        cand = [x for x in cand if x[1] != a]
        if L_["state"] in ("forsta", "forsta_sen"):
            cand.append((95, a, "listning", f"Bekräftad listning sedan {L_['listed_on']} – ingen första order än ({L_['days_since']} dagar)", H.get(a)))
        else:
            cand.append((88, a, "återköp", f"Listad sedan {L_['listed_on']}; senaste order {L_['last_order']} ({L_['days_since']} dagar sedan, brukar {L_['interval']} dagar)", H.get(a)))
    for a, (cp, r) in camp_rows.items():
        if a in opened_arts or any(x[1] == a for x in cand):
            continue
        h = H.get(a)
        score = 55 if h else 30
        why = (f"Kampanj vecka {cp['vecka']} för kundens prislista – kunden har köpt artikeln förut ({h['orders']} gånger senaste året)" if h
               else f"Kampanj vecka {cp['vecka']} för kundens prislista")
        cand.append((score, a, "kampanj", why, h))
    for o in (offers or []):
        a = o.get("article")
        if not a or a in opened_arts or a not in arts_active or any(x[1] == a for x in cand):
            continue
        cand.append((20, a, "merförsäljning", o.get("arg") or "Förslag från säljanalysen", H.get(a)))
    cand.sort(key=lambda x: -x[0])
    out = []
    for score, a, kind, why, h in cand[:3]:
        info = arts_active[a]
        unit = info["unit"] or (h["unit"] if h else "st")
        pack = (flags.get(a) or {}).get("pack")
        cp_r = camp_rows.get(a)
        min_order = cp_r[1].get("min_order") if cp_r else None
        if cp_r and cp_r[1].get("pack"):
            pack = cp_r[1]["pack"]
        q, qtxt = _qty(h["median_qty"] if h else None, unit, pack, min_order)
        if cp_r:
            price, psrc = cp_r[1]["net"], f"kampanjpris vecka {cp_r[0]['vecka']} ({cp_r[1]['discount_pct']:g} % rabatt på kundens prislista)"
            verified = True
        else:
            price, src = pricer.price(a, q or 1, info["sales_price"])
            verified = src == "prislista"
            psrc = "kundens prislista" if verified else ("artikelkortets pris – kontrollera kundens pris" if price else "pris saknas – kontrollera")
        out.append({"roll": "huvudartikel" if not out else "merförsäljning", "artikelnummer": a, "benamning": info["description"] or (h["name"] if h else ""),
                    "typ": kind, "motivering": why, "foreslaget_antal": q, "enhet": unit, "antal_text": qtxt, "antal_per_kartong": pack,
                    "pris_exkl_moms": price, "pris_kalla": psrc, "pris_verifierat": verified, "minimiantal": min_order,
                    "senaste_kop": last_txt(h), "kopintervall_dagar": h["interval"] if h else None, "tillgang": CHECK})
    return out


def opening(seller, store, deliv, props):
    who = f"Hej, det är {seller.split()[0]} från Petterssons" if seller else "Hej, det är Petterssons"
    lev = f" till leveransen på {deliv['veckodag']}" if deliv.get("veckodag") else ""
    if not props:
        return f"{who}! Hur ser det ut inför nästa beställning{lev}?"
    p = props[0]
    if p["typ"] == "kampanj" or "kampanj" in p["motivering"]:
        return f"{who}! Vi har {p['benamning'].lower()} på kampanj{lev} – ska jag lägga in {p['antal_text'] if p['foreslaget_antal'] else 'några'} åt er?"
    if p["typ"] == "vinn tillbaka":
        return f"{who}! Ni brukade ta {p['benamning'].lower()} – ska vi skicka med {p['antal_text'] if p['foreslaget_antal'] else 'några'}{lev}?"
    if p["typ"] == "påfyllnad":
        return f"{who}! Det börjar bli dags att fylla på {p['benamning'].lower()}{lev} – ska vi köra {p['antal_text'] if p['foreslaget_antal'] else 'som vanligt'}?"
    return f"{who}! Har ni hunnit titta på {p['benamning'].lower()}? Den passar bra{lev}."


# ------------------------------------------------------------------ huvudfunktion
def build(c, day, now=None, scope=None, seller=None, limit=15):
    """scope: {"all": bool, "user_id": int|None, "seller": namn|None, "seller_id": int|None}. day: date (ringdatum)."""
    ringlista, delivery, ko, kampanj, direktorder, insikter, signage, crm, worklist, kpi = _modules()
    scope = scope or {"all": True}
    now = now or datetime.now().replace(second=0, microsecond=0)
    ref = now if day == now.date() else datetime.combine(day, dtime(7, 0))   # säljaren börjar ringa 07.00 en kommande dag
    ctx = delivery.Ctx(c, ref)
    forms_by_code = {}
    for f in ctx.forms.values():
        if f.get("fx_code"):
            forms_by_code[str(f["fx_code"]).strip().upper()] = f
    excl = insikter.excluder()
    korder = insikter._mark_articles(c, "korder", "korder")
    excl2 = lambda a: excl(a) or a in korder
    flags = signage.article_flags(c)
    arts_active = {r["article_number"]: dict(r) for r in c.execute("SELECT article_number, description, unit, sales_price FROM fx_articles WHERE active=1")}
    sysr = crm.system_refs()   # B2B och Mattias räknas aldrig som säljare
    owners = {cn: s for cn, s in insikter._owners(c, day).items() if not crm.is_system_ref(s, sysr)}
    sellers = {r["id"]: dict(r) for r in c.execute("SELECT id, name, user_id FROM crm_sellers")}
    subs = {}
    for r in c.execute("SELECT customer_number, substitute_id, substitute_until FROM crm_assign WHERE substitute_id IS NOT NULL"):
        if not r["substitute_until"] or r["substitute_until"] >= day.isoformat():
            subs[r["customer_number"]] = sellers.get(r["substitute_id"], {}).get("name")
    users = {r[0]: (r[2] or r[1]) for r in c.execute("SELECT id, username, display_name FROM users")}
    import prodbesked
    pcm = prodbesked.commits(c)
    try:
        import arenden
        oc = arenden.open_by_customer(c, day)
    except Exception:
        oc = {}
    lst_by = defaultdict(list)
    try:   # listningar (etapp 5)
        import listning
        for x in listning.build(c, day)["rows"]:
            lst_by[x["customer_number"]].append(x)
    except Exception:
        pass

    # 1) dagens ringlista (med medföljande kunder och återuppringningar) – samma beräkning som Ringlista → Idag
    items, _ = ringlista.build_day(c, None, day=day, now=ref)
    prof_by_cn = {}
    for r in c.execute("SELECT * FROM rl_profiles WHERE active=1 AND internal=0 AND COALESCE(customer_number,'')<>''"):
        p = dict(r)
        for k in ("delivery_days", "stop_overrides"):
            try:
                p[k] = json.loads(p[k] or ("[]" if k == "delivery_days" else "{}"))
            except ValueError:
                p[k] = [] if k == "delivery_days" else {}
        prof_by_cn.setdefault(p["customer_number"], p)
    cand = {}
    for it in items:
        if it["internal"] or not it["customer_number"]:
            continue
        x = cand.setdefault(it["customer_number"], {"ring": None, "reasons": [], "followup": None})
        if not x["ring"] or it["score"] > x["ring"]["score"]:
            x["ring"] = it

    # 2) uppföljningar som förfaller ringdagen (eller har förfallit senaste veckan utan ny kontakt)
    last_act = {}
    try:
        cols = {x[1] for x in c.execute("PRAGMA table_info(crm_activity)")}
        extra = ", ".join(x for x in ("reason", "offered", "next_step", "owner") if x in cols)
        for r in c.execute("SELECT customer_number, kind, outcome, note, follow_up, seller, user_name, at%s FROM crm_activity ORDER BY at" % (", " + extra if extra else "")):
            last_act[r["customer_number"]] = dict(r)
    except Exception:
        pass
    for cn, a in last_act.items():
        fu = (a.get("follow_up") or "")[:10]
        if fu and (day - timedelta(days=7)).isoformat() <= fu <= day.isoformat():
            cand.setdefault(cn, {"ring": None, "reasons": [], "followup": None})["followup"] = a
    instr = defaultdict(list)
    for r in c.execute("SELECT customer_number, text, until FROM rl_tasks WHERE status='open' AND COALESCE(customer_number,'')<>''"):
        if not r["until"] or r["until"] >= day.isoformat():
            instr[r["customer_number"]].append(r["text"])

    # 3) aktiva kunder vars orderstopp infaller på ringdagen (även om ringdagen enligt ringlistan är en annan)
    active_since = (day - timedelta(days=120)).isoformat()
    buyers = {r[0] for r in c.execute("SELECT DISTINCT customer_number FROM fx_orders WHERE cancelled=0 AND order_date>=?", (active_since,))}
    custs = {}

    def cust_of(cn):
        if cn not in custs:
            try:
                cu = ko._customer(c, cn)
                r = c.execute("SELECT raw, %s FROM fx_customers WHERE customer_number=?" % ("detail" if "detail" in {x[1] for x in c.execute("PRAGMA table_info(fx_customers)")} else "NULL"), (cn,)).fetchone()
                code = ""
                for src in (r[1], r[0]) if r else ():
                    try:
                        dd = json.loads(src or "{}")
                        dd = dd.get("Customer", dd)
                        code = str(dd.get("WayOfDelivery") or "").strip()
                        if code:
                            break
                    except ValueError:
                        pass
                cu["way_of_delivery"] = code
                custs[cn] = cu
            except Exception:
                custs[cn] = None
        return custs[cn]

    for cn in buyers:
        if cn in cand:
            continue
        cu = cust_of(cn)
        if not cu or not cu["active"] or not cu["delivery_days_stated"]:
            continue
        L = day + timedelta(days=1)
        if L.weekday() in cu["delivery_days"]:
            cand[cn] = {"ring": None, "reasons": [], "followup": None}

    # behörighet: säljare ser kunder de är ansvariga för, ersättare för eller ringer; med full behörighet hela teamet
    def owner_name(cn):
        return owners.get(cn) or ""

    def allowed(cn, x):
        if scope.get("all"):
            return True
        me, mid, uid = scope.get("seller"), scope.get("seller_id"), scope.get("user_id")
        if me and (owner_name(cn) == me or subs.get(cn) == me):
            return True
        it = x["ring"]
        return bool(uid and it and it.get("owner_id") == uid)

    hist = history(c, list(cand), day, excl2)
    off_all = {}
    try:
        off_all = ringlista.offers(c)
    except Exception:
        pass
    out = []
    pricer0 = None
    flags["\0vat"] = ko.vat_map(c)   # kampanjraderna behöver momsen – läses en gång
    for cn, x in cand.items():
        if not allowed(cn, x):
            continue
        cu = cust_of(cn)
        if not cu:
            continue
        sname = subs.get(cn) or owner_name(cn)
        if seller and seller.strip().lower() not in (sname or "").lower() and seller.strip().lower() not in ((x["ring"] or {}).get("owner") or "").lower():
            continue
        prof = prof_by_cn.get(cn)
        form = forms_by_code.get((cu.get("way_of_delivery") or "").upper()) or (ctx.forms.get(prof.get("form_id")) if prof else None)
        dv = next_delivery(c, ctx, cu, prof, form, ref)
        opened = open_orders(c, cn, day, excl2)
        L = date.fromisoformat(dv["datum"]) if dv.get("datum") else None
        for_delivery = [o for o in opened if L and o["leveransdag"] and day.isoformat() <= o["leveransdag"] <= L.isoformat()]
        opened_arts = {a for o in (for_delivery or opened) for a in o["artiklar"]}
        camps = campaigns_for(c, cu, L, flags) if L and cu.get("price_list") else []
        if pricer0 is None:
            pricer0 = direktorder.Pricer(c, cu["price_list"])   # momssatser och artikeluppgifter läses en gång
        pricer0.pl = cu["price_list"]
        pricer = pricer0
        offers = ((x["ring"] or {}).get("offers") or {}).get("offer") or (off_all.get(cn) or {}).get("offer") or []
        props = proposals(c, cn, hist, camps, opened_arts, offers, pricer, flags, arts_active, lst_by.get(cn))
        for p in props:   # produktionens besked för leveransveckan (etapp 4) – ersätter inte kontrollen av tillgången
            p["produktionsbesked"] = prodbesked.lookup(pcm, p["artikelnummer"], L, p["enhet"], now)
        # prioritet: 1 orderstopp på ringdagen, 2 bokad uppföljning, 3 påfyllnad, 4 kampanj, 5 övriga på ringlistan, 9 redan beställt
        reasons, tier = [], 5
        if dv.get("stopp_pa_ringdagen"):
            tier = 1
            reasons.append(dv["text"])
        cases = oc.get(cn) or []
        if cases:   # öppen reklamation/avvikelse: uppföljningssamtalet före nya erbjudanden (etapp 6)
            tier = min(tier, 2)
            reasons.insert(0, "Öppet ärende: " + "; ".join(f"{y['kind_sv']} ({y['reason_sv']}), väntar på {y['waiting_sv'].lower()}, ägare {y['owner']}, följs upp {y['follow_up']}"
                                                        + (" – försenad" if y["overdue"] else "") for y in cases) + ". Följ upp ärendet före nya erbjudanden.")
        if x["followup"]:
            f = x["followup"]
            reasons.append(f"Bokad uppföljning {f['follow_up'][:10]} (senaste kontakt {f['at'][:10]}: {f.get('outcome') or f.get('kind')})")
            tier = min(tier, 2)
        if any(p["typ"] in ("listning", "återköp") for p in props):
            tier = min(tier, 2)
            reasons.append(next(p["motivering"] for p in props if p["typ"] in ("listning", "återköp")))
        if any(p["typ"] == "påfyllnad" for p in props):
            tier = min(tier, 3)
            reasons.append("Påfyllnad är sen jämfört med kundens köpmönster")
        if camps and any(p["typ"] == "kampanj" or "kampanj" in p["motivering"] for p in props):
            tier = min(tier, 4)
            reasons.append(f"Kampanj vecka {camps[0]['vecka']} gäller för leveransen")
        if x["ring"]:
            reasons += [r for r in x["ring"]["reasons"] if r not in reasons][:3]
            if not x["ring"]["reasons"]:
                reasons.append("Står på ringlistan för dagen")
        elif tier == 1:
            reasons.append("Står inte på ringlistan för dagen men orderstoppet infaller då")
        if instr.get(cn):
            reasons.append("Instruktion: " + "; ".join(instr[cn][:2]))
        ordered = bool(for_delivery) or ((x["ring"] or {}).get("bucket") == "ordered")
        if ordered:
            tier = 9
            reasons.insert(0, "Order finns redan för leveransen – föreslå bara tillägg")
        if dv["status"] != "ok" and tier == 5 and not x["ring"]:
            continue
        la = last_act.get(cn)
        rc = None
        try:
            r = c.execute("SELECT at, outcome, note FROM rl_contacts WHERE customer_number=? ORDER BY at DESC LIMIT 1", (cn,)).fetchone()
            rc = dict(r) if r else None
        except Exception:
            pass
        try:
            import worklist
            osv, rsv = worklist.OUTCOMES, worklist.REASONS
        except Exception:
            osv, rsv = {}, {}
        lc = max([v for v in (la and {"datum": la["at"][:16], "utfall": osv.get(la.get("outcome"), la.get("outcome") or ""), "typ": la.get("kind") or "",
                                      "orsak": rsv.get(la.get("reason") or "") or None, "erbjudet": la.get("offered") or None,
                                      "nasta_steg": la.get("next_step") or None, "ansvarig": la.get("owner") or None, "kalla": "säljkontakter"},
                                      rc and {"datum": rc["at"][:16], "utfall": rc.get("outcome") or "", "typ": "ringlista", "kalla": "ringlistan"}) if v],
                 key=lambda v: v["datum"], default=None)
        ring = x["ring"] or {}
        out.append({"_tier": tier, "_stop": dv.get("orderstopp") or "9999", "_score": ring.get("score") or 0,
                    "butik": cu["name"], "kundnummer": cn, "prislista": cu["price_list"] or None,
                    "saljare": sname or None, "tillfallig_ersattare": subs.get(cn) if subs.get(cn) and subs.get(cn) != owner_name(cn) else None,
                    "ansvarig_saljare": owner_name(cn) or None, "ringer": ring.get("owner") or None,
                    "pa_ringlistan": bool(x["ring"]), "varfor": reasons, "leverans": dv,
                    "leveransform": (form or {}).get("name") or cu.get("way_of_delivery") or None,
                    "oppna_ordrar": [{k: v for k, v in o.items() if k != "artiklar"} | {"antal_artiklar": len(o["artiklar"])} for o in opened],
                    "kampanjer": [{"vecka": cp["vecka"], "artiklar": len(cp["rows"]), "kampanjorder_finns": cp["kampanjorder_finns"], "kampanjordrar": cp["kampanjordrar"]} for cp in camps],
                    "oppna_arenden": [{"typ": y["kind_sv"], "orsak": y["reason_sv"], "vantar_pa": y["waiting_sv"], "agare": y["owner"], "uppfoljning": y["follow_up"],
                                       "forsenad": y["overdue"], "status": y["status_sv"]} for y in cases],
                    "senaste_kontakt": lc, "forslag": props,
                    "oppningsreplik": opening(sname, cu["name"], dv, props)})
    out.sort(key=lambda r: (r["_tier"], r["_stop"] if r["_tier"] == 1 else "", -r["_score"], r["leverans"].get("datum") or "9999", r["butik"]))
    total = len(out)
    for r in out:
        for k in ("_tier", "_stop", "_score"):
            r.pop(k, None)
    g = srv.get_setting
    sync = g("fx_ord_last_sync", "") or g("fx_last_sync", "")
    old = False
    try:
        old = (now - datetime.fromisoformat(sync[:19])).total_seconds() > 26 * 3600
    except Exception:
        old = True
    return {"ringdatum": day.isoformat(), "veckodag": WD[day.weekday()], "tidszon": "Europe/Stockholm", "beraknad": _iso(now),
            "omfattning": "hela säljteamet" if scope.get("all") else f"kunder för {scope.get('seller') or scope.get('name') or 'användaren'}",
            "antal_kunder_totalt": total, "kunder": out[:limit],
            "underlag": {"fortnox_senast_hamtat": sync or None, "fortnox_gammalt": old,
                         "ringlista": "Portalens ringlista (kundprofiler, återuppringningar, medföljande kunder)",
                         "leveransdagar": "kundkortet i Fortnox (DELIVERY_DAYS)", "orderstopp": "kundregel → leveransform → standard 11.00 dagen före leverans",
                         "kampanjer": "Portalens kampanjregister, publicerade kampanjer för kundens prislista",
                         "priser": "kundens prislista i Portalens kopia av Fortnox", "lagersaldo": "Används inte – " + CHECK,
                         "produktionsbesked": "Produktionens besked per artikel och leveransvecka (Portalen → Produktionsbesked). Inget besked betyder inte noll."},
            "regler": ["Lagersaldot används inte. Varje artikelförslag ska bekräftas mot tillgången före orderbekräftelse.",
                       "Föreslaget antal är en ordermängd att erbjuda, baserad på kundens vanliga köp och kampanjvillkor.",
                       "Leveransdagen är planerad enligt kundkortet; leveransen bekräftas när tillgången är kontrollerad.",
                       "Verktyget läser bara – inga ordrar skapas och inga samtal loggas."]}
