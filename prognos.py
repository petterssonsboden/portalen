"""Orderprognos för produktionen – förväntad utleverans per artikel och dag, som underlag för produktionsmötet.

Deterministisk och förklarbar (ingen AI). För varje artikel och veckodag:
  bas      = medianen av utlevererat antal samma veckodag de 8 senaste hela veckorna (Fortnox-ordrar, leveransdag = utleverans från fabriken)
  säsong   = förra årets antal i samma kalendervecka / förra årets veckosnitt de 8 veckorna innan (bara om förra året finns; begränsas till 0,3–4)
  prognos  = bas × säsong
  bokat    = det som redan ligger i order för dagen
  att räkna med = det största av prognos och bokat
Varje rad visar hur många av de 8 veckorna som hade försäljning, så att osäkra artiklar syns.
Prognosen ändrar ingenting och skickar ingenting till Fortnox.
"""
import statistics
from collections import defaultdict
from datetime import date, timedelta

srv = None
WEEKS = 8
WD = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"]
PERMS = ("forecast", "mgmt_view", "manage_stock", "calls_admin", "manage_users")


def init(server_module, c):
    global srv
    srv = server_module


def _monday(d):
    return d - timedelta(days=d.weekday())


def done_rule():
    """Regeln för när en order är klar (samma som lageravdraget, Fortnox → Försäljning): "klar" = inte Ej klar (hänglåset borta), "faktura" = fakturerad."""
    try:
        import fortnox
        return fortnox._get("sales_rule") or "klar"
    except Exception:
        return "klar"


def _lines(c, lo, hi, skip, open_only=False):
    """(leveransdag, artikel, antal) för ordrar som inte är makulerade.
    open_only: ordrar som redan är klara för fakturering räknas inte – de är plockade och dragna från lagret (Mattias 2026-12-07).
    En order räknas som klar först när dess rader är hämtade (rows_fetched), annars vet vi inte om den är Ej klar."""
    out = []
    cond = ""
    if open_only:
        try:
            cols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
        except Exception:
            cols = set()
        if done_rule() == "faktura" and "invoice_ref" in cols:
            cond = " AND COALESCE(o.invoice_ref,'') IN ('','0')"
        elif {"not_completed", "rows_fetched"} <= cols:
            cond = " AND NOT (o.rows_fetched=1 AND o.not_completed=0)"
    for r in c.execute("SELECT o.delivery_date d, r.article_number a, SUM(COALESCE(r.ordered,0)) q FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc "
                       "WHERE o.cancelled=0 AND o.delivery_date>=? AND o.delivery_date<=? AND r.article_number<>''" + cond + " GROUP BY 1, 2", (lo.isoformat(), hi.isoformat())):
        if r["a"] not in skip and r["q"]:
            try:
                out.append((date.fromisoformat(r["d"]), r["a"], r["q"]))
            except (TypeError, ValueError):
                pass
    return out


def build(c, today=None, offset=1, _inner=False):
    today = today or date.today()
    offset = max(0, min(4, int(offset)))
    wk = _monday(today) + timedelta(weeks=offset)          # veckan prognosen gäller
    days = [wk + timedelta(days=i) for i in range(7)]
    this_mon = _monday(today)
    hist_lo, hist_hi = this_mon - timedelta(weeks=WEEKS), this_mon - timedelta(days=1)   # 8 senaste hela veckorna
    try:
        import insikter
        skip = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        skip = set()
    arts = {r["article_number"]: (r["description"], r["unit"] or "") for r in c.execute("SELECT article_number, description, unit FROM fx_articles")}

    hist = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))   # artikel -> veckodag -> veckans måndag -> antal
    for d, a, q in _lines(c, hist_lo, hist_hi, skip):
        hist[a][d.weekday()][_monday(d)] += q
    booked = defaultdict(lambda: defaultdict(float))
    for d, a, q in _lines(c, wk, days[-1], skip, open_only=True):
        booked[a][d.weekday()] += q
    # förra året: samma kalendervecka och de 8 veckorna innan den
    iy, iw, _ = wk.isocalendar()
    try:
        ly_wk = date.fromisocalendar(iy - 1, iw, 1)
    except ValueError:
        ly_wk = date.fromisocalendar(iy - 1, 52, 1)
    ly_week, ly_prev = defaultdict(float), defaultdict(float)
    for d, a, q in _lines(c, ly_wk - timedelta(weeks=WEEKS), ly_wk + timedelta(days=6), skip):
        if d >= ly_wk:
            ly_week[a] += q
        else:
            ly_prev[a] += q
    has_ly = bool(ly_week or ly_prev)
    mondays = [this_mon - timedelta(weeks=k) for k in range(1, WEEKS + 1)]

    rows = []
    for a in set(hist) | set(booked):
        name, unit = arts.get(a, (a, ""))
        factor, ly_w, why = 1.0, None, ""
        if a in ly_week or a in ly_prev:
            ly_w = ly_week.get(a, 0.0)
            avg = ly_prev.get(a, 0.0) / WEEKS
            if avg > 0:
                raw = ly_w / avg
                factor = max(0.3, min(4.0, raw))
                why = f"förra året v{iw}: {ly_w:g} mot snitt {avg:.1f} veckorna innan" + (" (begränsad)" if factor != raw else "")
        per, tot_f, tot_b, tot_n, active = [], 0.0, 0.0, 0.0, set()
        for i in range(7):
            vals = [hist[a][i].get(m, 0.0) for m in mondays]
            active |= {m for m in mondays if hist[a][i].get(m)}
            base = statistics.median(vals) if any(vals) else 0.0
            if base == 0 and sum(1 for v in vals if v) >= 3:   # säljs var annan vecka e.d. – medianen blir 0, använd snittet
                base = sum(vals) / len(vals)
            f = base * factor
            b = booked[a].get(i, 0.0)
            per.append({"base": round(base, 1), "forecast": round(f, 1), "booked": round(b, 1), "need": round(max(f, b), 1),
                        "weeks": sum(1 for v in vals if v)})
            tot_f += f; tot_b += b; tot_n += max(f, b)
        if tot_n <= 0:
            continue
        n = len(active)
        rows.append({"article": a, "name": name, "unit": unit, "days": per, "forecast": round(tot_f, 1), "booked": round(tot_b, 1), "need": round(tot_n, 1),
                     "weeks_active": n, "confidence": "hög" if n >= 6 else "medel" if n >= 3 else "låg",
                     "season": round(factor, 2), "season_why": why, "ly_week": ly_w,
                     "new": n == 0})
    rows.sort(key=lambda r: -r["need"])
    if _inner:
        return {"days": days, "rows": rows}
    # Kampanjer som ligger aktiva i Lagersaldo den veckan – visas på raden, läggs inte på behovet automatiskt
    try:
        import kampanj
        camps = kampanj.for_forecast(c, wk, today)
    except Exception:
        camps = {}
    try:  # VIP=true och PACK_SIZE på artikelkortet (Mattias 2026-12-07): viktiga varor märks, backar räknas för styckvaror
        import signage
        flags = signage.article_flags(c)
    except Exception:
        flags = {}
    for r in rows:
        r["campaign"] = camps.get(r["article"])
        f = flags.get(r["article"]) or {}
        r["vip"], r["pack"] = bool(f.get("vip")), f.get("pack")
    listed = {r["article"] for r in rows}
    camp_only = [{"article": a, "name": arts.get(a, (a, ""))[0], "unit": arts.get(a, (a, ""))[1], **v} for a, v in camps.items() if a not in listed]
    # Det som väntas lämna lagret FÖRE perioden satserna ska täcka: från i dag fram till veckans start (kommande veckor),
    # och för innevarande vecka räknas bara behovet från i dag – det som redan gått ut är redan draget från lagret.
    before, remain = defaultdict(float), None
    for k in range(offset):
        w = build(c, today, k, _inner=True)
        for r in w["rows"]:
            before[r["article"]] += sum(d["need"] for dt, d in zip(w["days"], r["days"]) if dt >= today)
    if offset == 0:
        remain = {r["article"]: sum(d["need"] for dt, d in zip(days, r["days"]) if dt >= today) for r in rows}
    batches = _batches(c, rows, before, remain)
    last_order = c.execute("SELECT MAX(order_date) FROM fx_orders").fetchone()[0]
    return {"week": iw, "year": iy, "from": wk.isoformat(), "to": days[-1].isoformat(), "offset": offset,
            "days": [{"date": d.isoformat(), "wd": WD[d.weekday()]} for d in days],
            "show_weekend": any(r["days"][5]["need"] or r["days"][6]["need"] for r in rows),
            "rows": rows, "recipes": batches, "campaign_articles": len(camps), "campaign_only": camp_only, "history": {"from": hist_lo.isoformat(), "to": hist_hi.isoformat(), "weeks": WEEKS}, "has_last_year": has_ly,
            "last_order": last_order,
            "notes": [f"Bas = medianen av samma veckodag de {WEEKS} senaste hela veckorna ({hist_lo.isoformat()} – {hist_hi.isoformat()}), räknat på leveransdag (utleverans från fabriken).",
                      "Säsong = förra årets antal samma kalendervecka delat med förra årets veckosnitt de 8 veckorna innan." if has_ly else
                      "Säsongsjustering saknas: det finns inga ordrar från samma vecka förra året i Portalen än.",
                      "Att räkna med = det största av prognos och det som redan är bokat i order. Antal i artikelns Fortnox-enhet.",
                      "Bokat = ordrar som inte är makulerade och inte klara för fakturering. En order som är klar (hänglåset borta) räknas inte, den är redan plockad.",
                      "Satser: behovet räknas om till kg per recept (artikelns vikt × antal). Är lagret live (Fortnox → Försäljning → Dra av sålda artiklar automatiskt) dras färdigvarulagret av per artikel – lagret i dag minus det som väntas gå ut före veckan; annars dras inget av. Resten delas med vad en sats ger. En sats = receptet så som det är inskrivet (summan av ingredienserna) minus tillverkningslättnaden.",
                      "Behovet i satser visas utan avrundning (två decimaler). Kolumnen Tillverka är ett förslag: närmaste halva sats uppåt. Ingenting avrundas i det som sparas.",
                      "Kampanj: artiklar som ligger på en aktiv kampanj i Portalen den veckan är märkta med kedja och rabatt. Bredvid står vad som brukar säljas på kampanjorder per kampanjvecka. Det läggs inte på behovet automatiskt – ta ställning på mötet.",
                      "Nya kunder och helgdagar som inte fanns förra året syns inte i prognosen – justera för hand på mötet."]}


def stock_live():
    """Lagret räknas som live först när "Dra av sålda artiklar automatiskt" är ikryssad (Fortnox → Försäljning).
    Innan dess stämmer inte saldona på färdigvaror och får inte dras av från behovet (Mattias 2026-12-07)."""
    try:
        import fortnox
        return bool(fortnox.sales_on())
    except Exception:
        return False


def _stock(c):
    """Färdigvarulager per Fortnox-artikel i SÅLDA enheter: lagersaldo / antal lagerenheter per såld enhet. Minussaldo räknas som 0.
    None om lagret inte är live."""
    if not stock_live():
        return None
    out = defaultdict(float)
    try:
        for r in c.execute("SELECT fx_article, quantity, fx_factor FROM items WHERE active=1 AND fx_article IS NOT NULL AND fx_article<>''"):
            out[r["fx_article"]] += max(0.0, r["quantity"] or 0) / (r["fx_factor"] or 1)
    except Exception:
        return None   # lagret saknar koppling till Fortnox-artiklar
    return out


def _batches(c, rows, before=None, remain=None):
    """Räknar om prognosen till satser per recept (Mattias 2026-12-07: "vi gör våra korvar i hela eller halva satser").
    Artikel → recept via receptets Fortnox-koppling (r_recipe_fx). Vikt per såld enhet: kg-artikel = 1, inskriven vikt på
    kopplingen, Fortnox vikt eller vikten i benämningen (samma regel som receptkalkylen, recipes._unit_kg).
    En sats ger receptets summa × (1 − lättnad %). Inget avrundas; "batches" är ett förslag (närmaste halva sats uppåt).
    Returnerar None om receptregistret saknas."""
    try:
        import math
        import recipes
        # En sats = receptet så som det är inskrivet, dvs. summan av receptets rader (Mattias 2026-12-07).
        # Fältet "standardsatsvikt" på receptet används bara om receptet saknar rader.
        links = c.execute("SELECT l.recipe_id, l.article_number, l.kg, l.kg_set, a.unit, a.description, a.raw, r.name, r.batch_weight AS std_weight, r.reduction, "
                          "(SELECT SUM(COALESCE(x.weight,0)) FROM r_lines x WHERE x.recipe_id=r.id) AS line_sum "
                          "FROM r_recipe_fx l JOIN r_recipes r ON r.id=l.recipe_id LEFT JOIN fx_articles a ON a.article_number=l.article_number ORDER BY l.recipe_id").fetchall()
    except Exception:
        return None
    by_art, multi = {}, set()
    for l in links:
        if l["article_number"] in by_art:
            multi.add(l["article_number"])   # artikeln ligger på flera recept – räknas på det första och flaggas
            continue
        by_art[l["article_number"]] = l
    rec, no_link, no_kg = {}, [], []
    stock, before = _stock(c), before or {}
    for r in rows:
        l = by_art.get(r["article"])
        if not l:
            no_link.append({"article": r["article"], "name": r["name"], "need": r["need"], "unit": r["unit"]})
            continue
        kg, src = recipes._unit_kg({"unit": l["unit"], "kg": l["kg"], "kg_set": l["kg_set"], "raw": l["raw"], "description": l["description"]})
        if not kg:
            no_kg.append({"article": r["article"], "name": r["name"], "need": r["need"], "unit": r["unit"], "recipe": l["name"]})
            continue
        x = rec.setdefault(l["recipe_id"], {"recipe_id": l["recipe_id"], "name": l["name"], "batch_weight": l["line_sum"] or l["std_weight"] or 0,
                                            "batch_source": "receptet" if l["line_sum"] else "standardsatsvikt" if l["std_weight"] else "", "std_weight": l["std_weight"] or 0,
                                            "reduction": l["reduction"] or 0,
                                            "days": [0.0] * 7, "kg": 0.0, "booked_kg": 0.0, "stock_kg": 0.0, "net_kg": 0.0, "articles": []})
        for i, d in enumerate(r["days"]):
            x["days"][i] += d["need"] * kg
        need = r["need"] if remain is None else remain.get(r["article"], 0.0)   # innevarande vecka: bara det som är kvar att leverera
        st = stock.get(r["article"]) if stock is not None else None             # None = artikeln finns inte i lagret
        avail = max(0.0, st - before.get(r["article"], 0.0)) if st is not None else 0.0
        used = min(avail, need)
        x["kg"] += need * kg
        x["booked_kg"] += (r.get("booked") or 0) * kg     # det som redan ligger på order (ej klara ordrar) under veckan
        x["stock_kg"] += used * kg
        x["net_kg"] += (need - used) * kg
        x["articles"].append({"article": r["article"], "name": r["name"], "need": need, "unit": r["unit"], "kg_per_unit": kg, "kg_source": src,
                              "kg": need * kg, "booked": r.get("booked") or 0, "stock": st, "before": before.get(r["article"], 0.0), "stock_used": used, "net": need - used,
                              "confidence": r["confidence"], "shared": r["article"] in multi, "campaign": r.get("campaign"), "vip": bool(r.get("vip")), "pack": r.get("pack")})
    out = []
    for x in rec.values():
        y = x["batch_weight"] * (1 - x["reduction"] / 100)
        x["yield_kg"] = y
        # inget avrundas här (Mattias 2026-12-07) – sidan väljer antal decimaler. round(…, 6) tar bara bort flyttalsbrus.
        x["days"] = [round(v, 6) for v in x["days"]]
        for k in ("kg", "booked_kg", "stock_kg", "net_kg"):
            x[k] = round(x[k], 6)
        for a in x["articles"]:   # andel av en sats per artikel – artiklarna sprutas var för sig i korvsprutan (Mattias 2026-12-07)
            a["batches_exact"] = round(a["net"] * a["kg_per_unit"] / y, 6) if y > 0 else None
        if y > 0:
            exact = x["net_kg"] / y
            x["batches_exact"] = round(exact, 6)
            x["batches"] = math.ceil(exact * 2 - 1e-9) / 2          # förslag: närmaste halva sats uppåt
            x["surplus_kg"] = round(x["batches"] * y - x["net_kg"], 6)
        else:
            x["batches_exact"] = x["batches"] = x["surplus_kg"] = None   # satsvikt saknas på receptet
        out.append(x)
    out.sort(key=lambda x: -x["net_kg"])
    return {"recipes": out, "has_stock": stock is not None, "remaining_only": remain is not None, "no_link": no_link, "no_kg": no_kg, "linked_articles": sum(len(x["articles"]) for x in out)}


def backtest(c, weeks=8, today=None):
    """Backtest (te-backtest): hur väl hade prognosen träffat de senaste hela veckorna?
    För varje vecka V räknas prognosen om som den hade sett ut veckan före (samma regler som build, offset 1, bara historik före V-1)
    och jämförs med det som faktiskt levererades i V (ordrar som inte är makulerade, leveransdag). Jämförelse: "förra veckan rakt av"
    = samma veckodag i den senaste hela veckan som var känd när prognosen gjordes (V-2).
    Avvikelse per artikel = summan av |prognos − utfall| per dag / summan av utfall (WAPE). Enheter blandas aldrig: allt räknas per artikel.
    Bara prognosdelen jämförs – "bokat" kan inte återskapas i efterhand. Ändrar ingenting och skickar ingenting."""
    today = today or date.today()
    weeks = max(2, min(26, int(weeks or 8)))
    this_mon = _monday(today)
    try:
        import insikter
        skip = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        skip = set()
    arts = {r["article_number"]: (r["description"], r["unit"] or "") for r in c.execute("SELECT article_number, description, unit FROM fx_articles")}

    def actual(lo):
        out = defaultdict(lambda: [0.0] * 7)
        for d, a, q in _lines(c, lo, lo + timedelta(days=6), skip):
            out[a][d.weekday()] += q
        return out

    acc = defaultdict(lambda: {"f": 0.0, "a": 0.0, "err": 0.0, "nerr": 0.0, "weeks": 0, "better": 0, "worse": 0})
    out_weeks = []
    for k in range(weeks, 0, -1):
        wk = this_mon - timedelta(weeks=k)
        fc = {r["article"]: [d["forecast"] for d in r["days"]] for r in build(c, today=wk - timedelta(days=7), offset=1, _inner=True)["rows"]}
        act, naive = actual(wk), actual(wk - timedelta(weeks=2))
        wapes, nwapes, better, worse, n = [], [], 0, 0, 0
        for a in set(fc) | set(act):
            f, x, nv = fc.get(a, [0.0] * 7), act.get(a, [0.0] * 7), naive.get(a, [0.0] * 7)
            err = sum(abs(f[i] - x[i]) for i in range(7))
            nerr = sum(abs(nv[i] - x[i]) for i in range(7))
            s = acc[a]
            s["f"] += sum(f); s["a"] += sum(x); s["err"] += err; s["nerr"] += nerr
            if sum(x) > 0:
                s["weeks"] += 1
                n += 1
                wapes.append(err / sum(x)); nwapes.append(nerr / sum(x))
                if err < nerr:
                    better += 1; s["better"] += 1
                elif err > nerr:
                    worse += 1; s["worse"] += 1
        iy, iw, _ = wk.isocalendar()
        out_weeks.append({"week": iw, "year": iy, "from": wk.isoformat(), "to": (wk + timedelta(days=6)).isoformat(), "articles": n,
                          "median_dev": round(statistics.median(wapes), 3) if wapes else None,
                          "naive_median_dev": round(statistics.median(nwapes), 3) if nwapes else None,
                          "better_pct": round(100 * better / (better + worse)) if better + worse else None})
    rows = []
    for a, s in acc.items():
        if not s["a"] and not s["f"]:
            continue
        name, unit = arts.get(a, (a, ""))
        rows.append({"article": a, "name": name, "unit": unit, "forecast": round(s["f"], 1), "actual": round(s["a"], 1),
                     "dev": round(s["err"] / s["a"], 3) if s["a"] else None,
                     "naive_dev": round(s["nerr"] / s["a"], 3) if s["a"] else None,
                     "bias": round((s["f"] - s["a"]) / s["a"], 3) if s["a"] else None,
                     "weeks": s["weeks"], "better": s["better"], "worse": s["worse"]})
    rows.sort(key=lambda r: (r["actual"] == 0, -r["weeks"], r["name"]))
    sold = [r for r in rows if r["actual"]]
    tot_better = sum(r["better"] for r in sold); tot_cmp = sum(r["better"] + r["worse"] for r in sold)
    return {"weeks": out_weeks, "rows": rows, "n_weeks": weeks,
            "summary": {"articles": len(sold),
                        "median_dev": round(statistics.median([r["dev"] for r in sold]), 3) if sold else None,
                        "naive_median_dev": round(statistics.median([r["naive_dev"] for r in sold]), 3) if sold else None,
                        "better_pct": round(100 * tot_better / tot_cmp) if tot_cmp else None,
                        "over": sum(1 for r in sold if r["bias"] > 0), "under": sum(1 for r in sold if r["bias"] < 0)},
            "notes": [f"Varje vecka räknas prognosen om så som den hade sett ut veckan före (Nästa vecka), med samma regler som i dag och bara ordrar med leveransdag före den veckan.",
                      "Utfall = det som levererades enligt ordrarna i Portalen (inte makulerade, leveransdag). Ordrarna räknas som de ser ut i dag – ändringar i efterhand syns inte.",
                      "Avvikelse = summan av skillnaden prognos − utfall per dag (utan tecken) delat med veckans utfall, per artikel. 0 % = exakt rätt varje dag.",
                      "Jämförelse = att i stället ha tagit samma dag i senaste hela veckan rakt av. Bättre = prognosen hamnade närmare utfallet än jämförelsen.",
                      "Bara prognosdelen jämförs. Det som var bokat i order när prognosen gjordes går inte att återskapa i efterhand.",
                      "Kampanjer, nya kunder och helgdagar läggs inte på prognosen automatiskt – stora avvikelser de veckorna är väntade."]}


def api(h, u):
    with srv.db_lock:
        out = build(srv.db(), offset=h.query.get("vecka") or 1)
    h.send_json(out)


def api_backtest(h, u):
    """Prognosens träffsäkerhet: prognosen räknas om för de senaste hela veckorna och jämförs med det som faktiskt levererades (bara läsning)."""
    try:
        weeks = int(h.query.get("veckor") or 8)
    except (TypeError, ValueError):
        return h.send_json({"error": "Ogiltigt antal veckor"}, 400)
    with srv.db_lock:
        out = backtest(srv.db(), weeks=weeks)
    h.send_json(out)


ROUTES = [("GET", r"/api/prognos", api, PERMS),
          ("GET", r"/api/prognos/backtest", api_backtest, PERMS)]
