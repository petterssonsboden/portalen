"""
Säljinsikter: analys av kundordrarna från Fortnox för att hitta merförsäljning.

- Slutat köpa: kunden köpte artikeln regelbundet men har inte gjort det på länge (jämfört med sitt eget köpintervall).
- Minskar: kundens försäljning de senaste 90 dagarna jämfört med 90 dagarna innan.
- Dags att beställa: kunden brukar beställa med ett visst intervall och det är dags nu.
- Merförsäljning: artiklar som liknande kunder köper men inte den här kunden (artikelbaserad likhet mellan kundgrupper).
- AI: en sammanfattning med säljförslag och mejlutkast via Claude (Anthropic API) – bara om en API-nyckel är inlagd.
  Då skickas sammanställd försäljningsdata för kunden (inte personuppgifter utöver kundnamn) till Anthropic.
"""
import json
import re
import math
import statistics
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

srv = None
_cache = {"key": None, "data": None}


def init(server_module, conn):
    global srv
    srv = server_module
    try:  # emballage 600–610 räknas aldrig (lägg till i sparade regler en gång)
        if not conn.execute("SELECT 1 FROM settings WHERE key='ai_excl_600_v1'").fetchone():
            r = conn.execute("SELECT value FROM settings WHERE key='ai_rules'").fetchone()
            if r:
                d = json.loads(r[0] or "{}")
                if isinstance(d, dict) and "600-610" not in (d.get("exclude_articles") or []):
                    d["exclude_articles"] = list(d.get("exclude_articles") or []) + ["600-610"]
                    conn.execute("UPDATE settings SET value=? WHERE key='ai_rules'", (json.dumps(d, ensure_ascii=False),))
            conn.execute("INSERT INTO settings(key,value) VALUES('ai_excl_600_v1','1')")
            conn.commit()
    except Exception:
        pass


def _get(k, d=""):
    return srv.get_setting("ai_" + k, d)


def _set(**kv):
    with srv.db_lock:
        for k, v in kv.items():
            srv.db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             ("ai_" + k, "" if v is None else str(v)))
        srv.db().commit()


def _d(s):
    try:
        return date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------- sortimentsregler
DEFAULT_RULES = {
    "variants": ["3"],  # 310012 = samma produkt som 10012 (t.ex. B-pack till Willys)
    "exclude_words": ["emballage"],  # artiklar vars benämning innehåller något av orden räknas inte
    "exclude_articles": ["T", "600-610"],  # artikelnummer som inte räknas (t.ex. frakt, emballage) – intervall går bra
    "exclude_zero": True,             # rader med 0 kr räknas inte
    "rules": [
        {"match": "willys", "only": ["31"], "deny": []},
        {"match": "ica, coop", "only": [], "deny": ["31"]},
    ],
}


def get_rules():
    try:
        r = json.loads(srv.get_setting("ai_rules", "") or "null")
    except ValueError:
        r = None
    return r if isinstance(r, dict) else DEFAULT_RULES


def excluder(rules=None):
    """Funktion artikelnr -> True om artikeln inte ska räknas: exakta nummer, intervall (600-610), varianter (3+nr) och ord i namnet."""
    rules = rules or get_rules()
    exact, ranges = set(), []
    for a in rules.get("exclude_articles", DEFAULT_RULES["exclude_articles"]):
        a = str(a).strip().upper()
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", a)
        if m:
            ranges.append((int(m.group(1)), int(m.group(2))))
        elif a:
            exact.add(a)
    variants = [p for p in (rules.get("variants") or []) if p]

    def hit(au):
        if au in exact:
            return True
        return au.isdigit() and any(lo <= int(au) <= hi for lo, hi in ranges)

    def f(art):
        au = str(art or "").strip().upper()
        return hit(au) or any(au.startswith(p) and au[len(p):] in exact for p in variants)  # 310011 om 10011 är dold
    return f


def _terms(v):
    return [t.strip().lower() for t in str(v or "").replace(";", ",").split(",") if t.strip()]


def allowed(rules, cust_number, cust_name, art):
    """Får kunden köpa artikeln enligt sortimentsreglerna? (namnet innehåller ett av orden, eller kundnumret är angivet)"""
    name = (cust_name or "").lower()
    for r in rules.get("rules") or []:
        terms = _terms(r.get("match"))
        if not terms or not any(t == str(cust_number).lower() or t in name for t in terms):
            continue
        only = [p for p in (r.get("only") or []) if p]
        if only and not any(art.startswith(p) for p in only):
            return False
        if any(p and art.startswith(p) for p in (r.get("deny") or [])):
            return False
    return True


MONTHS = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]


def in_season(month, f, t):
    """Är månaden inom säsongen f–t (1–12)? Klarar säsonger över årsskiftet, t.ex. nov–jan."""
    return f <= month <= t if f <= t else (month >= f or month <= t)


def seasons_fn(rules, fam):
    """Produktfamilj -> (från månad, till månad) för artiklar som admin markerat som säsongsvaror."""
    out = {}
    for x in rules.get("seasons") or []:
        try:
            a, f, t = str(x.get("article") or "").strip(), int(x.get("from")), int(x.get("to"))
        except (TypeError, ValueError):
            continue
        if a and 1 <= f <= 12 and 1 <= t <= 12:
            out[fam(a)] = (f, t)
    return out


def family_fn(rules, known):
    """Artikelnummer -> produktfamilj: med variantprefix (t.ex. 31) och resten ett befintligt artikelnummer räknas de som samma produkt."""
    pref = [p for p in (rules.get("variants") or []) if p]

    def fam(art):
        for p in pref:
            if art.startswith(p) and art[len(p):] in known:
                return art[len(p):]
        return art
    return fam


# ---------------------------------------------------------------------------- data
def _load(c):
    """Alla orderrader: (kundnr, kundnamn, datum, artikel, antal, värde) – utom emballage, frakt m.m. enligt inställningarna."""
    rules = get_rules()
    ex_words = [w.lower() for w in rules.get("exclude_words", DEFAULT_RULES["exclude_words"]) if w]
    ex_arts = {a.strip().upper() for a in rules.get("exclude_articles", DEFAULT_RULES["exclude_articles"]) if a.strip()}
    ex_zero = rules.get("exclude_zero", True)
    ex_cust = {str(x) for x in rules.get("hidden_customers") or []}
    variants = [p for p in (rules.get("variants") or []) if p]
    exc = excluder(rules)
    prices = {r[0]: r[1] or 0 for r in c.execute("SELECT article_number, sales_price FROM fx_articles")}
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    rows = []
    for r in c.execute("SELECT o.customer_number, o.customer_name, COALESCE(NULLIF(o.delivery_date,''), o.order_date) AS d, "
                       "r.article_number, r.description, COALESCE(r.delivered, r.ordered, 0) AS q, r.price, r.total "
                       "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND o.rows_fetched=1 AND r.article_number<>''"):
        dt = _d(r["d"])
        if not dt or not r["customer_number"] or str(r["customer_number"]) in ex_cust:
            continue
        q = r["q"] or 0
        if q <= 0:
            continue
        art = r["article_number"]
        desc = f"{r['description'] or ''} {names.get(art) or ''}".lower()
        if "undersättning" in desc or exc(art) or any(w in desc for w in ex_words):
            continue
        # orderradens eget pris/summa (kundens prislista). 0 kr betyder 0 kr – aldrig standardpriset.
        # Bara rader hämtade innan priset sparades (NULL) får standardpriset tills de hämtats om.
        if r["total"] is not None:
            v = r["total"] or (q * r["price"] if r["price"] else 0)
        elif r["price"] is not None:
            v = q * r["price"]
        else:
            v = q * prices.get(art, 0)
        if ex_zero and not v:
            continue
        rows.append((r["customer_number"], r["customer_name"], dt, r["article_number"], q, v or 0))
        names.setdefault(r["article_number"], r["description"] or r["article_number"])
    return rows, names


def analyse(c, today=None, _rows=None):
    """_rows = (rader, artikelnamn) används av backtest: analysen görs då på just de raderna och sparas inte i cachen."""
    if _rows is None:
        rows, anames = _load(c)
        key = (len(rows), max((r[2] for r in rows), default=None), sum(r[5] for r in rows), today, int(time.time() // 120))
        if _cache["key"] == key:
            return _cache["data"]
    else:
        rows, anames = _rows[0], dict(_rows[1])
        key = None
    today = today or date.today()
    rules = get_rules()
    known = set(anames) | {r[3] for r in rows}
    fam = family_fn(rules, known)
    variants = defaultdict(set)  # familj -> artikelnummer
    for a in known:
        variants[fam(a)].add(a)
    sea = seasons_fn(rules, fam)
    off_season = {a for a, (f, t) in sea.items() if not in_season(today.month, f, t)}
    cust_name = {}
    # per kund och produktfamilj (10012 och 310012 räknas som samma produkt)
    ca = defaultdict(lambda: {"dates": set(), "qty": 0.0, "value": 0.0, "last": None, "art": None})
    cust_dates = defaultdict(set)
    cust_val = defaultdict(lambda: {"recent": 0.0, "prev": 0.0, "ly": 0.0, "year": 0.0, "m": 0.0, "pm": 0.0, "lym": 0.0,
                                     "rns": 0.0, "pns": 0.0, "mns": 0.0, "pmns": 0.0})  # ns = utan markerade säsongsvaror
    for cn, name, dt, art, q, v in rows:
        cust_name[cn] = name or cust_name.get(cn) or cn
        x = ca[(cn, fam(art))]
        x["dates"].add(dt); x["qty"] += q; x["value"] += v
        if not x["last"] or dt >= x["last"]:
            x["last"], x["art"] = dt, art  # visa det artikelnummer kunden senast köpte
        cust_dates[cn].add(dt)
        age = (today - dt).days
        cv = cust_val[cn]
        if 0 <= age < 90:
            cv["recent"] += v
        elif 90 <= age < 180:
            cv["prev"] += v
        if 365 <= age < 455:
            cv["ly"] += v
        if 0 <= age < 30:
            cv["m"] += v
        elif 30 <= age < 60:
            cv["pm"] += v
        if fam(art) not in sea:
            if 0 <= age < 90:
                cv["rns"] += v
            elif 90 <= age < 180:
                cv["pns"] += v
            if 0 <= age < 30:
                cv["mns"] += v
            elif 30 <= age < 60:
                cv["pmns"] += v
        if 365 <= age < 395:
            cv["lym"] += v
        if 0 <= age < 365:
            cv["year"] += v

    def interval(ds):
        ds = sorted(ds)
        if len(ds) < 3:
            return None
        gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
        return statistics.median(gaps) if gaps else None

    def is_seasonal(ds):
        """Köps bara vissa månader på året (t.ex. jul) – eller bara en gång för ungefär ett år sedan."""
        ds = sorted(ds)
        months = {d.month for d in ds}
        return (len(months) <= 3 and (ds[-1] - ds[0]).days >= 300) or ((today - ds[-1]).days > 300 and (ds[-1] - ds[0]).days < 70)

    cust_last = {cn: max(ds) for cn, ds in cust_dates.items()}
    cust_int = {cn: interval(ds) for cn, ds in cust_dates.items()}

    # slutat köpa en artikel – men handlar fortfarande annat
    stopped = []
    for (cn, art), x in ca.items():
        iv = interval(x["dates"])
        if not iv or iv > 120 or is_seasonal(x["dates"]) or art in off_season:  # säsongsvaror hanteras under Säsong
            continue
        since = (today - x["last"]).days
        limit = max(45, 2.5 * iv)
        if since > limit and (today - cust_last[cn]).days < limit:
            span = max(30, (max(x["dates"]) - min(x["dates"])).days)
            per_month = x["value"] / span * 30
            if not allowed(rules, cn, cust_name[cn], x["art"]):
                continue
            stopped.append({"customer_number": cn, "customer": cust_name[cn], "article": x["art"], "name": anames.get(x["art"], x["art"]),
                            "last": x["last"].isoformat(), "days": since, "interval": round(iv), "times": len(x["dates"]),
                            "value_month": round(per_month), "qty": round(x["qty"], 2)})
    stopped.sort(key=lambda s: -s["value_month"])

    # säsong: köpte artikeln förra året ungefär nu (från 3 veckor före till 6 veckor efter dagens datum),
    # men inte de senaste 6 veckorna – bra läge att erbjuda igen
    seasonal = []
    lo, hi = today - timedelta(days=365 + 21), today - timedelta(days=365 - 42)
    for (cn, art), x in ca.items():
        ly = [d for d in x["dates"] if lo <= d <= hi]
        if not ly or (today - x["last"]).days <= 42 or not (is_seasonal(x["dates"]) or art in sea):
            continue
        if not allowed(rules, cn, cust_name[cn], x["art"]):
            continue
        lyq = sum(q for k, n, dt, a2, q, v in rows if k == cn and fam(a2) == art and lo <= dt <= hi)
        lyv = sum(v for k, n, dt, a2, q, v in rows if k == cn and fam(a2) == art and lo <= dt <= hi)
        seasonal.append({"customer_number": cn, "customer": cust_name[cn], "article": x["art"], "name": anames.get(x["art"], x["art"]),
                         "ly_dates": sorted(d.isoformat() for d in ly), "ly_qty": round(lyq, 2), "ly_value": round(lyv)})
    seasonal.sort(key=lambda s: -s["ly_value"])

    # kunden har slutat beställa helt
    lost = []
    for cn, ds in cust_dates.items():
        iv = cust_int[cn]
        since = (today - cust_last[cn]).days
        if iv and len(ds) >= 3 and since > max(45, 3 * iv) and since < 400:
            lost.append({"customer_number": cn, "customer": cust_name[cn], "last": cust_last[cn].isoformat(), "days": since,
                         "interval": round(iv), "year_value": round(cust_val[cn]["year"])})
    lost.sort(key=lambda s: -s["year_value"])

    # minskar
    declining = []
    for cn, v in cust_val.items():
        base = v["prev"]
        if base >= 2000 and v["recent"] < base * 0.7 and cn not in {l["customer_number"] for l in lost}:
            declining.append({"customer_number": cn, "customer": cust_name[cn], "recent": round(v["recent"]), "prev": round(base),
                              "change_pct": round((v["recent"] - base) / base * 100), "ly": round(v["ly"])})
    declining.sort(key=lambda s: s["change_pct"])

    # trend per butik i tre jämförelser, sorterat på förändring i kronor
    lost_set = {l["customer_number"] for l in lost}
    # mot perioden innan räknas markerade säsongsvaror bort (de skulle ge falska svängar); mot förra året räknas allt
    TREND_MODES = {"q": ("rns", "pns", 1000), "ly": ("recent", "ly", 1000), "m": ("mns", "pmns", 400), "mly": ("m", "lym", 400)}
    trends = {}
    for mode, (kn, kb, floor) in TREND_MODES.items():
        lst = []
        for cn, v in cust_val.items():
            base, now = v[kb], v[kn]
            if max(base, now) < floor:
                continue
            lst.append({"customer_number": cn, "customer": cust_name[cn], "recent": round(now), "prev": round(base),
                        "diff": round(now - base), "change_pct": round((now - base) / base * 100) if base else None,
                        "lost": cn in lost_set})
        trends[mode] = {"down": sorted((t for t in lst if t["diff"] < 0), key=lambda t: t["diff"])[:20],
                        "up": sorted((t for t in lst if t["diff"] > 0), key=lambda t: -t["diff"])[:20]}
    trend_down, trend_up = trends["q"]["down"], trends["q"]["up"]

    # dags att beställa (enligt kundens eget intervall)
    due = []
    for cn, ds in cust_dates.items():
        iv = cust_int[cn]
        if not iv or len(ds) < 4:
            continue
        since = (today - cust_last[cn]).days
        if iv * 0.9 <= since <= iv * 2:
            due.append({"customer_number": cn, "customer": cust_name[cn], "last": cust_last[cn].isoformat(), "days": since,
                        "interval": round(iv), "year_value": round(cust_val[cn]["year"])})
    due.sort(key=lambda s: -(s["days"] / s["interval"]) * math.log1p(s["year_value"]))

    # merförsäljning: artikelbaserad likhet på kundmängder (senaste året)
    buyers = defaultdict(set)
    bought = defaultdict(set)
    for (cn, art), x in ca.items():
        if (today - x["last"]).days <= 365:
            buyers[art].add(cn); bought[cn].add(art)
    sim = {}
    arts = [a for a, b in buyers.items() if len(b) >= 2]

    def s(a, b):
        k = (a, b) if a < b else (b, a)
        if k not in sim:
            i = len(buyers[a] & buyers[b])
            sim[k] = i / math.sqrt(len(buyers[a]) * len(buyers[b])) if i else 0.0
        return sim[k]

    cross = {}
    for cn, mine in bought.items():
        if not mine:
            continue
        sc = []
        for y in arts:
            if y in mine or y in off_season:  # säsongsvara utanför säsong föreslås inte
                continue
            contrib = sorted(((s(x, y), x) for x in mine), reverse=True)
            score = sum(v for v, _ in contrib[:5])
            if score > 0.15:
                # rätt variant för kunden (t.ex. 310012 till Willys, 10012 till ICA/Coop) – hoppa över om ingen är tillåten
                cands = sorted(variants.get(y) or {y}, key=lambda a: (a != y, a))
                art = next((a for a in cands if allowed(rules, cn, cust_name[cn], a)), None)
                if not art:
                    continue
                sc.append({"article": art, "name": anames.get(art, art), "score": round(score, 3), "buyers": len(buyers[y]),
                           "because": [anames.get(ca[(cn, x)]["art"] or x, x) for v, x in contrib[:2] if v > 0]})
        sc.sort(key=lambda z: -z["score"])
        if sc:
            cross[cn] = sc[:6]
    cross_top = sorted(({"customer_number": cn, "customer": cust_name[cn], **sug[0], "more": len(sug) - 1,
                         "names": [x["name"] for x in sug[:4]],
                         "year_value": round(cust_val[cn]["year"])} for cn, sug in cross.items()),
                       key=lambda z: -(z["score"] * math.log1p(z["year_value"])))

    first = min((r[2] for r in rows), default=None)
    data = {"sea": sea, "stopped": stopped, "seasonal": seasonal, "lost": lost, "declining": declining, "trend_down": trend_down, "trend_up": trend_up, "trends": trends, "due": due, "cross": cross, "cross_top": cross_top,
            "ca": ca, "cust_name": cust_name, "cust_val": cust_val, "cust_int": cust_int, "cust_last": cust_last, "anames": anames,
            "stats": {"rows": len(rows), "customers": len(cust_dates), "articles": len(buyers),
                      "from": first.isoformat() if first else None, "today": today.isoformat()}}
    if key is not None:
        _cache.update(key=key, data=data)
    return data


# ---------------------------------------------------------------------------- träffsäkerhet (te-backtest del 2)
def backtest(c, points=4, step=30, horizon=90, today=None):
    """Backtest (te-backtest del 2): hur ofta har Säljinsikternas flaggor stämt i efterhand?
    För varje mätdag T (senast 'horizon' dagar sedan, sedan var 'step':e dag bakåt) körs samma analys som i dag men bara på
    orderrader med leveransdag t.o.m. T. Sedan jämförs flaggorna med vad kunderna faktiskt gjorde de följande 'horizon' dagarna:
    - Slutat köpa (kund + produkt): stämde = kunden köpte inte produkten igen inom perioden.
    - Har slutat beställa (kund): stämde = ingen order alls inom perioden.
    - Minskar (kund): stämde = försäljningen under perioden låg kvar under 70 % av jämförelseperioden (samma gräns som flaggan).
    Jämförelsegrupp = de som inte flaggades men liknar de flaggade (se notes) – visar om flaggan säger mer än slumpen.
    Bara läsning: ändrar ingenting, ingen AI, inget Fortnox-anrop."""
    today = today or date.today()
    points = max(1, min(12, int(points or 4)))
    rows, anames = _load(c)
    rules = get_rules()
    fam = family_fn(rules, set(anames) | {r[3] for r in rows})
    first = min((r[2] for r in rows), default=None)
    fam_dates = defaultdict(list)    # (kund, produktfamilj) -> köpdatum
    cust_rows = defaultdict(list)    # kund -> (datum, värde)
    for cn, _n, dt, art, _q, v in rows:
        fam_dates[(cn, fam(art))].append(dt)
        cust_rows[cn].append((dt, v))
    KINDS = ("stopped", "lost", "declining")
    tot = {k: {"flagged": 0, "right": 0, "base_n": 0, "base_right": 0} for k in KINDS}
    out_points, latest = [], None
    cuts = [today - timedelta(days=horizon + k * step) for k in range(points)]
    for T in sorted(cuts):
        if not first or (T - first).days < 180:   # för kort historik före mätdagen – analysen säger då inget
            continue
        end = T + timedelta(days=horizon)
        a = analyse(c, today=T, _rows=([r for r in rows if r[2] <= T], anames))

        def next_buy(key):
            later = [d for d in fam_dates.get(key, ()) if T < d <= end]
            return min(later) if later else None

        def sales(cn, lo, hi):
            return sum(v for d, v in cust_rows.get(cn, ()) if lo < d <= hi)

        pt = {"date": T.isoformat(), "to": end.isoformat()}
        lst = {}
        # slutat köpa
        flagged = {(s["customer_number"], fam(s["article"])) for s in a["stopped"]}
        res = []
        for s in a["stopped"]:
            nb = next_buy((s["customer_number"], fam(s["article"])))
            res.append({"customer_number": s["customer_number"], "customer": s["customer"], "name": s["name"], "article": s["article"],
                        "value_month": s["value_month"], "right": nb is None, "next": nb.isoformat() if nb else None})
        base = []
        for (cn, f), x in a["ca"].items():   # jämförelse: regelbundna köp (minst 3 gånger, senast inom 120 dagar) hos kunder som handlat senaste 45 dagarna
            if (cn, f) in flagged or len(x["dates"]) < 3 or not x["last"] or (T - x["last"]).days > 120 or (T - a["cust_last"][cn]).days >= 45:
                continue
            base.append(next_buy((cn, f)) is None)
        pt["stopped"] = _bt_count(res, base); lst["stopped"] = res
        # har slutat beställa
        lost_set = {l["customer_number"] for l in a["lost"]}
        res = [{"customer_number": l["customer_number"], "customer": l["customer"], "year_value": l["year_value"],
                "right": not any(T < d <= end for d, _v in cust_rows[l["customer_number"]]),
                "next": min((d for d, _v in cust_rows[l["customer_number"]] if T < d <= end), default=None)} for l in a["lost"]]
        for r in res:
            r["next"] = r["next"].isoformat() if r["next"] else None
        base = []
        for cn, last in a["cust_last"].items():   # jämförelse: kunder med minst 3 orderdagar och order senaste 90 dagarna
            if cn in lost_set or (T - last).days > 90 or len({d for d, _v in cust_rows[cn] if d <= T}) < 3:
                continue
            base.append(not any(T < d <= end for d, _v in cust_rows[cn]))
        pt["lost"] = _bt_count(res, base); lst["lost"] = res
        # minskar
        dec_set = {x["customer_number"] for x in a["declining"]}
        res = []
        for x in a["declining"]:
            nxt = sales(x["customer_number"], T, end)
            res.append({"customer_number": x["customer_number"], "customer": x["customer"], "prev": x["prev"], "recent": x["recent"],
                        "after": round(nxt), "right": nxt < x["prev"] * 0.7})
        base = []
        for cn, v in a["cust_val"].items():       # jämförelse: kunder med samma lägsta nivå (2 000 kr) som inte flaggades
            if cn in dec_set or cn in lost_set or v["prev"] < 2000:
                continue
            base.append(sales(cn, T, end) < v["prev"] * 0.7)
        pt["declining"] = _bt_count(res, base); lst["declining"] = res
        for k in KINDS:
            for f in ("flagged", "right", "base_n", "base_right"):
                tot[k][f] += pt[k][f]
        out_points.append(pt)
        latest = (T, end, lst)
    summary = {k: {**v, "pct": round(100 * v["right"] / v["flagged"]) if v["flagged"] else None,
                   "base_pct": round(100 * v["base_right"] / v["base_n"]) if v["base_n"] else None} for k, v in tot.items()}
    lat = None
    if latest:
        T, end, lst = latest
        key = {"stopped": lambda r: -r["value_month"], "lost": lambda r: -r["year_value"], "declining": lambda r: -r["prev"]}
        lat = {"date": T.isoformat(), "to": end.isoformat(), **{k: sorted(lst[k], key=key[k])[:30] for k in KINDS}}
    return {"horizon": horizon, "step": step, "points": out_points, "summary": summary, "latest": lat,
            "history_from": first.isoformat() if first else None,
            "notes": [f"Mätdagar: {points} st, var {step}:e dag bakåt från {horizon} dagar sedan. Varje mätdag körs Säljinsikterna som de hade sett ut den dagen – samma regler som i dag, bara ordrar med leveransdag fram till mätdagen.",
                      f"Sedan jämförs flaggorna med vad kunderna faktiskt gjorde de följande {horizon} dagarna (ordrarna som de ser ut i Portalen i dag).",
                      "Slutat köpa stämde = kunden köpte inte produkten igen under perioden. Jämförelse = andra produkter som köpts minst 3 gånger, senast inom 120 dagar före mätdagen, hos kunder som fortfarande handlade (order inom 45 dagar).",
                      "Har slutat beställa stämde = ingen order alls under perioden. Jämförelse = andra kunder med minst 3 orderdagar och en order de senaste 90 dagarna.",
                      "Minskar stämde = försäljningen under perioden låg kvar under 70 % av jämförelseperioden (samma gräns som flaggan). Jämförelse = andra kunder som sålt för minst 2 000 kr under jämförelseperioden.",
                      "Är andelen som stämde klart högre bland de flaggade än i jämförelsegruppen säger flaggan något. Är den ungefär lika säger den inte mer än slumpen.",
                      "Mätdagar med mindre än 180 dagars orderhistorik före räknas inte. Säsongsvaror och dolda kunder/artiklar hanteras som i Säljinsikterna."]}


def _bt_count(res, base):
    return {"flagged": len(res), "right": sum(1 for r in res if r["right"]), "base_n": len(base), "base_right": sum(1 for b in base if b)}


def api_backtest(h, u):
    """Säljinsikternas träffsäkerhet: hur ofta 'Slutat köpa', 'Har slutat beställa' och 'Minskar' har stämt i efterhand (bara läsning)."""
    try:
        points = int(h.query.get("matdagar") or 4)
    except (TypeError, ValueError):
        return h.send_json({"error": "Ogiltigt antal mätdagar"}, 400)
    with srv.db_lock:
        out = backtest(srv.db(), points=points)
    h.send_json(out)


def _customer_detail(c, cn, a=None):
    a = a or analyse(c)
    today = date.fromisoformat(a["stats"]["today"])
    items = []
    for (k, f), x in a["ca"].items():
        if k != cn:
            continue
        art = x["art"] or f
        se = a.get("sea", {}).get(f)
        items.append({"article": art, "family": f, "season": f"{MONTHS[se[0] - 1]}–{MONTHS[se[1] - 1]}" if se else "", "name": a["anames"].get(art, art), "times": len(x["dates"]), "qty": round(x["qty"], 2),
                      "value": round(x["value"]), "last": x["last"].isoformat(), "days": (today - x["last"]).days,
                      "first": min(x["dates"]).isoformat()})
    items.sort(key=lambda i: -i["value"])
    months = defaultdict(float)
    with srv.db_lock:
        for r in c.execute("SELECT substr(COALESCE(NULLIF(o.delivery_date,''), o.order_date),1,7) AS m, SUM(CASE WHEN r.total IS NOT NULL OR r.price IS NOT NULL THEN COALESCE(NULLIF(r.total,0), COALESCE(r.delivered, r.ordered, 0) * COALESCE(r.price, 0)) ELSE COALESCE(r.delivered, r.ordered, 0) * COALESCE(a.sales_price, 0) END) AS v "
                           "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc LEFT JOIN fx_articles a ON a.article_number=r.article_number "
                           "WHERE o.customer_number=? AND o.cancelled=0 GROUP BY m ORDER BY m", (cn,)):
            if r["m"]:
                months[r["m"]] = round(r["v"] or 0)
        cu = c.execute("SELECT name, email, city, phone, price_list FROM fx_customers WHERE customer_number=?", (cn,)).fetchone()
    last24 = []
    d = today.replace(day=1)
    for _ in range(24):
        last24.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    last24.reverse()
    v = a["cust_val"].get(cn, {})
    return {"customer_number": cn, "customer": a["cust_name"].get(cn) or (cu["name"] if cu else cn),
            "email": cu["email"] if cu else "", "city": cu["city"] if cu else "", "phone": cu["phone"] if cu else "", "price_list": (cu["price_list"] or "") if cu else "",
            "last": a["cust_last"][cn].isoformat() if cn in a["cust_last"] else None, "interval": round(a["cust_int"].get(cn) or 0) or None,
            "year_value": round(v.get("year", 0)), "recent": round(v.get("recent", 0)), "prev": round(v.get("prev", 0)), "ly": round(v.get("ly", 0)),
            "months": [{"m": m, "v": months.get(m, 0)} for m in last24], "items": items,
            "stopped": [s for s in a["stopped"] if s["customer_number"] == cn], "suggest": a["cross"].get(cn, []),
            "seasonal": [s for s in a["seasonal"] if s["customer_number"] == cn]}


# ---------------------------------------------------------------------------- kundersättningar
MARK_WORDS = {"korder": ("korder",), "comp": ("kunders", "kundersättning")}


def _mark_articles(c, word, key):
    """Artikelnummer som markerar korder/kundersättning. Bara själva artikeln räknas (artikelnumret eller artikelns namn
    i artikelregistret) – inte fritext på andra orderrader. Plus de artikelnummer som angetts i inställningarna."""
    manual = {a.strip() for a in (_get(key + "_articles") or "").split(",") if a.strip()}
    if manual:  # angivet i inställningarna – då gäller bara de artiklarna
        return manual
    words = MARK_WORDS.get(key, (word,))
    out = set()
    for nr, desc in c.execute("SELECT article_number, description FROM fx_articles"):
        n, d = (nr or "").strip().lower(), (desc or "").strip().lower()
        if any(n == w or d == w or d.startswith(w + " ") for w in words) or (key == "comp" and "kundersättning" in d) or (key == "korder" and "korder" in n):
            out.add(nr)
    for (nr,) in c.execute("SELECT DISTINCT article_number FROM fx_order_rows WHERE article_number<>''"):
        if (nr or "").strip().lower() in words:
            out.add(nr)
    return out


def comp_data(c, today=None):
    """Ordrar med artikeln "Kundersättning" (0 kr). Övriga rader på ordern är det som skickades ut;
    värdet uppskattas med vad kunden senast betalade för artikeln (annars standardpriset)."""
    today = today or date.today()
    marks = _mark_articles(c, "undersättning", "comp")
    if not marks:
        return []
    q = ("SELECT DISTINCT r.doc FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND "
         "r.article_number IN (%s)" % ",".join("?" * len(marks)))
    docs = [r[0] for r in c.execute(q, tuple(marks))]
    std = {r[0]: r[1] or 0 for r in c.execute("SELECT article_number, sales_price FROM fx_articles")}
    names = {r[0]: r[1] for r in c.execute("SELECT article_number, description FROM fx_articles")}
    exc = excluder()
    paid = {}  # (kund, artikel) -> [(datum, pris)]
    if docs:
        for r in c.execute("SELECT o.customer_number, r.article_number, COALESCE(NULLIF(o.delivery_date,''), o.order_date) d, r.price "
                           "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND r.price>0"):
            paid.setdefault((r[0], r[1]), []).append((r[2], r[3]))
    out = []
    for doc in docs:
        o = c.execute("SELECT customer_number, customer_name, COALESCE(NULLIF(delivery_date,''), order_date) d FROM fx_orders WHERE doc=?", (doc,)).fetchone()
        dt = _d(o["d"]) if o else None
        if not dt:
            continue
        note, items, value = [], [], 0.0
        for r in c.execute("SELECT article_number, description, COALESCE(NULLIF(delivered,0), ordered, 0) q, price FROM fx_order_rows WHERE doc=?", (doc,)):
            desc = r["description"] or ""
            if r["article_number"] in marks:
                if desc and desc.lower().strip() != "kundersättning":
                    note.append(desc)
                continue
            if not r["article_number"]:
                if desc.strip():
                    note.append(desc.strip())
                continue
            if exc(r["article_number"]) or "emballage" in desc.lower():
                continue
            qty = r["q"] or 0
            pr = [p for d, p in sorted(paid.get((o["customer_number"], r["article_number"]), [])) if d <= o["d"]]
            unit = pr[-1] if pr else std.get(r["article_number"], 0)
            val = qty * (r["price"] if r["price"] else unit)
            value += val
            items.append({"article": r["article_number"], "name": names.get(r["article_number"]) or desc or r["article_number"],
                          "qty": round(qty, 2), "value": round(val)})
        out.append({"doc": doc, "date": dt.isoformat(), "customer_number": o["customer_number"], "customer": o["customer_name"] or o["customer_number"],
                    "items": items, "value": round(value), "note": " · ".join(note)[:300]})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def comp_summary(lst, today=None):
    today = today or date.today()
    m, y = today.strftime("%Y-%m"), str(today.year)
    pm = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    agg = lambda f: {"count": sum(1 for x in lst if f(x)), "value": round(sum(x["value"] for x in lst if f(x)))}
    return {"month": agg(lambda x: x["date"][:7] == m), "prev_month": agg(lambda x: x["date"][:7] == pm),
            "year": agg(lambda x: x["date"][:4] == y), "last_year": agg(lambda x: x["date"][:4] == str(today.year - 1)),
            "last_year_to_date": agg(lambda x: x["date"][:4] == str(today.year - 1) and x["date"][5:] <= today.isoformat()[5:]),
            "total": len(lst)}


def compensations(h, u):
    """Kundersättningar från databasen, filtrerade på period (from/to), kund och artikel."""
    today = date.today()
    qs = getattr(h, "query", {}) or {}
    f, t = _d(qs.get("from") or "") or date(today.year, 1, 1), _d(qs.get("to") or "") or today
    kund, art = (qs.get("kund") or "").strip(), (qs.get("art") or "").strip()
    with srv.db_lock:
        alla = comp_data(srv.db(), today)
    if qs.get("from") == "all":
        f = _d(min((x["date"] for x in alla), default=today.isoformat()))
    lst = [x for x in alla if f.isoformat() <= x["date"] <= t.isoformat()
           and (not kund or x["customer_number"] == kund) and (not art or any(i["article"] == art for i in x["items"]))]
    # per månad i perioden
    per_m, d = {}, f.replace(day=1)
    while d <= t:
        per_m[d.strftime("%Y-%m")] = {"m": d.strftime("%Y-%m"), "count": 0, "value": 0}
        d = (d + timedelta(days=32)).replace(day=1)
    per_y, per_c, per_a = {}, {}, {}
    for x in lst:
        if x["date"][:7] in per_m:
            per_m[x["date"][:7]]["count"] += 1; per_m[x["date"][:7]]["value"] += x["value"]
        y = per_y.setdefault(x["date"][:4], {"year": x["date"][:4], "count": 0, "value": 0}); y["count"] += 1; y["value"] += x["value"]
        cc = per_c.setdefault(x["customer_number"], {"customer_number": x["customer_number"], "customer": x["customer"], "count": 0, "value": 0})
        cc["count"] += 1; cc["value"] += x["value"]
        for i in x["items"]:
            aa = per_a.setdefault(i["article"], {"article": i["article"], "name": i["name"], "count": 0, "qty": 0, "value": 0})
            aa["count"] += 1; aa["qty"] += i["qty"]; aa["value"] += i["value"]
    # samma period förra året (för jämförelse)
    try:
        lf, lt = f.replace(year=f.year - 1), t.replace(year=t.year - 1)
    except ValueError:
        lf, lt = f - timedelta(days=365), t - timedelta(days=365)
    ly = [x for x in alla if lf.isoformat() <= x["date"] <= lt.isoformat()
          and (not kund or x["customer_number"] == kund) and (not art or any(i["article"] == art for i in x["items"]))]
    custs = {}
    for x in alla:
        custs[x["customer_number"]] = x["customer"]
    arts = {}
    for x in alla:
        for i in x["items"]:
            arts[i["article"]] = i["name"]
    with srv.db_lock:
        cm = srv.db()
        marks = [{"article": a, "name": (cm.execute("SELECT description FROM fx_articles WHERE article_number=?", (a,)).fetchone() or [""])[0]}
                 for a in sorted(_mark_articles(cm, "undersättning", "comp"))]
    h.send_json({"from": f.isoformat(), "to": t.isoformat(), "count": len(lst), "value": round(sum(x["value"] for x in lst)),
                 "articles_used": marks, "setting": _get("comp_articles"),
                 "ly_count": len(ly), "ly_value": round(sum(x["value"] for x in ly)),
                 "summary": comp_summary(alla, today), "months": list(per_m.values())[-36:],
                 "years": sorted(per_y.values(), key=lambda v: v["year"], reverse=True),
                 "customers": sorted(per_c.values(), key=lambda v: (-v["count"], -v["value"]))[:30],
                 "articles": sorted(per_a.values(), key=lambda v: (-v["count"], -v["value"]))[:30],
                 "list": lst[:200],
                 "all_customers": sorted(({"customer_number": k, "customer": v} for k, v in custs.items()), key=lambda x: x["customer"].lower()),
                 "all_articles": sorted(({"article": k, "name": v} for k, v in arts.items()), key=lambda x: x["name"].lower())})


# ---------------------------------------------------------------------------- säljare (korder)
def korder_data(c):
    """Ordrar med artikeln Korder. Säljaren = Vår referens på ordern. Värde = orderns rader exkl. moms (utom korder-raden)."""
    marks = _mark_articles(c, "korder", "korder")
    if not marks:
        return []
    q = ("SELECT DISTINCT r.doc FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND "
         "r.article_number IN (%s)" % ",".join("?" * len(marks)))
    docs = [r[0] for r in c.execute(q, tuple(marks))]
    std = {r[0]: r[1] or 0 for r in c.execute("SELECT article_number, sales_price FROM fx_articles")}
    exc = excluder()
    import crm
    rmap = crm.ref_map(c)
    out = []
    for doc in docs:
        o = c.execute("SELECT customer_number, customer_name, order_date, delivery_date, our_ref FROM fx_orders WHERE doc=?", (doc,)).fetchone()
        dt = _d(o["order_date"] or o["delivery_date"]) if o else None
        if not dt:
            continue
        value, n = 0.0, 0
        for r in c.execute("SELECT article_number, description, COALESCE(NULLIF(delivered,0), ordered, 0) q, price, total FROM fx_order_rows WHERE doc=?", (doc,)):
            if not r["article_number"] or r["article_number"] in marks \
                    or exc(r["article_number"]) or "emballage" in (r["description"] or "").lower():
                continue
            if r["total"] is not None:
                value += r["total"] or (r["q"] or 0) * (r["price"] or 0)
            elif r["price"] is not None:
                value += (r["q"] or 0) * r["price"]
            else:
                value += (r["q"] or 0) * std.get(r["article_number"], 0)
            n += 1
        out.append({"doc": doc, "date": dt.isoformat(), "seller": (rmap.get(crm._norm(o["our_ref"]), o["our_ref"].strip()) if o["our_ref"].strip() else "") if o["our_ref"] is not None else None,
                    "customer_number": o["customer_number"], "customer": o["customer_name"] or o["customer_number"],
                    "value": round(value), "rows": n})
    out.sort(key=lambda x: (x["date"], x["doc"]), reverse=True)
    return out


def sellers(h, u):
    today = date.today()
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        alla = korder_data(srv.db())
        marks = sorted(_mark_articles(srv.db(), "korder", "korder"))
        n_orders = srv.db().execute("SELECT COUNT(*) FROM fx_orders").fetchone()[0]
    first = min((x["date"] for x in alla), default=today.isoformat())
    f = _d(qs.get("from") or "") or today.replace(day=1)
    if qs.get("from") == "all":
        f = _d(first)
    t = _d(qs.get("to") or "") or today
    who = qs.get("saljare") or ""
    name = lambda x: x["seller"] if x["seller"] else ("(ingen referens)" if x["seller"] == "" else "(hämtas…)")
    lst = [x for x in alla if f.isoformat() <= x["date"] <= t.isoformat() and (not who or name(x) == who)]
    per_s = {}
    for x in lst:
        s_ = per_s.setdefault(name(x), {"seller": name(x), "count": 0, "value": 0, "days": set(), "customers": set()})
        s_["count"] += 1; s_["value"] += x["value"]; s_["days"].add(x["date"]); s_["customers"].add(x["customer_number"])
    workdays = sum(1 for i in range((t - f).days + 1) if (f + timedelta(days=i)).weekday() < 5) or 1
    sl = []
    for s_ in per_s.values():
        sl.append({"seller": s_["seller"], "count": s_["count"], "value": round(s_["value"]), "avg": round(s_["value"] / s_["count"]) if s_["count"] else 0,
                   "days": len(s_["days"]), "per_day": round(s_["count"] / len(s_["days"]), 1) if s_["days"] else 0,
                   "per_workday": round(s_["count"] / workdays, 1), "customers": len(s_["customers"])})
    sl.sort(key=lambda v: -v["value"])
    names = [v["seller"] for v in sl]
    # per dag (om perioden är kort) annars per månad, per säljare
    by_day = (t - f).days <= 62
    keyf = (lambda x: x["date"]) if by_day else (lambda x: x["date"][:7])
    buckets = []
    if by_day:
        d = f
        while d <= t:
            buckets.append(d.isoformat()); d += timedelta(days=1)
    else:
        d = f.replace(day=1)
        while d <= t:
            buckets.append(d.strftime("%Y-%m")); d = (d + timedelta(days=32)).replace(day=1)
    grid = {k: {n: {"count": 0, "value": 0} for n in names} for k in buckets}
    for x in lst:
        g = grid.get(keyf(x))
        if g is not None:
            g[name(x)]["count"] += 1; g[name(x)]["value"] += x["value"]
    try:
        lf, lt = f.replace(year=f.year - 1), t.replace(year=t.year - 1)
    except ValueError:
        lf, lt = f - timedelta(days=365), t - timedelta(days=365)
    ly = [x for x in alla if lf.isoformat() <= x["date"] <= lt.isoformat() and (not who or name(x) == who)]
    h.send_json({"from": f.isoformat(), "to": t.isoformat(), "by_day": by_day, "count": len(lst), "value": round(sum(x["value"] for x in lst)),
                 "ly_count": len(ly), "ly_value": round(sum(x["value"] for x in ly)), "first": first, "workdays": workdays,
                 "sellers": sl, "buckets": [{"k": k, **{"s": grid[k]}} for k in buckets][-400:], "names": names,
                 "all_sellers": sorted({name(x) for x in alla}), "articles": marks, "orders_in_db": n_orders, "total_all": len(alla),
                 "setting": _get("korder_articles"), "pending": sum(1 for x in alla if x["seller"] is None),
                 "list": lst[:300]})


def seller_trends(h, u):
    """Trend per säljare (Vår referens): försäljning i perioden mot perioden innan / samma period förra året.
    basis=all: alla ordrar · basis=korder: bara korder."""
    today = date.today()
    qs = getattr(h, "query", {}) or {}
    basis = qs.get("basis") or "all"
    attr = qs.get("attr") or "owner"   # owner = ansvarig säljare (kundfördelningen), ref = Vår referens på ordern
    import crm
    rules = get_rules()
    exc = excluder(rules)
    ex_words = [w.lower() for w in rules.get("exclude_words", DEFAULT_RULES["exclude_words"]) if w]
    hidden = {str(x) for x in rules.get("hidden_customers") or []}
    lo = (today - timedelta(days=456)).isoformat()
    W = {"r": (0, 90), "p": (90, 180), "ly": (365, 455), "m": (0, 30), "pm": (30, 60), "lym": (365, 395)}
    with srv.db_lock:
        c = srv.db()
        comp = {x["doc"] for x in comp_data(c, today)}
        kdocs = {x["doc"] for x in korder_data(c)} if basis == "korder" else None
        std = {r[0]: r[1] or 0 for r in c.execute("SELECT article_number, sales_price FROM fx_articles")}
        rows = c.execute("SELECT o.doc, o.customer_number, o.our_ref, COALESCE(NULLIF(o.order_date,''), o.delivery_date) d, r.article_number, "
                         "r.description, COALESCE(NULLIF(r.delivered,0), r.ordered, 0) q, r.price, r.total "
                         "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND r.article_number<>'' "
                         "AND COALESCE(NULLIF(o.order_date,''), o.delivery_date) >= ?", (lo,)).fetchall()
        pending = c.execute("SELECT COUNT(*) FROM fx_orders WHERE our_ref IS NULL AND cancelled=0 AND COALESCE(NULLIF(order_date,''), delivery_date) >= ?", (lo,)).fetchone()[0]
        own, rmap, sysr = crm.owners(c), crm.ref_map(c), crm.system_refs()
    acc = defaultdict(lambda: {k: 0.0 for k in W} | {k + "_n": set() for k in W})
    for r in rows:
        if r["doc"] in comp or (kdocs is not None and r["doc"] not in kdocs) or str(r["customer_number"]) in hidden:
            continue
        art, desc = r["article_number"], (r["description"] or "").lower()
        if exc(art) or any(w in desc for w in ex_words) or not r["q"] or r["q"] <= 0:
            continue
        v = r["total"] if r["total"] is not None else (r["q"] * r["price"] if r["price"] is not None else r["q"] * std.get(art, 0))
        if not v:
            continue
        dt = _d(r["d"])
        if not dt:
            continue
        age = (today - dt).days
        ref = (r["our_ref"] or "").strip()
        if attr == "owner" and r["customer_number"] in own:
            seller = own[r["customer_number"]]
        else:
            seller = crm.seller_for_order(ref, r["customer_number"], rmap, own, sysr) if ref else ("(hämtas…)" if r["our_ref"] is None else "(ingen referens)")
        a = acc[seller]
        for k, (f, t) in W.items():
            if f <= age < t:
                a[k] += v; a[k + "_n"].add(r["doc"])
    MODES = {"q": ("r", "p"), "ly": ("r", "ly"), "m": ("m", "pm"), "mly": ("m", "lym")}
    out = {}
    for mode, (kn, kb) in MODES.items():
        lst = []
        for s_, a in acc.items():
            now, base = a[kn], a[kb]
            if not now and not base:
                continue
            lst.append({"seller": s_, "recent": round(now), "prev": round(base), "diff": round(now - base),
                        "change_pct": round((now - base) / base * 100) if base else None,
                        "orders": len(a[kn + "_n"]), "orders_prev": len(a[kb + "_n"])})
        out[mode] = sorted(lst, key=lambda x: -x["recent"])
    h.send_json({"trends": out, "pending": pending, "basis": basis, "attr": attr, "assigned": len(own)})


# ---------------------------------------------------------------------------- rabatter
def discounts(h, u):
    """Rabatt mot kundens ordinarie pris (priset i kundens prislista i Fortnox, med kvantitetspriser) per kund, säljare,
    artikel och månad. Betalt = orderradens summa efter radrabatt. Finns inte artikeln i kundens prislista används
    standardprislistan (A) och sist artikelns grundpris. Rader med 0 kr, kundersättningar, korder och dolda artiklar räknas inte."""
    today = date.today()
    qs = getattr(h, "query", {}) or {}
    f = _d(qs.get("from") or "") or date(today.year, 1, 1)
    t = _d(qs.get("to") or "") or today
    kund, who = (qs.get("kund") or "").strip(), (qs.get("saljare") or "").strip()
    rules = get_rules()
    exc = excluder(rules)
    ex_words = [w.lower() for w in rules.get("exclude_words", DEFAULT_RULES["exclude_words"]) if w]
    hidden = {str(x) for x in rules.get("hidden_customers") or []}
    with srv.db_lock:
        c = srv.db()
        std = {r[0]: (r[1] or 0, r[2] or "") for r in c.execute("SELECT article_number, sales_price, description FROM fx_articles")}
        plist = {r[0]: r[1] or "" for r in c.execute("SELECT customer_number, price_list FROM fx_customers")}
        lp = defaultdict(list)  # (prislista, artikel) -> [(från antal, pris)]
        try:
            for r in c.execute("SELECT price_list, article_number, from_qty, price FROM fx_prices WHERE price IS NOT NULL ORDER BY from_qty"):
                lp[(r[0], r[1])].append((r[2] or 0, r[3]))
        except Exception:
            pass
        comp = {x["doc"] for x in comp_data(c, today)}
        kmarks = _mark_articles(c, "korder", "korder")
        import crm
        rmap = crm.ref_map(c)
        own_d, sysr = crm.owners(c), crm.system_refs()
        vatinc = {r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE raw LIKE '%\"VATIncluded\": true%'")}
        rows = c.execute("SELECT o.doc, o.customer_number, o.customer_name, o.our_ref, COALESCE(NULLIF(o.delivery_date,''), o.order_date) d, "
                         "r.article_number, r.description, COALESCE(NULLIF(r.delivered,0), r.ordered, 0) q, r.price, r.total "
                         "FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND r.article_number<>'' "
                         "AND COALESCE(NULLIF(o.delivery_date,''), o.order_date) BETWEEN ? AND ?", (f.isoformat(), t.isoformat())).fetchall()
    per_c, per_s, per_a, per_m = {}, {}, {}, {}
    tot = {"ord": 0.0, "paid": 0.0}
    no_std, fallback = set(), set()
    detail_art, detail = (qs.get("artikel") or "").strip(), []
    for r in rows:
        art, desc = r["article_number"], (r["description"] or "").lower()
        if r["doc"] in comp or art in kmarks or "korder" in desc or exc(art) or any(w in desc for w in ex_words) \
                or str(r["customer_number"]) in hidden or not r["q"] or r["q"] <= 0:
            continue
        paid = r["total"] if r["total"] else (r["q"] * r["price"] if r["price"] else 0)
        if not paid:
            continue  # 0 kr = gratis/prov, räknas inte som rabatt
        if r["doc"] in vatinc:
            paid /= 1.12
        pl = plist.get(r["customer_number"]) or "A"
        sp, src = None, "list"
        steps = lp.get((pl, art))
        if steps:
            sp = next((p for fq, p in reversed(steps) if fq <= r["q"]), steps[0][1])
        if sp is None:
            # artikeln finns inte i kundens prislista (eller prislistorna är inte hämtade): priset på orderraden
            # räknas som kundens ordinarie pris – då syns bara radrabatter, inga påhittade rabatter mot lista A
            sp, src = (r["price"] or 0) / (1.12 if r["doc"] in vatinc else 1), "row"
        if not sp:
            no_std.add(art)
            continue
        if src != "list":
            fallback.add((pl, art))
        ref = (r["our_ref"] or "").strip()
        seller = crm.seller_for_order(ref, r["customer_number"], rmap, own_d, sysr) if ref else ("(hämtas…)" if r["our_ref"] is None else "(ingen referens)")
        if (kund and r["customer_number"] != kund) or (who and seller != who):
            continue
        ordv = sp * r["q"]
        if detail_art and art == detail_art:
            detail.append({"doc": r["doc"], "date": r["d"], "customer_number": r["customer_number"], "customer": r["customer_name"],
                           "seller": seller, "price_list": pl, "source": src, "qty": r["q"], "list_price": sp,
                           "row_price": r["price"], "paid": round(paid, 2), "ord": round(ordv, 2), "disc": round(ordv - paid, 2),
                           "unit_paid": round(paid / r["q"], 2) if r["q"] else None, "vat_incl": r["doc"] in vatinc})
        tot["ord"] += ordv; tot["paid"] += paid
        for dct, key, extra in ((per_c, r["customer_number"], {"customer": r["customer_name"] or r["customer_number"], "price_list": plist.get(r["customer_number"], "")}),
                                (per_s, seller, {}), (per_a, art, {"name": std.get(art, (0, ""))[1] or r["description"] or art}),
                                (per_m, r["d"][:7], {})):
            x = dct.setdefault(key, {"key": key, "ord": 0.0, "paid": 0.0, "orders": set(), **extra})
            x["ord"] += ordv; x["paid"] += paid; x["orders"].add(r["doc"])

    def fin(dct, sort=True):
        out = []
        for x in dct.values():
            disc = x["ord"] - x["paid"]
            out.append({**{k: v for k, v in x.items() if k != "orders"}, "ord": round(x["ord"]), "paid": round(x["paid"]),
                        "disc": round(disc), "pct": round(disc / x["ord"] * 100, 1) if x["ord"] else 0, "orders": len(x["orders"])})
        return sorted(out, key=lambda v: -v["disc"]) if sort else out
    months, d = [], f.replace(day=1)
    while d <= t:
        k = d.strftime("%Y-%m"); m = fin({k: per_m[k]}, False)[0] if k in per_m else {"key": k, "ord": 0, "paid": 0, "disc": 0, "pct": 0, "orders": 0}
        months.append(m); d = (d + timedelta(days=32)).replace(day=1)
    disc = tot["ord"] - tot["paid"]
    with srv.db_lock:
        custs = [{"customer_number": r[0], "customer": r[1]} for r in srv.db().execute(
            "SELECT customer_number, MAX(customer_name) FROM fx_orders GROUP BY customer_number ORDER BY lower(MAX(customer_name))")]
        sellers_all = sorted({(r[0] or "").strip() or "(ingen referens)" for r in srv.db().execute("SELECT DISTINCT our_ref FROM fx_orders WHERE our_ref IS NOT NULL")
                              if not crm.is_system_ref((r[0] or "").strip())})
        no_ref = srv.db().execute("SELECT COUNT(*) FROM fx_orders WHERE our_ref IS NULL AND cancelled=0").fetchone()[0]
    h.send_json({"from": f.isoformat(), "to": t.isoformat(), "ord": round(tot["ord"]), "paid": round(tot["paid"]), "disc": round(disc),
                 "pct": round(disc / tot["ord"] * 100, 1) if tot["ord"] else 0,
                 "customers": fin(per_c)[:200], "sellers": fin(per_s), "articles": fin(per_a)[:100], "months": months[-36:],
                 "detail": sorted(detail, key=lambda x: -x["disc"])[:300] if detail_art else None,
                 "no_std": sorted(no_std)[:50], "has_lists": bool(lp), "fallback": len(fallback), "all_customers": custs, "all_sellers": sellers_all, "no_ref": no_ref})


# ---------------------------------------------------------------------------- API
def overview(h, u):
    with srv.db_lock:
        c = srv.db()
        a = analyse(c)
        pend = c.execute("SELECT COUNT(*) FROM fx_orders WHERE rows_fetched=0").fetchone()[0]
        nopr = c.execute("SELECT COUNT(DISTINCT o.doc) FROM fx_orders o JOIN fx_order_rows r ON r.doc=o.doc WHERE o.cancelled=0 "
                         "AND r.article_number<>'' AND r.price IS NULL").fetchone()[0]
        hid = _hidden_named(c)
        try:
            comp = comp_summary(comp_data(c))
        except Exception:
            comp = None
    h.send_json({"stats": {**a["stats"], "pending_rows": pend, "missing_price": nopr}, "stopped": a["stopped"][:60], "seasonal": a["seasonal"][:60], "lost": a["lost"][:40],
                 "declining": a["declining"][:40], "trends": a["trends"], "due": a["due"][:40], "cross_top": a["cross_top"][:60],
                 "customers": sorted(({"customer_number": k, "customer": v} for k, v in a["cust_name"].items()), key=lambda x: x["customer"].lower()),
                 "settings": {"history_from": srv.get_setting("fx_ord_history_from", ""), "has_ai_key": has_key(), "provider": provider(), "has_claude_key": bool(_get("key")), "has_xai_key": bool(_get("xkey")),
                              "xai_model": _get("xmodel"), "ai_name": {"xai": "Grok", "openai": "OpenAI"}.get(provider(), "Claude"),
                              "has_openai_key": bool(_get("okey")), "openai_model": _get("omodel"), "ai_usage": _ai_usage(),
                              "key_expires": {k: srv.get_setting(k + "_expires", "") for k in ("ai_key", "ai_xkey", "ai_okey")}, "key_expiry": _key_expiry(),
                              "model": _get("model") or "claude-sonnet-5-5", "rules": get_rules(), "hidden_customers": hid}, "comp": comp})


def _ai_usage():
    try:
        import aigw
        return aigw.usage_today()
    except Exception:
        return None


def _key_expiry():
    try:
        import notify
        return [x for x in notify.key_expiry() if x["key"].startswith("ai_")]
    except Exception:
        return []


def ai_log(h, u):
    """GET /api/insikter/ai-logg – AI-gatewayens logg: de senaste anropen (aldrig frågor, svar eller nycklar) och dagens förbrukning."""
    import aigw
    h.send_json({"today": aigw.usage_today(), "rows": aigw.log_rows(200)})


def _hidden_named(c):
    out = []
    for cn in get_rules().get("hidden_customers") or []:
        r = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (cn,)).fetchone() or \
            c.execute("SELECT customer_name FROM fx_orders WHERE customer_number=? ORDER BY order_date DESC LIMIT 1", (cn,)).fetchone()
        out.append({"customer_number": cn, "customer": (r[0] if r else "") or cn})
    return out


def hide(h, u):
    """Admin: dölj/visa en kund eller artikel i säljinsikterna."""
    d = h.body()
    kind, val, on = d.get("kind"), str(d.get("id") or "").strip()[:40], bool(d.get("hide", True))
    if kind not in ("customer", "article") or not val:
        raise srv.ApiError(400, "Ange kund eller artikel")
    r = json.loads(json.dumps(get_rules()))
    key = "hidden_customers" if kind == "customer" else "exclude_articles"
    lst = [x for x in (r.get(key) or []) if str(x).upper() != val.upper()]
    if on:
        lst.append(val)
    r[key] = lst
    with srv.db_lock:
        srv.db().execute("INSERT INTO settings(key,value) VALUES('ai_rules',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (json.dumps(r, ensure_ascii=False),))
        srv.db().commit()
    h.send_json({"ok": True, key: lst})


def customer(h, u, cn):
    with srv.db_lock:
        c = srv.db()
        h.send_json(_customer_detail(c, str(cn)))


def settings_put(h, u):
    d = h.body()
    if "history_from" in d:
        v = str(d.get("history_from") or "")[:10]
        if v and not _d(v):
            raise srv.ApiError(400, "Ogiltigt datum")
        srv.db().execute("INSERT INTO settings(key,value) VALUES('fx_ord_history_from',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (v,))
        srv.db().commit()
        if v:
            try:
                import fortnox
                fortnox.start_sync_background()
            except Exception:
                pass
    for k in ("korder_articles", "comp_articles"):
        if k in d:
            _set(**{k: ",".join(a.strip()[:40] for a in str(d.get(k) or "").split(",") if a.strip())[:400]})
    if "rules" in d:
        r = d.get("rules") or {}
        clean = {"variants": [str(x).strip()[:10] for x in (r.get("variants") or []) if str(x).strip()][:10],
                 "exclude_words": [str(x).strip()[:40] for x in (r.get("exclude_words") or []) if str(x).strip()][:30],
                 "exclude_articles": [str(x).strip()[:40] for x in (r.get("exclude_articles") or []) if str(x).strip()][:100],
                 "exclude_zero": bool(r.get("exclude_zero", True)),
                 "seasons": [{"article": str(x.get("article") or "").strip()[:40], "from": int(x.get("from") or 1), "to": int(x.get("to") or 12)}
                             for x in (r.get("seasons") or []) if str(x.get("article") or "").strip()][:200],
                 "hidden_customers": [str(x).strip()[:40] for x in (r.get("hidden_customers", get_rules().get("hidden_customers")) or []) if str(x).strip()][:500],
                 "rules": [{"match": str(x.get("match") or "")[:200], "only": [str(p).strip()[:10] for p in (x.get("only") or []) if str(p).strip()][:10],
                            "deny": [str(p).strip()[:10] for p in (x.get("deny") or []) if str(p).strip()][:10]}
                           for x in (r.get("rules") or []) if str(x.get("match") or "").strip()][:50]}
        srv.db().execute("INSERT INTO settings(key,value) VALUES('ai_rules',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (json.dumps(clean, ensure_ascii=False),))
        srv.db().commit()
        _cache["key"] = None
    if d.get("ai_key"):
        k = str(d["ai_key"]).strip()
        if not k.startswith("sk-"):
            raise srv.ApiError(400, "Det ser inte ut som en Anthropic API-nyckel (börjar med sk-)")
        _set(key=k[:300])
    if d.get("clear_ai_key"):
        _set(key="")
    if "model" in d:
        _set(model=str(d.get("model") or "").strip()[:60])
    if d.get("xai_key"):
        k = str(d["xai_key"]).strip()
        if len(k) < 20 or " " in k or k.startswith("sk-ant"):
            raise srv.ApiError(400, "Det ser inte ut som en xAI-nyckel (skapas på console.x.ai och börjar oftast med xai-)")
        _set(xkey=k[:300])
    if d.get("clear_xai_key"):
        _set(xkey="")
    if "xai_model" in d:
        _set(xmodel=str(d.get("xai_model") or "").strip()[:60])
    if d.get("openai_key"):
        k = str(d["openai_key"]).strip()
        if len(k) < 20 or " " in k or k.startswith("sk-ant") or k.startswith("xai-"):
            raise srv.ApiError(400, "Det ser inte ut som en OpenAI-nyckel (skapas på platform.openai.com och börjar oftast med sk-)")
        _set(okey=k[:300])
    if d.get("clear_openai_key"):
        _set(okey="")
    if "openai_model" in d:
        _set(omodel=str(d.get("openai_model") or "").strip()[:60])
    for k in ("ai_key", "ai_xkey", "ai_okey"):
        if k + "_expires" in d:
            import notify
            with srv.db_lock:
                notify.set_expiry(srv.db(), k, d.get(k + "_expires"))
                srv.db().commit()
    if "ai_enabled" in d:
        _set(enabled="1" if d.get("ai_enabled") else "0")
    if "ai_daily_max_calls" in d:
        v = str(d.get("ai_daily_max_calls") or "").strip()
        if v and (not v.isdigit() or int(v) > 100000):
            raise srv.ApiError(400, "Gränsen för AI-anrop per dygn ska vara ett heltal (tomt = ingen gräns)")
        _set(daily_max_calls=v or "0")
    if "provider" in d:
        if d["provider"] not in ("anthropic", "xai", "openai"):
            raise srv.ApiError(400, "Okänd AI-motor")
        _set(provider=d["provider"])
    return overview(h, u)


SYSTEM = ("Du är en erfaren säljcoach för Petterssons Charkuteri, en charkuteritillverkare i Norrbotten som säljer "
          "korv, skinka och chark till butiker (ICA, Coop, Axfood m.fl.), restauranger och storkök. Du får sammanställd "
          "försäljningsdata från deras affärssystem. Svara på svenska, kort och konkret, i markdown. Hitta mönster som ger "
          "merförsäljning: produkter kunden slutat köpa, produkter liknande kunder köper, säsong (t.ex. jul, grill), minskande "
          "volymer och när det är dags att höra av sig. Hitta inte på siffror eller produkter som inte finns i datan. "
          "Skriv försiktigt när underlaget är litet. Följ sortimentsreglerna i datan: föreslå aldrig en artikel som kunden inte får köpa.")


def provider():
    """Vilken AI-motor som används: 'anthropic' (Claude, standard), 'xai' (Grok) eller 'openai'. Väljs under AI-inställningarna."""
    import aigw
    return aigw.provider()


def has_key():
    import aigw
    return aigw.has_key()


def _ai_call_xai(prompt, max_tokens, system):
    """Grok via xAI – ligger sedan 2026-12-08 i AI-gatewayen (aigw.py). Kvar för äldre anrop."""
    import aigw
    return aigw.call(prompt, max_tokens, system or SYSTEM, provider_name="xai")


def _ai_call(prompt, max_tokens=1400, system=None):
    """Alla AI-anrop i Portalen går genom AI-gatewayen (aigw.py): vald leverantör, logg per anrop, avstängning och dygnsgräns."""
    import aigw
    return aigw.call(prompt, max_tokens, system or SYSTEM)


# ---------------------------------------------------------------------------- analys per säljare
def _owners(c, today):
    """Kundens säljare = ansvarig säljare enligt den digitala kundfördelningen (Sälj → Kunder). Kunder utan
    kundansvar får ett förslag: den som har flest korder hos kunden (crm._ref_owner_guess) – märkt i vyerna.
    B2B och personer som inte är säljare räknas aldrig."""
    try:
        import crm
        out = crm._ref_owner_guess(c)
        out.update(crm.owners(c))
        return out
    except Exception:
        return {}


def _seller_analysis(c, a, seller=None):
    today = date.fromisoformat(a["stats"]["today"])
    own = _owners(c, today)
    sellers = defaultdict(list)
    for cn in a["cust_name"]:
        sellers[own.get(cn, "(ingen säljare)")].append(cn)
    cv = a["cust_val"]
    lost = {x["customer_number"]: x for x in a["lost"]}
    stopped = defaultdict(list)
    for x in a["stopped"]:
        stopped[x["customer_number"]].append(x)

    def summary(name, cns):
        S = lambda k: round(sum(cv[cn][k] for cn in cns if cn in cv))
        dec = [cn for cn in cns if cn in cv and cv[cn]["pns"] >= 1000 and cv[cn]["rns"] < cv[cn]["pns"] * 0.8]
        return {"seller": name, "customers": len(cns), "year": S("year"), "recent": S("rns"), "prev": S("pns"), "ly_recent": S("recent"), "ly": S("ly"),
                "declining": len(dec), "lost": sum(1 for cn in cns if cn in lost), "lost_value": round(sum(lost[cn]["year_value"] for cn in cns if cn in lost)),
                "stopped_items": sum(len(stopped[cn]) for cn in cns), "stopped_value": round(sum(x["value_month"] for cn in cns for x in stopped[cn])),
                "cross": sum(1 for cn in cns if a["cross"].get(cn))}
    if not seller:
        lst = [summary(n, cns) for n, cns in sellers.items()]
        return {"sellers": sorted(lst, key=lambda x: -x["year"])}
    cns = sellers.get(seller, [])
    custs = []
    for cn in cns:
        v = cv.get(cn)
        if not v:
            continue
        custs.append({"customer_number": cn, "customer": a["cust_name"][cn], "year": round(v["year"]), "recent": round(v["rns"]), "prev": round(v["pns"]),
                      "diff": round(v["rns"] - v["pns"]), "ly_recent": round(v["recent"]), "ly": round(v["ly"]), "ly_diff": round(v["recent"] - v["ly"]),
                      "lost": cn in lost, "last": a["cust_last"][cn].isoformat() if cn in a["cust_last"] else None,
                      "stopped": [{"article": x["article"], "name": x["name"], "value_month": x["value_month"], "last": x["last"]} for x in stopped[cn]],
                      "cross": [{"article": x["article"], "name": x["name"]} for x in a["cross"].get(cn, [])[:4]]})
    arts = {}
    for cu in custs:
        for x in cu["stopped"]:
            g = arts.setdefault(x["article"], {"article": x["article"], "name": x["name"], "customers": [], "value_month": 0})
            g["customers"].append(cu["customer"]); g["value_month"] += x["value_month"]
    cross = {}
    for cu in custs:
        for x in cu["cross"]:
            g = cross.setdefault(x["article"], {"article": x["article"], "name": x["name"], "customers": []})
            g["customers"].append(cu["customer"])
    return {"summary": summary(seller, cns),
            "losing": sorted([x for x in custs if x["diff"] < 0], key=lambda x: x["diff"])[:30],
            "losing_ly": sorted([x for x in custs if x["ly_diff"] < 0 and x["ly"]], key=lambda x: x["ly_diff"])[:30],
            "growing": sorted([x for x in custs if x["diff"] > 0], key=lambda x: -x["diff"])[:15],
            "lost": sorted([x for x in custs if x["lost"]], key=lambda x: -x["year"]),
            "stopped_articles": sorted(arts.values(), key=lambda g: -g["value_month"])[:25],
            "cross": sorted(cross.values(), key=lambda g: -len(g["customers"]))[:20],
            "customers": sorted(custs, key=lambda x: -x["year"])}


def seller_analysis(h, u):
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        c = srv.db()
        a = analyse(c)
        out = _seller_analysis(c, a, (qs.get("saljare") or "").strip() or None)
    h.send_json(out)


def ai(h, u):
    d = h.body()
    cn = str(d.get("customer_number") or "")
    seller = str(d.get("seller") or "").strip()
    with srv.db_lock:
        c = srv.db()
        a = analyse(c)
        if seller:
            sa = _seller_analysis(c, a, seller)
            alla = _seller_analysis(c, a)["sellers"]
            slim = lambda lst, keys: [{k: x[k] for k in keys if k in x} for x in lst]
            data = {"säljare": seller, "idag": a["stats"]["today"], "sammanfattning": sa["summary"], "alla_säljare_för_jämförelse": alla,
                    "kunder_som_minskar_90d_mot_90d_innan": slim(sa["losing"][:15], ("customer", "recent", "prev", "diff", "stopped")),
                    "kunder_som_minskar_mot_förra_året": slim(sa["losing_ly"][:10], ("customer", "ly_recent", "ly", "ly_diff")),
                    "kunder_som_ökar": slim(sa["growing"][:8], ("customer", "recent", "prev", "diff")),
                    "kunder_som_slutat_beställa": slim(sa["lost"][:10], ("customer", "year", "last")),
                    "artiklar_kunderna_slutat_köpa": sa["stopped_articles"][:15],
                    "merförsäljning_möjligheter": sa["cross"][:12]}
            prompt = ("Du coachar en säljare på ett charkuteri (grossist till butiker och restauranger). Analysera säljarens kundstock nedan och ge:\n"
                      "1. Kort läge: hur går det jämfört med tidigare och jämfört med de andra säljarna (fakta, inte omdömen om personen)\n"
                      "2. Vilka kunder säljaren tappar och troliga orsaker utifrån datan\n3. Vilka artiklar kunderna slutat köpa – mönster\n"
                      "4. 5–8 konkreta saker säljaren kan göra bättre de närmaste veckorna, i prioritetsordning, med kundnamn\n"
                      "5. Vilka kunder som ska ringas först denna vecka och vad som ska erbjudas\nVar konkret och kortfattad.\n\nData (JSON):\n"
                      + json.dumps(data, ensure_ascii=False))
        elif cn:
            det = _customer_detail(c, cn, a)
            data = {"kund": det["customer"], "ort": det["city"], "idag": a["stats"]["today"], "sortimentsregler": get_rules(),
                    "senaste_order": det["last"], "typiskt_orderintervall_dagar": det["interval"],
                    "försäljning_kr": {"senaste_12_mån": det["year_value"], "senaste_90_dagar": det["recent"],
                                       "90_dagarna_innan": det["prev"], "samma_90_dagar_förra_året": det["ly"]},
                    "per_månad_kr": {m["m"]: m["v"] for m in det["months"] if m["v"]},
                    "artiklar": [{k: i[k] for k in ("article", "name", "times", "qty", "value", "last")} for i in det["items"][:40]],
                    "slutat_köpa": [{k: s[k] for k in ("name", "last", "interval", "times", "value_month")} for s in det["stopped"]],
                    "köpte_förra_året_vid_den_här_tiden": [{"name": s["name"], "datum": s["ly_dates"], "antal": s["ly_qty"]} for s in det["seasonal"]],
                    "köps_av_liknande_kunder": [{"name": s["name"], "antal_kunder": s["buyers"], "liknar": s["because"]} for s in det["suggest"]]}
            prompt = ("Analysera kunden nedan och ge:\n1. 3–5 viktigaste insikterna\n2. Konkreta förslag på merförsäljning (vilka produkter, varför)\n"
                      "3. Vad säljaren ska säga eller fråga nästa gång\n4. Ett kort mejlutkast till kunden (max 120 ord)\n\nData (JSON):\n" + json.dumps(data, ensure_ascii=False))
        else:
            data = {"idag": a["stats"]["today"], "underlag": a["stats"], "sortimentsregler": get_rules(),
                    "slutat_köpa": [{k: s[k] for k in ("customer", "name", "last", "interval", "value_month")} for s in a["stopped"][:25]],
                    "säsong_köpte_förra_året_nu": [{"kund": s["customer"], "produkt": s["name"], "antal": s["ly_qty"], "värde": s["ly_value"]} for s in a["seasonal"][:25]],
                    "kunder_som_slutat_beställa": [{k: s[k] for k in ("customer", "last", "interval", "year_value")} for s in a["lost"][:15]],
                    "minskar": [{k: s[k] for k in ("customer", "recent", "prev", "change_pct")} for s in a["trend_down"][:15]],
                    "ökar": [{k: s[k] for k in ("customer", "recent", "prev", "change_pct")} for s in a["trend_up"][:15]],
                    "minskar_mot_förra_året_samma_90_dagar": [{k: s[k] for k in ("customer", "recent", "prev", "change_pct")} for s in a["trends"]["ly"]["down"][:10]],
                    "minskar_senaste_månaden": [{k: s[k] for k in ("customer", "recent", "prev", "change_pct")} for s in a["trends"]["m"]["down"][:10]],
                    "dags_att_beställa": [{k: s[k] for k in ("customer", "last", "interval")} for s in a["due"][:15]],
                    "merförsäljning": [{"kund": s["customer"], "produkt": s["name"], "köps_av_kunder": s["buyers"], "liknar": s["because"]} for s in a["cross_top"][:25]]}
            prompt = ("Gör en prioriterad säljplan för den här veckan: de 8–10 viktigaste samtalen/mejlen att göra, i ordning, med kund, "
                      "vad det gäller och vad man ska erbjuda. Avsluta med 2–3 övergripande mönster du ser.\n\nData (JSON):\n" + json.dumps(data, ensure_ascii=False))
    text = _ai_call(prompt)
    h.send_json({"text": text, "model": model_name()})


ADMIN = "manage_users"
ROUTES = [
    ("GET", r"/api/insikter", overview, "sale"),
    ("GET", r"/api/insikter/kund/([^/]+)", customer, "sale"),
    ("PUT", r"/api/insikter/settings", settings_put, ADMIN),
    ("GET", r"/api/insikter/ai-logg", ai_log, ADMIN),
    ("POST", r"/api/insikter/dolj", hide, ADMIN),
    ("GET", r"/api/insikter/kundersattning", compensations, "sale"),
    ("GET", r"/api/insikter/saljare", sellers, "sale"),
    ("GET", r"/api/insikter/rabatter", discounts, "sale"),
    ("GET", r"/api/insikter/saljartrend", seller_trends, "sale"),
    ("POST", r"/api/insikter/ai", ai, "sale"),
    ("GET", r"/api/insikter/saljaranalys", seller_analysis, "sale"),
    ("GET", r"/api/insikter/traffsakerhet", api_backtest, "sale"),
]
