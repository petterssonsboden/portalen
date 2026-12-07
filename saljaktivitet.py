"""Säljaraktivitet – vad varje säljare gör per dag: öppnade kunder, kontakter, inskrivna ordrar och ordervärde.

Mattias 2026-12-04: synligt för säljarna själva. Ordrarna delas i två högar så att man ser vad som är vad:
  * Kampanj = ordrar med orderraden KORDER – så märker B2B-portalens kampanjsystem sina ordrar (Mattias 2026-12-07:
    "den egna kampanjmärkning vi gör är att vi lägger till en orderrad med artikelnummer KORDER"). Rättat 2026-12-07: stod som defektering.
  * Övrig försäljning = ordrar utan KORDER (defektering från ringlistan, direktorder m.m.)
En order räknas till säljaren när säljaren står som Vår referens i Fortnox ("alla där säljaren är referens").
Systemreferenser (B2B) och personer som inte är säljare (Mattias) räknas aldrig – se crm.system_refs().

Allt räknas i Python ur lokal data: fx_orders (Fortnox, bara läsning), rl_contacts (ringlistan) och sa_opens (ny logg:
en rad första gången en användare öppnar en kund en viss dag). Inga AI-anrop. Ordervärde = exkl. moms och utan emballage/frakt (signage.order_values).
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS sa_opens (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, at TEXT NOT NULL, user_id INTEGER NOT NULL,
  profile_id INTEGER, customer_number TEXT NOT NULL DEFAULT '', n INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS sa_opens_u ON sa_opens(day, user_id, profile_id);
"""
PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
WD = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"]


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def log_open(c, u, profile_id, customer_number=""):
    """Anropas när en användare öppnar en kund i ringlistan. En rad per användare, kund och dag (n räknar upp)."""
    try:
        if not u or not u["id"]:  # u är en sqlite3.Row
            return
        day = date.today().isoformat()
        c.execute("INSERT INTO sa_opens(day, at, user_id, profile_id, customer_number) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(day, user_id, profile_id) DO UPDATE SET n=n+1", (day, srv.now(), u["id"], profile_id, customer_number or ""))
        c.commit()
    except Exception as e:  # loggningen får aldrig stoppa säljarens arbete
        print("Säljaraktivitet: kunde inte logga öppnad kund:", e)


def _user_sellers(c):
    """user_id -> säljarnamn (säljarregistrets koppling, annars användarens visningsnamn)."""
    m = {r[0]: r[1] for r in c.execute("SELECT id, COALESCE(NULLIF(display_name,''), username) FROM users")}
    try:
        for r in c.execute("SELECT user_id, name FROM crm_sellers WHERE user_id IS NOT NULL"):
            m[r[0]] = r[1]
    except Exception:
        pass
    return m


def _blank():
    return {"opened": 0, "contacts": 0, "answered": 0, "pitched": 0, "rl_orders": 0,
            "korder_n": 0, "korder_value": 0.0, "other_n": 0, "other_value": 0.0}


def _add(a, b):
    for k, v in b.items():
        a[k] = a.get(k, 0) + v
    return a


def _fin(x):
    x = dict(x)
    x["orders_n"] = x["korder_n"] + x["other_n"]
    x["orders_value"] = round(x["korder_value"] + x["other_value"])
    x["korder_value"], x["other_value"] = round(x["korder_value"]), round(x["other_value"])
    x["avg_order"] = round(x["orders_value"] / x["orders_n"]) if x["orders_n"] else None
    x["answer_pct"] = round(x["answered"] / x["contacts"] * 100) if x["contacts"] else None
    return x


def build(c, today=None, days=14):
    import crm
    import insikter
    today = today or date.today()
    days = max(5, min(92, int(days)))
    lo = today - timedelta(days=max(days, 62))  # 8 veckor bakåt för snittet
    los = lo.isoformat()
    us = _user_sellers(c)
    rmap, sysr = crm.ref_map(c), crm.system_refs()
    try:
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        marks = set()
    per = defaultdict(lambda: defaultdict(_blank))  # säljare -> dag -> tal

    for r in c.execute("SELECT day, user_id, COUNT(*) n FROM sa_opens WHERE day>=? GROUP BY day, user_id", (los,)):
        per[us.get(r["user_id"], "?")][r["day"]]["opened"] += r["n"]
    for r in c.execute("SELECT substr(at,1,10) d, user_id, answered, pitched, outcome FROM rl_contacts WHERE at>=? AND user_id IS NOT NULL", (los,)):
        x = per[us.get(r["user_id"], "?")][r["d"]]
        x["contacts"] += 1
        x["answered"] += 1 if r["answered"] else 0
        x["pitched"] += 1 if r["pitched"] else 0
        x["rl_orders"] += 1 if r["outcome"] == "order" else 0
    kdocs = set()
    if marks:
        q = "SELECT DISTINCT r.doc FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.order_date>=? AND r.article_number IN (%s)" % ",".join("?" * len(marks))
        kdocs = {r[0] for r in c.execute(q, (los, *marks))}
    unknown = defaultdict(int)
    import signage
    val = signage.order_values(c, los)   # exkl. moms, utan emballage och frakt (Mattias 2026-12-07)
    has_raw = "raw" in {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
    for r in c.execute("SELECT doc, order_date, TRIM(COALESCE(our_ref,'')) ref, total, %s raw FROM fx_orders WHERE cancelled=0 AND order_date>=?" % ("raw" if has_raw else "NULL"), (los,)):
        ref = r["ref"]
        if not ref or crm.is_system_ref(ref, sysr):
            continue
        name = rmap.get(crm._norm(ref))
        if not name:
            unknown[ref] += 1
            name = ref
        x = per[name][r["order_date"]]
        k = "korder" if r["doc"] in kdocs else "other"
        x[k + "_n"] += 1
        x[k + "_value"] += val(r["doc"], r["total"], r["raw"])

    wk0 = today - timedelta(days=today.weekday())
    m0 = today.replace(day=1)
    daylist = [today - timedelta(days=i) for i in range(days) if (today - timedelta(days=i)).isoweekday() <= 5]
    sellers = []
    for name, dd in per.items():
        if name == "?":
            continue
        def span(a, b):
            t = _blank()
            for ds, v in dd.items():
                if a.isoformat() <= ds <= b.isoformat():
                    _add(t, v)
            return _fin(t)
        # eget snitt: samma veckodag de 8 senaste veckorna (dagar före idag)
        same = [dd.get((today - timedelta(days=7 * k)).isoformat()) for k in range(1, 9)]
        same = [s for s in same if s]
        avg = _fin({k: sum(s[k] for s in same) / len(same) for k in _blank()}) if same else None
        if avg:
            for k in ("opened", "contacts", "korder_n", "other_n", "orders_n"):
                avg[k] = round(avg[k], 1)
        tot = span(lo, today)
        if not (tot["opened"] or tot["contacts"] or tot["orders_n"]):
            continue
        sellers.append({"seller": name, "known": name not in unknown, "today": span(today, today), "week": span(wk0, today), "month": span(m0, today),
                        "avg_weekday": avg, "avg_days": len(same),
                        "days": [{"day": d.isoformat(), "wd": WD[d.weekday()], **_fin(dd.get(d.isoformat(), _blank()))} for d in daylist]})
    sellers.sort(key=lambda s: (-s["week"]["orders_value"], s["seller"]))
    team = {p: _fin(_add(_blank(), {k: sum(s[p][k] for s in sellers) for k in _blank()})) for p in ("today", "week", "month")}
    first_open = c.execute("SELECT MIN(day) FROM sa_opens").fetchone()[0]
    return {"today": today.isoformat(), "weekday": WD[today.weekday()], "sellers": sellers, "team": team,
            "korder_articles": sorted(marks), "opens_since": first_open,
            "unknown_refs": [{"ref": k, "orders": v} for k, v in sorted(unknown.items(), key=lambda kv: -kv[1])][:10],
            "notes": ["Kampanj = ordrar med orderraden KORDER (kampanjsystemets märkning). Övrig försäljning = ordrar utan KORDER (defektering, direktorder m.m.).",
                      "En order räknas till den säljare som står som Vår referens i Fortnox. B2B och personer som inte är säljare räknas inte.",
                      "Ordervärde är orderns summa i Fortnox. Öppnade kunder räknas från " + (first_open or "den dag funktionen lades in") + "."]}


def api(h, u):
    with srv.db_lock:
        out = build(srv.db(), days=h.query.get("days") or 14)
    h.send_json(out)


def screen(c):
    """Data för informationsskärmen (vyn 'activity'): dagens och veckans siffror per säljare – inga kundnamn."""
    d = build(c, days=5)
    keys = ("opened", "contacts", "korder_n", "korder_value", "other_n", "other_value", "orders_n", "orders_value")
    return {"today": d["today"], "team": {p: {k: d["team"][p][k] for k in keys} for p in ("today", "week")},
            "sellers": [{"seller": s["seller"], "today": {k: s["today"][k] for k in keys}, "week": {k: s["week"][k] for k in keys}} for s in d["sellers"] if s["known"]][:8]}


ROUTES = [("GET", r"/api/saljaktivitet", api, PERMS)]
