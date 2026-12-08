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
    x["korder_pct"] = round(x["korder_value"] / x["orders_value"] * 100) if x["orders_value"] else None  # kampanjens andel av ordervärdet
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
    # Mattias 2026-12-08: säljaraktiviteten ska framhäva kampanjordrarna – flest kampanjkronor i veckan först
    sellers.sort(key=lambda s: (-s["week"]["korder_value"], -s["week"]["korder_n"], -s["week"]["orders_value"], s["seller"]))
    team = {p: _fin(_add(_blank(), {k: sum(s[p][k] for s in sellers) for k in _blank()})) for p in ("today", "week", "month")}
    first_open = c.execute("SELECT MIN(day) FROM sa_opens").fetchone()[0]
    return {"today": today.isoformat(), "weekday": WD[today.weekday()], "sellers": sellers, "team": team,
            "korder_articles": sorted(marks), "opens_since": first_open,
            "unknown_refs": [{"ref": k, "orders": v} for k, v in sorted(unknown.items(), key=lambda kv: -kv[1])][:10],
            "notes": ["Kampanj = ordrar med orderraden KORDER (kampanjsystemets märkning). Övrig försäljning = ordrar utan KORDER (defektering, direktorder m.m.).",
                      "En order räknas till den säljare som står som Vår referens i Fortnox. B2B och personer som inte är säljare räknas inte.",
                      "Ordervärde är exkl. moms och utan emballage och frakt. Säljarna står i ordning efter veckans kampanjordrar. Öppnade kunder räknas från " + (first_open or "den dag funktionen lades in") + "."]}


def api(h, u):
    with srv.db_lock:
        out = build(srv.db(), days=h.query.get("days") or 14)
    h.send_json(out)


def screen(c):
    """Data för informationsskärmen (vyn 'activity'): dagens och veckans siffror per säljare – inga kundnamn."""
    d = build(c, days=5)
    keys = ("opened", "contacts", "korder_n", "korder_value", "korder_pct", "other_n", "other_value", "orders_n", "orders_value")
    return {"today": d["today"], "team": {p: {k: d["team"][p][k] for k in keys} for p in ("today", "week")},
            "sellers": [{"seller": s["seller"], "today": {k: s["today"][k] for k in keys}, "week": {k: s["week"][k] for k in keys}} for s in d["sellers"] if s["known"]][:8]}


def korder(c, today=None):
    """Skärmen "Säljarna – kampanjorder" (Mattias 2026-12-08: visa säljarna vad de gör och uppmuntra till arbete).

    Tanken: varje säljare jämförs med SIG SJÄLV – inte med ett påhittat mål. Allt räknas ur kampanjordrarna (order med raden KORDER)
    där säljaren står som Vår referens, på orderdatum. Värde = exkl. moms, utan emballage och frakt. Inga kundnamn lämnar servern.
      * idag och veckan (mån–sön): antal kampanjorder, värde och antal olika kunder
      * mot eget snitt: veckans värde mot säljarens genomsnittliga kampanjvecka de senaste åtta veckorna (alla åtta veckorna räknas,
        även veckor utan kampanjorder) – Mattias 2026-12-08: "mot deras snitt de senaste 8 veckorna"
      * dag för dag mån–fre, dagar i rad med minst en kampanjorder, bästa dag i perioden
      * laget: veckan mot förra veckan vid samma tid, och mot bästa veckan av de åtta senaste
    B2B (order kunden lagt själv) och Mattias visas som egna rader märkta "ej säljare" (Mattias 2026-12-08) men räknas inte i lagets
    siffror. Bara den som har minst en kampanjorder i perioden står med – att ha öppnat kunder räcker inte (då kom "Administratör" med)."""
    import crm
    import insikter
    import signage
    today = today or date.today()
    wk0 = today - timedelta(days=today.weekday())
    lo = wk0 - timedelta(weeks=8)
    los = lo.isoformat()
    try:
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        marks = set()
    rmap, sysr, b2b = crm.ref_map(c), crm.system_refs(), crm._norm("B2B")
    per = defaultdict(lambda: defaultdict(lambda: {"n": 0, "value": 0.0, "cust": set()}))   # säljare -> dag -> tal
    team = defaultdict(lambda: {"n": 0, "value": 0.0, "cust": set()})
    self_, system = {"n": 0, "value": 0.0}, set()
    if marks:
        val = signage.order_values(c, los)
        q = ("SELECT o.doc, o.order_date d, TRIM(COALESCE(o.our_ref,'')) ref, o.customer_number cn FROM fx_orders o WHERE o.cancelled=0 AND o.order_date>=? AND o.order_date<=? "
             "AND EXISTS (SELECT 1 FROM fx_order_rows r WHERE r.doc=o.doc AND r.article_number IN (%s))" % ",".join("?" * len(marks)))
        for r in c.execute(q, (los, today.isoformat(), *sorted(marks))):
            v = val(r["doc"])
            nrm = crm._norm(r["ref"])
            if nrm == b2b and r["d"] >= wk0.isoformat():
                self_["n"] += 1
                self_["value"] += v
            if not r["ref"]:
                continue
            if crm.is_system_ref(r["ref"], sysr):   # B2B och personer som inte är säljare: egen rad, inte i lagets siffror
                name = "B2B" if nrm == b2b else "Mattias Vestberg" if ("mattias" in nrm or "matte" in nrm or "estberg" in nrm) else r["ref"]
                system.add(name)
                targets = (per[name][r["d"]],)
            else:
                targets = (team[r["d"]],) + ((per[rmap[nrm]][r["d"]],) if nrm in rmap else ())
            for x in targets:
                x["n"] += 1
                x["value"] += v
                x["cust"].add(r["cn"])
    us = _user_sellers(c)
    act = defaultdict(lambda: {"opened": 0, "contacts": 0})
    for r in c.execute("SELECT user_id, COUNT(*) n FROM sa_opens WHERE day=? GROUP BY user_id", (today.isoformat(),)):
        act[us.get(r["user_id"], "?")]["opened"] += r["n"]
    for r in c.execute("SELECT user_id, COUNT(*) n FROM rl_contacts WHERE substr(at,1,10)=? AND user_id IS NOT NULL GROUP BY user_id", (today.isoformat(),)):
        act[us.get(r["user_id"], "?")]["contacts"] += r["n"]

    def span(dd, a, b):
        t = {"n": 0, "value": 0.0, "cust": set()}
        for ds, v in dd.items():
            if a.isoformat() <= ds <= b.isoformat():
                t["n"] += v["n"]
                t["value"] += v["value"]
                t["cust"] |= v["cust"]
        return {"n": t["n"], "value": round(t["value"]), "customers": len(t["cust"])}

    off = today - wk0   # så här långt in i veckan
    weeks = [wk0 - timedelta(weeks=k) for k in range(1, 9)]

    def workdays_back(d):
        while True:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                return d

    sellers, hi = [], []
    for name in set(per):
        dd = per.get(name, {})
        full = [span(dd, w, w + timedelta(days=6))["value"] for w in weeks]   # alla åtta veckorna, även de utan kampanjorder
        wk, td = span(dd, wk0, today), span(dd, today, today)
        pace_avg = round(sum(full) / len(full)) if any(full) else None
        best_day = max((round(v["value"]) for ds, v in dd.items() if ds < today.isoformat()), default=0)
        d, streak = today if td["n"] else workdays_back(today), 0
        while d >= lo and dd.get(d.isoformat(), {}).get("n"):
            streak += 1
            d = workdays_back(d)
        a = act.get(name, {"opened": 0, "contacts": 0})
        if not (wk["n"] or any(full)):
            continue
        s = {"seller": name, "system": name in system, "today": td, "week": wk, "opened": a["opened"], "contacts": a["contacts"],
             "days": [dd.get((wk0 + timedelta(days=i)).isoformat(), {}).get("n", 0) if wk0 + timedelta(days=i) <= today else None for i in range(5)],
             "pace_avg": pace_avg, "pace_pct": round(wk["value"] / pace_avg * 100) if pace_avg else None,
             "avg_week": pace_avg, "best_week": max(full, default=0),
             "streak": streak, "record_day": bool(td["value"] and best_day and td["value"] > best_day)}
        sellers.append(s)
        if s["system"]:
            continue
        short = name.split()[0]
        if s["record_day"]:
            hi.append((0, f"{short} har sin bästa kampanjdag på åtta veckor – {round(td['value']):,} kr".replace(",", " ")))
        if s["avg_week"] and wk["value"] > s["avg_week"]:
            hi.append((1, f"{short} har redan passerat sitt eget veckosnitt"))
        if streak >= 3:
            hi.append((2, f"{short} har lagt kampanjorder {streak} arbetsdagar i rad"))
    sellers.sort(key=lambda s: (s["system"], -s["week"]["value"], -s["week"]["n"], s["seller"]))
    t_wk, t_td = span(team, wk0, today), span(team, today, today)
    last_same, last_full = span(team, weeks[0], weeks[0] + off), span(team, weeks[0], weeks[0] + timedelta(days=6))
    best = max(((span(team, w, w + timedelta(days=6))["value"], w) for w in weeks), default=(0, None))
    if last_same["value"] and t_wk["value"] > last_same["value"]:
        hi.append((1, "Laget ligger före förra veckan vid samma tid"))
    if best[0] and t_wk["value"] > best[0]:
        hi.insert(0, (0, "Ny bästa kampanjvecka för laget på åtta veckor"))
    if not t_td["n"] and today.weekday() < 5:
        hi.append((9, "Ingen kampanjorder inskriven än i dag"))
    return {"today": today.isoformat(), "weekday": WD[today.weekday()], "week_nr": today.isocalendar()[1], "has_marks": bool(marks),
            "team": {"today": t_td, "week": t_wk, "last_same": last_same, "last_week": last_full,
                     "vs_last_pct": round((t_wk["value"] / last_same["value"] - 1) * 100) if last_same["value"] else None,
                     "best_week": {"value": best[0], "nr": best[1].isocalendar()[1]} if best[0] else None,
                     "best_pct": round(t_wk["value"] / best[0] * 100) if best[0] else None},
            "self": {"n": self_["n"], "value": round(self_["value"])},
            "sellers": sellers[:10], "highlights": [t for _, t in sorted(hi, key=lambda x: x[0])][:4]}


def korder_api(h, u):
    with srv.db_lock:
        out = korder(srv.db())
    h.send_json(out)


ROUTES = [("GET", r"/api/saljaktivitet", api, PERMS),
          ("GET", r"/api/saljaktivitet/kampanj", korder_api, PERMS)]
