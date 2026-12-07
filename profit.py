"""Petterssons Profit Intelligence – bruttovinst och lönsamhet (steg 1).

Allt räknas deterministiskt ur data som redan finns:
  * Fakturerad försäljning per rad (Fortnox kundfakturor, netto exkl. moms, krediter avdragna) – sales.article_lines.
  * Kostnad per såld enhet, i prioritetsordning:
      1. Receptkalkyl  – lagerpriset som räknas fram ur godkänt recept (recipes.refresh_finished_prices, items.price_calc).
      2. Lagerpris     – manuellt lagerpris på lagerartikel kopplad till Fortnox-artikeln × antal lagerenheter per såld enhet.
      3. Fortnox inköpspris – fältet Inköpspris på Fortnox-artikeln.
    Saknas alla tre räknas artikeln inte in i bruttovinsten (andelen visas som täckning). Vi gissar aldrig en kostnad.
Bruttovinsten här är en KALKYLERAD bruttovinst (försäljning − kalkylkostnad), inte den redovisade bruttovinsten i bokföringen.

Inget ändrar priser, prislistor, recept eller produktionsplaner. Simuleringar sparas inte och påverkar inget.
Känsligt: kräver behörigheten "profit" och visas aldrig på informationsskärmar eller i kundportalen.
"""
import json
import statistics
from collections import defaultdict
from datetime import date, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS profit_opps (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  current TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL DEFAULT '',
  effect_month REAL, effect_year REAL,
  basis TEXT NOT NULL DEFAULT '',
  uncertainty TEXT NOT NULL DEFAULT '',
  risk TEXT NOT NULL DEFAULT '',
  effort TEXT NOT NULL DEFAULT '',
  owner TEXT NOT NULL DEFAULT '',
  priority TEXT NOT NULL DEFAULT 'medel',
  status TEXT NOT NULL DEFAULT 'ny',
  follow_up TEXT NOT NULL DEFAULT '',
  actual_year REAL,
  actual_note TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT
);
CREATE TABLE IF NOT EXISTS profit_log (
  id INTEGER PRIMARY KEY, at TEXT, who TEXT, opp_id INTEGER, what TEXT
);
"""

STATUSES = {"ny": "Ny", "utreds": "Utreds", "beslutad": "Beslutad", "genomförd": "Genomförd", "uppföljd": "Uppföljd", "avfärdad": "Avfärdad"}
DEFAULT_CFG = {"target_margin": None, "spread_pct": 15, "min_qty": 5, "cost_gap_pp": 3}
SIM_KEYS = {"price_pct": "Höjt försäljningspris (%)", "volume_pct": "Ökad försäljningsvolym (%)", "raw_pct": "Ändrat råvarupris (%)",
            "pack_pct": "Ändrad förpackningskostnad (%)", "yield_pct": "Bättre utbyte – mindre råvara (%)", "waste_pct": "Mindre produktionssvinn (%)",
            "overweight_pct": "Minskad övervikt (% av råvaran)", "mix_pct": "Förskjuten mix mot de 20 % mest lönsamma artiklarna (%-enheter av omsättningen)"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    try:
        import notify
        if _check not in notify.CHECKS:
            notify.CHECKS.append(_check)
    except Exception:
        pass


def _t(v, n):
    return str(v if v is not None else "").strip()[:n]


def cfg():
    d = dict(DEFAULT_CFG)
    try:
        d.update(json.loads(srv.get_setting("profit_cfg", "") or "{}"))
    except Exception:
        pass
    return d


def _j(v):
    try:
        x = json.loads(v or "{}")
        return x if isinstance(x, dict) else {}
    except Exception:
        return {}


# ------------------------------------------------------------------ kostnad per såld enhet
def unit_costs(c, at=None):
    """{artikel: {cost, source, label, kind, parts}} – kostnad per såld Fortnox-enhet.
    at=ISO-datum ger lagerpriset som gällde då (prishistoriken), för att följa kostnadsutvecklingen."""
    out = {}
    try:
        rows = c.execute("SELECT id, name, fx_article, price, fx_factor, needs_price, price_calc, price_recipe_id FROM items "
                         "WHERE active=1 AND fx_article IS NOT NULL AND fx_article<>''").fetchall()
    except Exception:
        rows = []
    for r in rows:
        art, f = r["fx_article"], (r["fx_factor"] or 1)
        price = r["price"] or 0
        if at:
            h = c.execute("SELECT price FROM price_history WHERE item_id=? AND ts<=? ORDER BY ts DESC LIMIT 1", (r["id"], at + "T99")).fetchone()
            if not h:
                continue
            price = h[0] or 0
        calc = _j(r["price_calc"])
        if not at and r["price_recipe_id"] and calc.get("per_sold") and not calc.get("error"):
            kg = calc.get("kg") or 0
            parts = {"raw": (calc.get("raw", 0) + calc.get("casing", 0)) * kg, "pack": calc.get("pack", 0) * kg + (calc.get("pack_materials") or 0),
                     "work": calc.get("work", 0) * kg, "other": calc.get("other", 0) * kg}
            out[art] = {"cost": calc["per_sold"], "source": "recipe", "label": f"Receptkalkyl: {calc.get('recipe', '')}", "kind": "standardkostnad", "parts": parts, "_p": 1}
        elif price > 0 and (at or not r["needs_price"]) and (art not in out or out[art]["_p"] > 2):
            out[art] = {"cost": price * f, "source": "stock", "label": f"Lagerpris: {r['name']}" + (f" × {f:g}" if f != 1 else ""),
                        "kind": "uppskattad", "parts": None, "_p": 2}
    if not at:
        for art, pp in c.execute("SELECT article_number, purchase_price FROM fx_articles WHERE purchase_price>0"):
            if art not in out:
                out[art] = {"cost": pp, "source": "fortnox", "label": "Fortnox inköpspris", "kind": "uppskattad", "parts": None, "_p": 3}
    return out


# ------------------------------------------------------------------ analys
def _window(today):
    return (today - timedelta(days=365)).isoformat(), today.isoformat()


def analyze(c, today=None):
    import sales
    today = today or date.today()
    lo, hi = _window(today)
    C = cfg()
    rows = [r for r in sales.article_lines(c) if lo < r[0] <= hi]
    first = min((r[0] for r in rows), default=hi)
    days = max(30, (date.fromisoformat(hi) - date.fromisoformat(first)).days + 1)
    ann = 365 / days if days < 365 else 1.0  # kortare historik räknas upp till helår (märks i underlaget)
    names = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    cname = {}
    for x in sales.invoices(c):
        cname[x["cn"]] = x["name"] or x["cn"]
    groups = sales.groups(c)
    costs = unit_costs(c)
    A = defaultdict(lambda: {"rev": 0.0, "qty": 0.0, "cust": defaultdict(lambda: [0.0, 0.0]), "rev90": 0.0, "qty90": 0.0})
    K = defaultdict(lambda: {"rev": 0.0, "rev_known": 0.0, "cost": 0.0, "docs": set(), "arts": set()})
    d90 = (today - timedelta(days=90)).isoformat()
    for d, cn, art, qty, val, acc, doc in rows:
        a = A[art]
        a["rev"] += val; a["qty"] += qty
        a["cust"][cn][0] += qty; a["cust"][cn][1] += val
        if d > d90:
            a["rev90"] += val; a["qty90"] += qty
        k = K[cn]
        k["rev"] += val; k["docs"].add(doc); k["arts"].add(art)
        if art in costs:
            k["rev_known"] += val; k["cost"] += costs[art]["cost"] * qty
        names.setdefault(art, art)
    arts = []
    for art, a in A.items():
        co = costs.get(art)
        it = {"article": art, "name": names.get(art, art), "group": groups.get(art, ""), "rev": a["rev"] * ann, "qty": a["qty"] * ann,
              "price": a["rev"] / a["qty"] if a["qty"] else None, "customers": len(a["cust"])}
        if co:
            it.update(cost_unit=co["cost"], cost_source=co["source"], cost_label=co["label"], cost_kind=co["kind"],
                      cost=co["cost"] * a["qty"] * ann)
            it["gp"] = it["rev"] - it["cost"]
            it["margin"] = it["gp"] / it["rev"] if it["rev"] > 0 else None
        arts.append(it)
    arts.sort(key=lambda x: -x["rev"])
    tot = sum(x["rev"] for x in arts)
    known = [x for x in arts if "gp" in x]
    rk = sum(x["rev"] for x in known)
    gp = sum(x["gp"] for x in known)
    total = {"rev": tot, "rev_known": rk, "coverage": rk / tot if tot else 0, "gp_known": gp, "margin_known": gp / rk if rk else None,
             "cost_known": rk - gp, "articles": len(arts), "articles_known": len(known), "from": first, "to": hi, "days": days, "annualized": ann != 1,
             "sources": {s: sum(1 for x in known if x["cost_source"] == s) for s in ("recipe", "stock", "fortnox")}}
    total["explain"] = _explain(known, A, costs, ann, rk, gp)
    custs = []
    for cn, k in K.items():
        g = k["rev_known"] - k["cost"]
        custs.append({"customer": cn, "name": cname.get(cn, cn), "rev": k["rev"] * ann, "rev_known": k["rev_known"] * ann, "gp_known": g * ann,
                      "margin": g / k["rev_known"] if k["rev_known"] > 0 else None, "coverage": k["rev_known"] / k["rev"] if k["rev"] else 0,
                      "invoices": len(k["docs"]), "avg_invoice": k["rev"] / len(k["docs"]) if k["docs"] else 0, "articles": len(k["arts"])})
    custs.sort(key=lambda x: -x["rev"])
    opps = _opportunities(c, A, arts, costs, cname, ann, C, today)
    return {"total": total, "articles": arts, "customers": custs, "opportunities": opps["list"], "potential": opps["potential"],
            "cfg": C, "today": hi}


def _explain(known, A, costs, ann, rk, gp):
    """Återkoppling [11] "Varifrån kommer bruttomarginalen?" – samma siffror som översikten, uppdelade så att det går att
    se vad som drar ned marginalen. Bara summor av redan beräknade värden; inga nya antaganden."""
    by = {}
    for s in ("recipe", "stock", "fortnox"):
        xs = [x for x in known if x["cost_source"] == s]
        r = sum(x["rev"] for x in xs)
        g = sum(x["gp"] for x in xs)
        by[s] = {"articles": len(xs), "rev": r, "cost": r - g, "gp": g, "margin": g / r if r else None, "share": r / rk if rk else 0}
    # receptkalkylens delar (kr per år för sålda enheter): råvara inkl. tarm, förpackning, arbete (schablon i receptet), övrigt material
    parts = {"raw": 0.0, "pack": 0.0, "work": 0.0, "other": 0.0}
    for x in known:
        co = costs.get(x["article"])
        if co and co.get("parts"):
            q = A[x["article"]]["qty"] * ann
            for k in parts:
                parts[k] += (co["parts"].get(k) or 0) * q
    neg = [x for x in known if x["gp"] < 0]
    nr, ng = sum(x["rev"] for x in neg), sum(x["gp"] for x in neg)
    neg.sort(key=lambda x: x["gp"])
    return {"by_source": by, "recipe_parts": parts,
            "margin_ex_work": (gp + parts["work"]) / rk if rk else None,
            "negative": {"count": len(neg), "rev": nr, "gp": ng,
                         "margin_without": (gp - ng) / (rk - nr) if rk - nr > 0 else None,
                         "top": [{"article": x["article"], "name": x["name"], "rev": x["rev"], "gp": x["gp"], "price": x["price"],
                                  "cost_unit": x["cost_unit"], "cost_label": x["cost_label"]} for x in neg[:10]]}}


def _owners(c, today):
    try:
        import insikter
        return insikter._owners(c, today)
    except Exception:
        return {}


def _opportunities(c, A, arts, costs, cname, ann, C, today):
    """Tre typer, var och en med beräkningsunderlag. Dubbelräkning undviks: per artikel räknas bara den största av
    (prisspridning summerat över kunder, målmarginal, kostnadsutveckling) in i den totala potentialen."""
    own = _owners(c, today)
    out = []
    by = {x["article"]: x for x in arts}
    pct, minq = (C.get("spread_pct") or 15) / 100, C.get("min_qty") or 5
    # 1. kunder med ovanligt lågt pris jämfört med andra kunder på samma artikel
    for art, a in A.items():
        pr = {cn: v / q for cn, (q, v) in a["cust"].items() if q >= minq and v > 0}
        if len(pr) < 3:
            continue
        med = statistics.median(pr.values())
        for cn, p in pr.items():
            if p < med * (1 - pct):
                q = a["cust"][cn][0] * ann
                eff = (med - p) * q
                out.append({"key": f"spread:{art}:{cn}", "kind": "spread", "article": art, "customer": cn,
                            "title": f"{cname.get(cn, cn)} betalar {round((1 - p / med) * 100)} % under mittenpriset för {by[art]['name']}",
                            "target": f"Kund {cn} {cname.get(cn, cn)} · artikel {art}",
                            "current": f"{p:.2f} kr/enhet mot mittenpriset {med:.2f} kr bland {len(pr)} kunder",
                            "action": "Se över kundens pris och rabatt vid nästa prisdiskussion",
                            "effect_year": eff, "basis": f"({med:.2f} − {p:.2f}) kr × {q:,.0f} enheter/år, oförändrad volym".replace(",", " "),
                            "uncertainty": "medel – kunden kan ha avtal eller volympris", "risk": "Kunden kan minska volymen vid prishöjning",
                            "effort": "låg", "owner": own.get(cn, "")})
    # 2. artiklar under målmarginal (bara om målet är satt – vi hittar inte på ett mål)
    tm = C.get("target_margin")
    if tm:
        tm = float(tm) / 100
        for x in arts:
            if x.get("margin") is not None and x["margin"] < tm and x["qty"] > 0 and x.get("price"):
                need = x["cost_unit"] / (1 - tm)
                eff = (need - x["price"]) * x["qty"]
                out.append({"key": f"margin:{x['article']}", "kind": "margin", "article": x["article"], "customer": "",
                            "title": f"{x['name']} har {x['margin'] * 100:.1f} % marginal – målet är {tm * 100:.0f} %",
                            "target": f"Artikel {x['article']}", "current": f"Snittpris {x['price']:.2f} kr, kostnad {x['cost_unit']:.2f} kr ({x['cost_label']})",
                            "action": f"Pris för målmarginal: {need:.2f} kr/enhet – eller sänk kostnaden",
                            "effect_year": eff, "basis": f"({need:.2f} − {x['price']:.2f}) kr × {x['qty']:,.0f} enheter/år, oförändrad volym".replace(",", " "),
                            "uncertainty": "hög om kostnaden är uppskattad" if x["cost_kind"] != "standardkostnad" else "medel",
                            "risk": "Volymen kan minska vid prishöjning", "effort": "medel", "owner": ""})
    # 3. kostnaden har stigit mer än priset senaste året
    then = unit_costs(c, at=(today - timedelta(days=365)).isoformat())
    lo2, hi2 = (today - timedelta(days=455)).isoformat(), (today - timedelta(days=365)).isoformat()
    import sales
    old = defaultdict(lambda: [0.0, 0.0])
    for d, cn, art, qty, val, acc, doc in sales.article_lines(c):
        if lo2 < d <= hi2:
            old[art][0] += qty; old[art][1] += val
    gap = (C.get("cost_gap_pp") or 3) / 100
    for x in arts:
        art = x["article"]
        if art not in costs or art not in then or then[art]["cost"] <= 0 or old[art][0] <= 0 or A[art]["qty90"] <= 0:
            continue
        c0, c1 = then[art]["cost"], costs[art]["cost"]
        p0, p1 = old[art][1] / old[art][0], A[art]["rev90"] / A[art]["qty90"]
        dc, dp = c1 / c0 - 1, p1 / p0 - 1
        if dc - dp > gap and c1 > c0:
            need = p0 * c1 / c0
            eff = (need - p1) * x["qty"]
            if eff > 0:
                out.append({"key": f"costtrend:{art}", "kind": "costtrend", "article": art, "customer": "",
                            "title": f"{x['name']}: kostnaden +{dc * 100:.1f} %, priset {dp * 100:+.1f} % på ett år",
                            "target": f"Artikel {art}", "current": f"Kostnad {c0:.2f} → {c1:.2f} kr, pris {p0:.2f} → {p1:.2f} kr",
                            "action": f"Pris som behåller fjolårets marginal i procent: {need:.2f} kr/enhet",
                            "effect_year": eff, "basis": f"({need:.2f} − {p1:.2f}) kr × {x['qty']:,.0f} enheter/år; pris = snitt senaste 90 d mot samma 90 d i fjol".replace(",", " "),
                            "uncertainty": "medel", "risk": "Volymen kan minska vid prishöjning", "effort": "medel", "owner": ""})
    # dubbelräkning: per artikel räknas den största åtgärdstypen
    per = defaultdict(lambda: defaultdict(float))
    for o in out:
        per[o["article"]][o["kind"]] += o["effect_year"]
    potential = sum(max(v.values()) for v in per.values())
    for o in out:
        kinds = [k for k in per[o["article"]] if k != o["kind"]]
        o["overlap"] = bool(kinds)
        o["effect_month"] = o["effect_year"] / 12
        o["priority"] = "hög" if o["effect_year"] >= 50000 else "medel" if o["effect_year"] >= 10000 else "låg"
    out.sort(key=lambda o: -o["effect_year"])
    return {"list": out, "potential": potential}


# ------------------------------------------------------------------ simulering
def simulate(a, p):
    """Deterministisk simulering på artiklar med känd kostnad. Påverkar ingenting i verkligheten.
    Scenarier: konservativ = halva de angivna förändringarna, realistisk = som angivet, offensiv = 1,5 gånger."""
    known = [x for x in a["articles"] if "gp" in x and x["rev"] > 0]
    rev = sum(x["rev"] for x in known)
    raw = pack = work = 0.0
    for x in known:
        co = x["cost"]
        parts = x.get("_parts")  # andelar ur receptkalkylen
        if parts:
            s = sum(parts.values()) or 1
            raw += co * parts["raw"] / s; pack += co * parts["pack"] / s; work += co * (parts["work"] + parts["other"]) / s
        else:
            raw += co  # inköpt vara/okänd fördelning: hela kostnaden räknas som varukostnad
    base = {"rev": rev, "cost": raw + pack + work, "gp": rev - raw - pack - work}
    base["margin"] = base["gp"] / rev if rev else None
    if p.get("target_rev") and a["total"]["rev"]:
        p = dict(p, volume_pct=(float(p["target_rev"]) / a["total"]["rev"] - 1) * 100)
    # mix: flytta mix_pct %-enheter av omsättningen från de minst till de mest lönsamma artiklarna (efter marginal)
    srt = sorted(known, key=lambda x: x["margin"])
    n = max(1, len(srt) // 5)
    m_hi = (sum(x["gp"] for x in srt[-n:]) / sum(x["rev"] for x in srt[-n:])) if srt else 0
    m_lo = (sum(x["gp"] for x in srt[:n]) / sum(x["rev"] for x in srt[:n])) if srt else 0

    def run(f):
        g = lambda k: float(p.get(k) or 0) / 100 * f
        vol = 1 + g("volume_pct")
        r = rev * (1 + g("price_pct")) * vol
        rawf = (1 + g("raw_pct")) * (1 - g("yield_pct")) * (1 - g("waste_pct")) * (1 - g("overweight_pct"))
        cost = raw * rawf * vol + pack * (1 + g("pack_pct")) * vol + work * vol
        gp = r - cost + rev * vol * g("mix_pct") * (m_hi - m_lo)
        return {"rev": r, "cost": r - gp, "gp": gp, "margin": gp / r if r else None, "d_rev": r - base["rev"], "d_gp": gp - base["gp"]}

    return {"base": base, "scenarios": {"konservativ": run(0.5), "realistisk": run(1.0), "offensiv": run(1.5)},
            "scope": {"articles": len(known), "coverage": a["total"]["coverage"], "raw": raw, "pack": pack, "work": work},
            "params": p, "assumptions": [
                "Bara artiklar med känd kostnad ingår (se täckning).",
                "Artiklar utan receptkalkyl: hela kostnaden räknas som varukostnad och påverkas av råvarupris, utbyte, svinn och övervikt.",
                "Arbete och övrigt följer volymen (rörlig kostnad). Fasta kostnader ingår inte – resultat efter fasta kostnader kräver bokföringen.",
                "Prishöjning antas inte påverka volymen – ange volymförändringen själv.",
                "Frakt- och batchstorlek kan inte simuleras än: kostnadsunderlag saknas."]}


# ------------------------------------------------------------------ underlag
def inventory(c, a):
    q = lambda sql, *x: (c.execute(sql, x).fetchone() or [0])[0] or 0
    t = a["total"]
    inv_rows = q("SELECT COUNT(*) FROM fx_cinvoices WHERE cancelled=0 AND rows_fetched=1")
    inv_all = q("SELECT COUNT(*) FROM fx_cinvoices WHERE cancelled=0")
    s = t["sources"]
    st = lambda ok, part=False: "finns" if ok else ("delvis" if part else "saknas")
    try:
        import costsup
        _cs = costsup.summary(c)
    except Exception:
        _cs = {"el": 0, "frakt": 0}
    return [
        {"what": "Nettoomsättning", "status": st(inv_rows > 0 and inv_rows == inv_all, inv_rows > 0), "source": "Fortnox kundfakturor med rader",
         "detail": f"{inv_rows} av {inv_all} fakturor har rader hämtade"},
        {"what": "Varukostnad (redovisning)", "status": "saknas", "source": "Fortnox bokföring (kontoklass 4)",
         "detail": "Kräver behörigheten Bokföring i Fortnox-kopplingen – se beslutskön"},
        {"what": "Kalkylerad varukostnad per artikel", "status": st(t["coverage"] > 0.9, t["coverage"] > 0),
         "source": "Receptkalkyl → lagerpris → Fortnox inköpspris", "detail": f"{t['coverage'] * 100:.0f} % av omsättningen · {s['recipe']} receptkalkyl, {s['stock']} lagerpris, {s['fortnox']} Fortnox inköpspris"},
        {"what": "Råvarukostnad", "status": st(False, s["recipe"] > 0), "source": "Recept + lagerpriser + leverantörsfakturor",
         "detail": f"{s['recipe']} artiklar med receptkalkyl; {q('SELECT COUNT(*) FROM fx_sinvoice_rows')} leverantörsfakturarader"},
        {"what": "Kryddor, tillsatser, tarm", "status": st(False, s["recipe"] > 0), "source": "Receptkalkylen", "detail": "Ingår i receptets råvaror och tarmkostnad"},
        {"what": "Förpackning och etiketter", "status": st(False, s["recipe"] > 0), "source": "Recept: förpackningskostnad + kopplat material", "detail": ""},
        {"what": "Produktionsutbyte / viktförlust", "status": st(False, s["recipe"] > 0), "source": "Receptets reduktion (%)", "detail": "Standardvärde i receptet, inte uppmätt per batch"},
        {"what": "Direkt personalkostnad", "status": st(False, s["recipe"] > 0), "source": "Recept: arbetskostnad per kg (schablon)", "detail": "Faktisk tid per batch saknas"},
        {"what": "Maskinkostnad", "status": "saknas", "source": "–", "detail": "Behöver timkostnad per maskin – se beslutskön"},
        {"what": "Energikostnad", "status": "delvis" if _cs["el"] else "saknas", "source": "Leverantörsfakturor (el) + fördelningsnyckel",
         "detail": f"{_cs['el']} elleverantörer utpekade under fliken El och frakt – visas per månad, inte fördelad på artiklar" if _cs["el"] else "Peka ut elleverantörerna under fliken El och frakt"},
        {"what": "Fraktkostnad", "status": "delvis", "source": "Fakturerad frakt finns; kostnaden finns i leverantörsfakturor",
         "detail": f"{_cs['frakt']} transportörer utpekade under fliken El och frakt – visas per månad, inte fördelad på kunder" if _cs["frakt"] else "Peka ut transportörerna under fliken El och frakt"},
        {"what": "Övervikt i färdigförpackningar", "status": "saknas", "source": "Våg/etikettskrivare", "detail": "Kräver vågdata per förpackning eller batch"},
        {"what": "Svinn och kassation", "status": "saknas", "source": "Lagerrörelser/kassationslogg", "detail": "Kan registreras i lagret när Warehouse-modulen byggs"},
        {"what": "Reklamationer och returer", "status": "delvis", "source": "Kreditfakturor i Fortnox", "detail": "Orsak saknas – registreras i Quality"},
        {"what": "Prislistor och kundpriser", "status": st(q("SELECT COUNT(*) FROM fx_prices") > 0), "source": "Fortnox prislistor", "detail": f"{q('SELECT COUNT(*) FROM fx_prices')} prisrader"},
        {"what": "Kampanjer", "status": "saknas", "source": "–", "detail": "Kampanjperioder och rabatter behöver registreras"},
    ]


# ------------------------------------------------------------------ signal för säljare (beslut d-profit-access = signal)
SIGNAL_TEXT = {"green": "Lönsam – når målmarginalen", "yellow": "Under målmarginalen", "red": "Säljs under kalkylerad kostnad"}
_sig_cache = {"t": 0.0, "by": {}, "target": None}


def seller_signals(c, today=None, max_age=600):
    """{artikel: "green"|"yellow"|"red"} – bara nivån, aldrig belopp, kostnad eller marginal.
    Grön = kalkylerad marginal senaste 12 mån når målmarginalen (satt av Mattias under Lönsamhet → Inställningar).
    Gul = positiv marginal men under målet. Röd = säljs under kalkylerad kostnad.
    Ingen signal när kostnaden är okänd. Utan satt målmarginal visas bara röd – vi hittar aldrig på ett mål."""
    import time
    if today is None and time.time() - _sig_cache["t"] < max_age:
        return _sig_cache["by"]
    import sales
    today = today or date.today()
    lo, hi = _window(today)
    tm = cfg().get("target_margin")
    costs = unit_costs(c)
    rev, cost = defaultdict(float), defaultdict(float)
    for d, cn, art, qty, val, acc, doc in sales.article_lines(c):
        if lo < d <= hi and art in costs:
            rev[art] += val
            cost[art] += costs[art]["cost"] * qty
    out = {}
    for art, r in rev.items():
        if r <= 0:
            continue
        m = (r - cost[art]) / r
        if m < 0:
            out[art] = "red"
        elif tm:
            out[art] = "green" if m >= tm / 100 else "yellow"
    _sig_cache.update(t=time.time(), by=out, target=tm)
    return out


def signal_clear():
    _sig_cache["t"] = 0.0


# ------------------------------------------------------------------ API
def _analysis():
    with srv.db_lock:
        c = srv.db()
        a = analyze(c)
        a["inventory"] = inventory(c, a)
        saved = {r["key"]: dict(r) for r in c.execute("SELECT * FROM profit_opps")}
    for o in a["opportunities"]:
        if o["key"] in saved:
            o["saved"] = {k: saved[o["key"]][k] for k in ("id", "status", "owner")}
    return a


def api_overview(h, u):
    a = _analysis()
    for x in a["articles"]:
        x.pop("_parts", None)
    a["statuses"] = STATUSES
    a["sim_keys"] = SIM_KEYS
    a["opportunities"] = a["opportunities"][:300]
    return a


def api_simulate(h, u):
    b = h.body() or {}
    p = {k: b.get(k) for k in list(SIM_KEYS) + ["target_rev"] if b.get(k) not in (None, "")}
    with srv.db_lock:
        c = srv.db()
        a = analyze(c)
        costs = unit_costs(c)
    for x in a["articles"]:
        co = costs.get(x["article"])
        if co and co.get("parts"):
            x["_parts"] = co["parts"]
    return simulate(a, p)


def _log(c, u, oid, what):
    c.execute("INSERT INTO profit_log(at,who,opp_id,what) VALUES(?,?,?,?)", (srv.now(), u["username"], oid, what))


def api_list(h, u):
    with srv.db_lock:
        c = srv.db()
        rows = [dict(r) for r in c.execute("SELECT * FROM profit_opps ORDER BY CASE status WHEN 'avfärdad' THEN 2 WHEN 'uppföljd' THEN 1 ELSE 0 END, effect_year DESC")]
    done = [r for r in rows if r["status"] in ("genomförd", "uppföljd")]
    return {"items": rows, "statuses": STATUSES, "sum": {
        "open_year": sum(r["effect_year"] or 0 for r in rows if r["status"] in ("ny", "utreds", "beslutad")),
        "done_estimated": sum(r["effect_year"] or 0 for r in done), "verified": sum(r["actual_year"] or 0 for r in done if r["actual_year"] is not None)}}


def api_adopt(h, u):
    key = _t((h.body() or {}).get("key"), 200)
    a = _analysis()
    o = next((x for x in a["opportunities"] if x["key"] == key), None)
    if not o:
        raise srv.ApiError(404, "Möjligheten finns inte längre i analysen")
    with srv.db_lock:
        c = srv.db()
        if c.execute("SELECT 1 FROM profit_opps WHERE key=?", (key,)).fetchone():
            raise srv.ApiError(409, "Möjligheten finns redan i förbättringslistan")
        ts = srv.now()
        cur = c.execute("INSERT INTO profit_opps(key,kind,title,target,current,action,effect_month,effect_year,basis,uncertainty,risk,effort,owner,priority,"
                        "status,follow_up,created_at,created_by,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ny',?,?,?,?,?)",
                        (key, o["kind"], o["title"], o["target"], o["current"], o["action"], round(o["effect_month"]), round(o["effect_year"]), o["basis"],
                         o["uncertainty"], o["risk"], o["effort"], o.get("owner", ""), o["priority"], (date.today() + timedelta(days=30)).isoformat(),
                         ts, u["username"], ts, u["username"]))
        _log(c, u, cur.lastrowid, "Lagd i förbättringslistan")
        c.commit()
    return {"ok": True, "id": cur.lastrowid}


def api_create(h, u):
    """Egen förbättring som inte kommer ur analysen (t.ex. från produktionen)."""
    b = h.body() or {}
    title = _t(b.get("title"), 200)
    if not title:
        raise srv.ApiError(400, "Ange en beskrivning")
    ey = b.get("effect_year")
    ey = float(ey) if ey not in (None, "") else None
    with srv.db_lock:
        c = srv.db()
        ts = srv.now()
        cur = c.execute("INSERT INTO profit_opps(key,kind,title,target,action,effect_month,effect_year,basis,owner,status,follow_up,created_at,created_by,updated_at,updated_by) "
                        "VALUES(?,?,?,?,?,?,?,?,?,'ny',?,?,?,?,?)",
                        (f"manual:{ts}:{u['username']}", "manual", title, _t(b.get("target"), 200), _t(b.get("action"), 500),
                         ey / 12 if ey is not None else None, ey, _t(b.get("basis"), 500) or "Manuellt angiven uppskattning", _t(b.get("owner"), 80),
                         _t(b.get("follow_up"), 10), ts, u["username"], ts, u["username"]))
        _log(c, u, cur.lastrowid, "Skapad manuellt")
        c.commit()
    return {"ok": True, "id": cur.lastrowid}


def api_update(h, u, oid):
    b = h.body() or {}
    sets, vals, what = [], [], []
    for k, n in (("owner", 80), ("priority", 10), ("follow_up", 10), ("note", 1000), ("actual_note", 500)):
        if k in b:
            sets.append(f"{k}=?"); vals.append(_t(b[k], n)); what.append(k)
    if "status" in b:
        if b["status"] not in STATUSES:
            raise srv.ApiError(400, "Okänd status")
        sets.append("status=?"); vals.append(b["status"]); what.append(f"status → {STATUSES[b['status']]}")
    if "actual_year" in b:
        v = b["actual_year"]
        sets.append("actual_year=?"); vals.append(float(v) if v not in (None, "") else None); what.append("verkligt utfall")
    if not sets:
        raise srv.ApiError(400, "Inget att ändra")
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM profit_opps WHERE id=?", (oid,)).fetchone():
            raise srv.ApiError(404, "Finns inte")
        c.execute(f"UPDATE profit_opps SET {', '.join(sets)}, updated_at=?, updated_by=? WHERE id=?", (*vals, srv.now(), u["username"], oid))
        _log(c, u, oid, ", ".join(what))
        c.commit()
    return {"ok": True}


def api_cfg(h, u):
    if h.command == "GET":
        return cfg()
    b = h.body() or {}
    d = cfg()
    for k in DEFAULT_CFG:
        if k in b:
            v = b[k]
            d[k] = None if v in (None, "") else float(v)
    if d["target_margin"] is not None and not (0 < d["target_margin"] < 90):
        raise srv.ApiError(400, "Målmarginalen ska vara mellan 0 och 90 %")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key, value) VALUES('profit_cfg', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(d),))
        c.commit()
    signal_clear()
    return d


AI_SYSTEM = ("Du är lönsamhetsanalytiker på Petterssons Charkuteri. Svara på svenska, kort och konkret. Använd ENDAST siffrorna i underlaget – "
             "räkna inte fram nya belopp som inte går att härleda ur underlaget, hitta aldrig på priser, kostnader, gränsvärden eller lagkrav. "
             "Ange för varje förslag vilket underlag det bygger på och hur säkert det är. Påpeka när underlaget saknas (t.ex. täckningen av kända kostnader). "
             "Föreslå aldrig ändringar av godkända recept, livsmedelssäkerhet eller undervikt. Priser ändras aldrig automatiskt – allt är förslag.")


def api_ask(h, u):
    qn = _t((h.body() or {}).get("question"), 600)
    if not qn:
        raise srv.ApiError(400, "Skriv en fråga")
    a = _analysis()
    r0 = lambda v: round(v) if isinstance(v, (int, float)) else v
    pct = lambda v: round(v * 100, 1) if isinstance(v, (int, float)) else None
    known = [x for x in a["articles"] if "gp" in x]
    facts = {"period": f"{a['total']['from']} – {a['total']['to']}", "omsättning_12m": r0(a["total"]["rev"]),
             "andel_med_känd_kostnad_%": pct(a["total"]["coverage"]), "bruttovinst_kända_artiklar": r0(a["total"]["gp_known"]),
             "bruttomarginal_kända_%": pct(a["total"]["margin_known"]), "målmarginal_%": a["cfg"].get("target_margin"),
             "identifierad_potential_per_år_utan_dubbelräkning": r0(a["potential"]),
             "möjligheter": [{"vad": o["title"], "effekt_år": r0(o["effect_year"]), "underlag": o["basis"], "osäkerhet": o["uncertainty"]} for o in a["opportunities"][:25]],
             "lägst_marginal": [{"artikel": x["name"], "marginal_%": pct(x["margin"]), "omsättning": r0(x["rev"]), "kostnadskälla": x["cost_label"]}
                                for x in sorted(known, key=lambda x: x["margin"] if x["margin"] is not None else 9)[:12]],
             "störst_bruttovinst": [{"artikel": x["name"], "bruttovinst": r0(x["gp"]), "marginal_%": pct(x["margin"])} for x in sorted(known, key=lambda x: -x["gp"])[:12]],
             "kunder_lägst_marginal": [{"kund": x["name"], "marginal_%": pct(x["margin"]), "omsättning": r0(x["rev"]), "täckning_%": pct(x["coverage"])}
                                       for x in sorted([k for k in a["customers"] if k["margin"] is not None and k["coverage"] > .5], key=lambda k: k["margin"])[:10]],
             "underlag_som_saknas": [i["what"] for i in a["inventory"] if i["status"] == "saknas"]}
    import insikter
    try:
        ans = insikter._ai_call(f"Fråga: {qn}\n\nUnderlag (beräknat i Lagersaldo, JSON):\n{json.dumps(facts, ensure_ascii=False)}", 1500, AI_SYSTEM)
        err = None
    except srv.ApiError as e:
        ans, err = "", e.msg
    return {"answer": ans, "error": err, "facts": facts}


def _check(c):
    """Påminnelse när en förbättring ska följas upp."""
    import notify
    today = date.today().isoformat()
    keys = set()
    for r in c.execute("SELECT id, title, follow_up FROM profit_opps WHERE status IN ('beslutad','genomförd') AND follow_up<>'' AND follow_up<=?", (today,)):
        k = f"profit:follow:{r['id']}"
        keys.add(k)
        notify.notify("profit", "Följ upp lönsamhetsåtgärd", r["title"], "normal", "profit", link="/admin/lonsamhet#lista",
                      action="Fyll i verkligt utfall eller flytta uppföljningsdatumet.", dedup_key=k, c=c)
    for r in c.execute("SELECT DISTINCT dedup_key FROM notifications WHERE dedup_key LIKE 'profit:follow:%' AND status!='done'").fetchall():
        if r[0] not in keys:
            notify.resolve(r[0], c=c)


def _send(fn):
    def w(h, u, *a):
        h.send_json(fn(h, u, *a))
    w.__name__ = fn.__name__
    return w


ROUTES = [
    ("GET", r"/api/lonsamhet", _send(api_overview), "profit"),
    ("POST", r"/api/lonsamhet/simulera", _send(api_simulate), "profit"),
    ("GET", r"/api/lonsamhet/lista", _send(api_list), "profit"),
    ("POST", r"/api/lonsamhet/lista", _send(api_adopt), "profit"),
    ("POST", r"/api/lonsamhet/lista/egen", _send(api_create), "profit"),
    ("PUT", r"/api/lonsamhet/lista/(\d+)", _send(api_update), "profit"),
    ("GET", r"/api/lonsamhet/installningar", _send(api_cfg), "profit"),
    ("PUT", r"/api/lonsamhet/installningar", _send(api_cfg), "profit"),
    ("POST", r"/api/lonsamhet/fraga", _send(api_ask), "profit"),
]
