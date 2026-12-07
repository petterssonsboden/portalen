"""Lönsamhet steg 2 – redovisad bruttovinst ur bokföringen (Fortnox, endast läsning).

Modellen, steg för steg (visas också i appen):
 1. Hämta SIE typ 2 (periodsaldon) per räkenskapsår från Fortnox: GET /3/sie/2?financialyear=ID. Bara läsning.
    Samma fil kan också laddas upp manuellt (export från Fortnox) – samma tolkning används.
 2. Kontroll: summan av månaderna (#PSALDO) ska vara lika med årets saldo per resultatkonto (#RES).
    Stämmer det inte men sista månaden är lika med årssaldot, tolkas filen som ackumulerad och räknas om till förändring per månad.
 3. Kontona grupperas enligt BAS-kontoplanen (ändringsbart): 30–37 nettoomsättning, 38–39 övriga intäkter,
    40–48 material och varor, 49 lagerförändring, 50–69 övriga externa, 70–76 personal, 77–78 avskrivningar, 79 övrigt, 80–89 finansiellt.
 4. Varukostnad = material och varor + lagerförändring. Bruttovinst = nettoomsättning − varukostnad.
    Bruttovinst före lagerförändring visas också – skillnaden visar hur mycket lagerbokningen påverkar månaden.
 5. Avstämning: bokförd nettoomsättning mot fakturerat (kundfakturor), och bokförd bruttomarginal mot kalkylerad (receptkalkyl/lagerpris).
 6. Lagrets bokförda värde (konto 14xx) per månad = ingående balans + månadernas förändringar.
Debet är positivt, kredit negativt (som i SIE). Intäkter visas med omvänt tecken.
"""
import json
import re
from collections import defaultdict
from datetime import date

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS books_fy (
  fy_id INTEGER PRIMARY KEY, date_from TEXT, date_to TEXT, fetched_at TEXT, source TEXT,
  mode TEXT, check_ok INTEGER, check_detail TEXT
);
CREATE TABLE IF NOT EXISTS books_period (
  fy_id INTEGER NOT NULL, period TEXT NOT NULL, account TEXT NOT NULL, amount REAL NOT NULL,
  PRIMARY KEY (fy_id, period, account)
);
CREATE TABLE IF NOT EXISTS books_balance (
  fy_id INTEGER NOT NULL, account TEXT NOT NULL, ib REAL, ub REAL, res REAL,
  PRIMARY KEY (fy_id, account)
);
CREATE TABLE IF NOT EXISTS books_accounts (account TEXT PRIMARY KEY, name TEXT);
"""

DEFAULT_MAP = [
    # Mattias 2026-12-07: backkontona i bokföringen är 3512 och 3598 – de räknas inte in i bruttovinsten
    {"key": "excluded", "label": "Räknas inte (t.ex. backar, momsfri försäljning av backar)", "ranges": [[3512, 3512], [3598, 3598]], "sign": 1},
    {"key": "revenue", "label": "Nettoomsättning", "ranges": [[3000, 3799]], "sign": -1},
    {"key": "other_income", "label": "Övriga rörelseintäkter", "ranges": [[3800, 3999]], "sign": -1},
    {"key": "material", "label": "Material och varor (inköp)", "ranges": [[4000, 4899]], "sign": 1},
    {"key": "stock_change", "label": "Lagerförändring", "ranges": [[4900, 4999]], "sign": 1},
    {"key": "external", "label": "Övriga externa kostnader", "ranges": [[5000, 6999]], "sign": 1},
    {"key": "staff", "label": "Personalkostnader", "ranges": [[7000, 7699]], "sign": 1},
    {"key": "depr", "label": "Avskrivningar", "ranges": [[7700, 7899]], "sign": 1},
    {"key": "other_op", "label": "Övriga rörelsekostnader", "ranges": [[7900, 7999]], "sign": 1},
    {"key": "financial", "label": "Finansiella poster och skatt", "ranges": [[8000, 8999]], "sign": -1},
    {"key": "inventory", "label": "Lager (balansräkning)", "ranges": [[1400, 1499]], "sign": 1, "balance": True},
]


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    _seed_excluded(c)


def _seed_excluded(c):
    """Engångsåtgärd: har kontoindelningen redan sparats med en tom "Räknas inte"-grupp läggs backkontona 3512 och 3598 in
    (Mattias 2026-12-07). Görs en gång – tömmer han gruppen själv efteråt läggs de inte tillbaka."""
    try:
        if c.execute("SELECT 1 FROM settings WHERE key='books_excl_seed'").fetchone():
            return
        r = c.execute("SELECT value FROM settings WHERE key='books_map'").fetchone()
        m = json.loads(r[0]) if r and r[0] else None
        if isinstance(m, list):
            for g in m:
                if g.get("key") == "excluded" and not g.get("ranges"):
                    g["ranges"] = [[3512, 3512], [3598, 3598]]
                    c.execute("UPDATE settings SET value=? WHERE key='books_map'", (json.dumps(m),))
        c.execute("INSERT INTO settings(key,value) VALUES('books_excl_seed','1') ON CONFLICT(key) DO NOTHING")
        c.commit()
    except Exception as e:
        print("Bokföring: kunde inte lägga in backkontona:", e)


REF_DEFAULT = {"date": "2026-10-31", "margin": 45.26,
               "note": "Mattias: bruttovinst vid inventeringen = försäljning minus råvarukostnad, utan två konton för backar och den momsfria försäljningen (backar)."}


def get_ref():
    try:
        r = json.loads(srv.get_setting("books_ref", "") or "null")
        return r if isinstance(r, dict) else dict(REF_DEFAULT)
    except Exception:
        return dict(REF_DEFAULT)


def api_ref(h, u):
    b = h.body() or {}
    d = {"date": str(b.get("date") or "")[:10], "margin": float(b["margin"]) if b.get("margin") not in (None, "") else None, "note": str(b.get("note") or "")[:300]}
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key,value) VALUES('books_ref',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(d),))
        c.commit()
    return d


def get_map():
    try:
        m = json.loads(srv.get_setting("books_map", "") or "null")
        if isinstance(m, list) and m:
            keys = {x["key"] for x in m}
            return m + [x for x in DEFAULT_MAP if x["key"] not in keys]
    except Exception:
        pass
    return [dict(x) for x in DEFAULT_MAP]


def group_of(acc, M):
    try:
        n = int(str(acc)[:4])
    except ValueError:
        return None
    for g in M:  # undantagna konton gäller först, oavsett var de ligger i indelningen
        if g["key"] == "excluded" and any(a <= n <= b for a, b in g["ranges"]):
            return "excluded"
    for g in M:
        for a, b in g["ranges"]:
            if a <= n <= b:
                return g["key"]
    return None


# ------------------------------------------------------------------ SIE
def decode(raw):
    if isinstance(raw, str):
        return raw
    for enc in ("cp437",):
        try:
            t = raw.decode(enc)
            if "#FORMAT PC8" in t or "#SIETYP" in t:
                return t
        except Exception:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _tok(line):
    out, cur, q, brace = [], "", False, 0
    for ch in line:
        if ch == '"':
            q = not q
            continue
        if not q and ch == "{":
            brace += 1
        if not q and ch == "}":
            brace -= 1
            cur += ch
            continue
        if ch in " \t" and not q and brace == 0:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def _num(s):
    return float(s.replace(",", "."))


def parse_sie(text):
    d = {"rar": {}, "konto": {}, "psaldo": [], "res": {}, "ib": {}, "ub": {}, "typ": None, "program": ""}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("#"):
            continue
        t = _tok(line)
        k = t[0].upper()
        try:
            if k == "#SIETYP":
                d["typ"] = t[1]
            elif k == "#PROGRAM":
                d["program"] = " ".join(t[1:3])
            elif k == "#RAR":
                d["rar"][int(t[1])] = (t[2], t[3])
            elif k == "#KONTO":
                d["konto"][t[1]] = t[2] if len(t) > 2 else ""
            elif k == "#PSALDO":
                # #PSALDO årsnr period konto {objekt} saldo [kvantitet] – bara rader utan objekt (företagsnivå)
                if len(t) >= 6 and t[4].strip() not in ("{}", "{ }"):
                    continue
                d["psaldo"].append((int(t[1]), t[2], t[3], _num(t[5] if len(t) >= 6 else t[4])))
            elif k == "#RES":
                d["res"][(int(t[1]), t[2])] = _num(t[3])
            elif k in ("#IB", "#UB"):
                d[k[1:].lower()][(int(t[1]), t[2])] = _num(t[3])
        except (IndexError, ValueError):
            continue
    return d


def interpret(d, yr=0):
    """Väljer tolkning (förändring eller ackumulerat) med kontrollen mot #RES. Returnerar (perioder, läge, ok, detalj)."""
    rows = [(p, a, v) for y, p, a, v in d["psaldo"] if y == yr]
    by = defaultdict(dict)
    for p, a, v in rows:
        by[a][p] = by[a].get(p, 0) + v
    res = {a: v for (y, a), v in d["res"].items() if y == yr}
    if not res:
        return rows, "movement", None, "Filen saknar #RES – kontrollen kunde inte göras."
    bad_mov, bad_acc, n = [], [], 0
    for a, v in res.items():
        ps = by.get(a)
        if not ps:
            continue
        n += 1
        if abs(sum(ps.values()) - v) > 1:
            bad_mov.append(a)
        if abs(ps[max(ps)] - v) > 1:
            bad_acc.append(a)
    if not bad_mov:
        return rows, "movement", True, f"{n} resultatkonton: summan av månaderna = årets saldo."
    if not bad_acc and n:
        out = []
        for a, ps in by.items():
            prev = 0.0
            for p in sorted(ps):
                out.append((p, a, ps[p] - prev))
                prev = ps[p]
        return out, "accumulated", True, f"Filen var ackumulerad – omräknad till förändring per månad ({n} konton kontrollerade)."
    return rows, "movement", False, f"{len(bad_mov)} av {n} konton stämmer inte mot årets saldo: {', '.join(sorted(bad_mov)[:8])}"


def store(c, fy_id, d, source):
    rows, mode, ok, detail = interpret(d)
    fr, to = d["rar"].get(0, ("", ""))
    fmt = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else s
    for (old,) in c.execute("SELECT fy_id FROM books_fy WHERE date_from=? AND fy_id<>?", (fmt(fr), fy_id)).fetchall():
        for t in ("books_period", "books_balance", "books_fy"):  # samma räkenskapsår från annan källa ersätts
            c.execute(f"DELETE FROM {t} WHERE fy_id=?", (old,))
    c.execute("DELETE FROM books_period WHERE fy_id=?", (fy_id,))
    c.execute("DELETE FROM books_balance WHERE fy_id=?", (fy_id,))
    for p, a, v in rows:
        c.execute("INSERT INTO books_period(fy_id,period,account,amount) VALUES(?,?,?,?) ON CONFLICT(fy_id,period,account) DO UPDATE SET amount=amount+excluded.amount",
                  (fy_id, f"{p[:4]}-{p[4:6]}", a, v))
    accs = set(a for (y, a) in list(d["ib"]) + list(d["ub"]) + list(d["res"]) if y == 0)
    for a in accs:
        c.execute("INSERT INTO books_balance(fy_id,account,ib,ub,res) VALUES(?,?,?,?,?)",
                  (fy_id, a, d["ib"].get((0, a)), d["ub"].get((0, a)), d["res"].get((0, a))))
    for a, n in d["konto"].items():
        c.execute("INSERT INTO books_accounts(account,name) VALUES(?,?) ON CONFLICT(account) DO UPDATE SET name=excluded.name", (a, n))
    c.execute("INSERT INTO books_fy(fy_id,date_from,date_to,fetched_at,source,mode,check_ok,check_detail) VALUES(?,?,?,?,?,?,?,?) "
              "ON CONFLICT(fy_id) DO UPDATE SET date_from=excluded.date_from, date_to=excluded.date_to, fetched_at=excluded.fetched_at, "
              "source=excluded.source, mode=excluded.mode, check_ok=excluded.check_ok, check_detail=excluded.check_detail",
              (fy_id, fmt(fr), fmt(to), srv.now(), source, mode, None if ok is None else int(ok), detail))
    return {"fy": fy_id, "from": fmt(fr), "to": fmt(to), "rows": len(rows), "mode": mode, "check_ok": ok, "check": detail}


def fetch_from_fortnox(years=3):
    """Hämtar de senaste räkenskapsåren. Bara GET-anrop."""
    import fortnox
    import env
    if env.is_dev() and not env.fortnox_read_allowed():
        raise srv.ApiError(400, "Utvecklingsmiljö: Fortnox-läsning är avstängd.")
    if not fortnox.connected():
        raise srv.ApiError(400, "Fortnox är inte kopplat.")
    if "bookkeeping" not in fortnox.scopes():
        raise srv.ApiError(400, "Behörigheten Bokföring är inte vald under Fortnox → Anslutning.")
    try:
        fys = fortnox.api_get("/financialyears").get("FinancialYears") or []
        fys = sorted(fys, key=lambda f: f.get("FromDate") or "")[-years:]
        out = []
        for f in fys:
            raw, _ = fortnox.api_get_raw(f"/sie/2?financialyear={int(f['Id'])}")
            d = parse_sie(decode(raw))
            with srv.db_lock:
                c = srv.db()
                out.append(store(c, int(f["Id"]), d, "Fortnox API"))
                c.commit()
        return out
    except fortnox.FortnoxError as e:
        raise srv.ApiError(502, str(e))


# ------------------------------------------------------------------ modell
def model(c, M=None):
    M = M or get_map()
    gm = {g["key"]: g for g in M}
    names = {r[0]: r[1] for r in c.execute("SELECT account, name FROM books_accounts")}
    fys = [dict(r) for r in c.execute("SELECT * FROM books_fy ORDER BY date_from")]
    per = defaultdict(lambda: defaultdict(float))
    acc_per = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))  # grupp -> månad -> konto
    unmapped = defaultdict(float)
    excl = defaultdict(float)
    for r in c.execute("SELECT period, account, amount FROM books_period"):
        g = group_of(r[1], M)
        if g == "excluded":
            excl[r[0]] += r[2]
            continue
        if g is None:
            if r[1][:1] in "345678":
                unmapped[r[1]] += r[2]
            continue
        v = r[2] * (gm[g].get("sign") or 1)
        per[r[0]][g] += v
        acc_per[g][r[0]][r[1]] += v
    # lagrets bokförda värde: IB per år + förändringar
    inv_ib = {}
    for f in fys:
        inv_ib[f["fy_id"]] = sum((r[1] or 0) for r in c.execute("SELECT account, ib FROM books_balance WHERE fy_id=?", (f["fy_id"],))
                                 if group_of(r[0], M) == "inventory")
    calc = _calc_monthly(c)
    import sales
    inv_m = sales.monthly(c) if sales.has_invoices(c) else {}
    months = []
    for f in fys:
        run = inv_ib.get(f["fy_id"], 0)
        for p in sorted(x for x in per if f["date_from"][:7] <= x <= f["date_to"][:7]):
            g = per[p]
            run += g.get("inventory", 0)
            rev = g.get("revenue", 0)
            cogs = g.get("material", 0) + g.get("stock_change", 0)
            gp = rev - cogs
            op = rev + g.get("other_income", 0) - cogs - sum(g.get(k, 0) for k in ("external", "staff", "depr", "other_op"))
            cm = calc.get(p)
            months.append({"period": p, "fy": f["fy_id"], **{k: round(g.get(k, 0), 2) for k in gm if k not in ("inventory", "excluded")},
                           "cogs": round(cogs, 2), "gp": round(gp, 2), "margin": gp / rev if rev else None,
                           "gp_before_stock": round(rev - g.get("material", 0), 2), "margin_before_stock": (rev - g.get("material", 0)) / rev if rev else None,
                           "operating": round(op, 2), "inventory_value": round(run, 2),
                           "invoiced": round(inv_m[p], 2) if p in inv_m else None,
                           "calc_margin": cm["margin"] if cm else None, "calc_coverage": cm["coverage"] if cm else None})
    # lagersignal: hur ofta lagret bokförs om
    stock_months = [m for m in months if abs(m.get("stock_change") or 0) > 1]
    years = defaultdict(lambda: defaultdict(float))
    for m in months:
        y = m["period"][:4]
        for k in ("revenue", "cogs", "gp", "material", "stock_change", "operating"):
            years[y][k] += m.get(k) or 0
    for y in years.values():
        y["margin"] = y["gp"] / y["revenue"] if y["revenue"] else None
    if not months:
        signal = None
    elif len(stock_months) <= max(1, len(fys)):
        signal = ("warn", "Lagerförändringen bokförs bara vid enstaka tillfällen (oftast bokslutet). Bruttovinsten per månad blir därför missvisande – "
                          "jämför helår, eller titta på bruttovinst före lagerförändring. Ett löpande korrekt lager löser det.")
    else:
        signal = ("ok", f"Lagerförändring bokförd i {len(stock_months)} av {len(months)} månader.")
    ref = get_ref()
    if ref and ref.get("date"):
        fy = next((f for f in fys if f["date_from"] <= ref["date"] <= f["date_to"]), None)
        span = [m for m in months if fy and m["fy"] == fy["fy_id"] and m["period"] <= ref["date"][:7]]
        rv = sum(m["revenue"] for m in span)
        gp = sum(m["gp"] for m in span)
        ref = {**ref, "model_margin": gp / rv if rv else None, "model_from": span[0]["period"] if span else None,
               "model_to": span[-1]["period"] if span else None, "months": len(span)}
    return {"fys": fys, "months": months, "years": {k: dict(v) for k, v in sorted(years.items())}, "map": M, "ref": ref,
            "excluded_total": round(sum(excl.values()), 2),
            "unmapped": [{"account": a, "name": names.get(a, ""), "amount": round(v, 2)} for a, v in sorted(unmapped.items()) if abs(v) > 0.5],
            "signal": signal, "names": names, "_acc": acc_per}


def _calc_monthly(c):
    """Kalkylerad bruttomarginal per månad på fakturerade artiklar med känd kostnad (samma kostnader som steg 1)."""
    try:
        import profit
        import sales
        costs = profit.unit_costs(c)
        m = defaultdict(lambda: [0.0, 0.0, 0.0])  # all, known rev, known cost
        for d, cn, art, qty, val, acc, doc in sales.article_lines(c):
            x = m[d[:7]]
            x[0] += val
            if art in costs:
                x[1] += val
                x[2] += costs[art]["cost"] * qty
        return {p: {"margin": (k - co) / k if k else None, "coverage": k / a if a else 0} for p, (a, k, co) in m.items()}
    except Exception:
        return {}


STEPS = [
    "Hämtar periodsaldon (SIE typ 2) per räkenskapsår från Fortnox – bara läsning. Samma fil kan laddas upp manuellt.",
    "Kontrollerar att summan av månaderna är lika med årets saldo per resultatkonto. Kontrollen visas per år.",
    "Grupperar kontona enligt BAS-kontoplanen (intervallen nedan går att ändra).",
    "Varukostnad = material och varor (40–48) + lagerförändring (49). Bruttovinst = nettoomsättning − varukostnad.",
    "Visar också bruttovinst före lagerförändring – skillnaden är det som lagerbokningen flyttar mellan månader.",
    "Stämmer av: bokförd nettoomsättning mot fakturerat, och bokförd bruttomarginal mot kalkylerad (steg 1).",
    "Lagrets bokförda värde (14xx) per månad = ingående balans + månadernas förändringar.",
]


# ------------------------------------------------------------------ API
def _send(fn):
    def w(h, u, *a):
        h.send_json(fn(h, u, *a))
    w.__name__ = fn.__name__
    return w


def api_model(h, u):
    with srv.db_lock:
        m = model(srv.db())
    m.pop("_acc")
    m.pop("names")
    m["steps"] = STEPS
    return m


def api_detail(h, u):
    qs = getattr(h, "query", {}) or {}
    g, p = qs.get("grupp") or "", qs.get("period") or ""
    with srv.db_lock:
        m = model(srv.db())
    rows = m["_acc"].get(g, {}).get(p, {})
    return {"group": g, "period": p, "rows": sorted([{"account": a, "name": m["names"].get(a, ""), "amount": round(v, 2)} for a, v in rows.items()],
                                                    key=lambda r: -abs(r["amount"]))}


def api_fetch(h, u):
    return {"years": fetch_from_fortnox()}


def api_upload(h, u):
    b = h.body() or {}
    text = b.get("text") or ""
    if b.get("b64"):
        import base64
        text = decode(base64.b64decode(b["b64"]))
    if "#PSALDO" not in text:
        raise srv.ApiError(400, "Filen innehåller inga periodsaldon (#PSALDO). Exportera SIE typ 2 eller 4 från Fortnox.")
    d = parse_sie(text)
    if 0 not in d["rar"]:
        raise srv.ApiError(400, "Filen saknar räkenskapsår (#RAR 0).")
    fy = int(re.sub(r"\D", "", d["rar"][0][0])[:8] or 0)  # egen nyckel för uppladdade år: startdatum
    with srv.db_lock:
        c = srv.db()
        r = store(c, fy, d, "Uppladdad SIE-fil")
        c.commit()
    return r


def api_map(h, u):
    b = h.body() or {}
    M = b.get("map")
    if M == "default":
        with srv.db_lock:
            c = srv.db()
            c.execute("DELETE FROM settings WHERE key='books_map'")
            c.commit()
        return {"map": get_map()}
    if not isinstance(M, list):
        raise srv.ApiError(400, "Ogiltig kontoindelning")
    base = {x["key"]: x for x in DEFAULT_MAP}
    clean = []
    for g in M:
        if g.get("key") not in base:
            continue
        rs = []
        for r in g.get("ranges") or []:
            a, b2 = int(r[0]), int(r[1])
            if not (1000 <= a <= b2 <= 9999):
                raise srv.ApiError(400, f"Ogiltigt kontointervall {a}–{b2}")
            rs.append([a, b2])
        clean.append({**base[g["key"]], "ranges": rs})
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key,value) VALUES('books_map',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(clean),))
        c.commit()
    return {"map": get_map()}


ROUTES = [
    ("GET", r"/api/lonsamhet/bokforing", _send(api_model), "profit"),
    ("GET", r"/api/lonsamhet/bokforing/detalj", _send(api_detail), "profit"),
    ("POST", r"/api/lonsamhet/bokforing/hamta", _send(api_fetch), "profit"),
    ("POST", r"/api/lonsamhet/bokforing/sie", _send(api_upload), "profit"),
    ("PUT", r"/api/lonsamhet/bokforing/konton", _send(api_map), "profit"),
    ("PUT", r"/api/lonsamhet/bokforing/referens", _send(api_ref), "profit"),
]
