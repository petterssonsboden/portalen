"""Marknadsplan – kalender och uppföljning (etapp 7a i sälj- och marknadsstödet, Mattias 2026-12-09).

Kalendern visar kampanjerna ur kampanjregistret (bara läsning härifrån) och egna aktiviteter: demo, lansering, inlägg/publicering,
utskick och annat – med period, artiklar eller produktgrupp, kedja, län, kanal, ansvarig, kostnad, status och anteckning.
Uppföljning per aktivitet räknas ur ordrarna (orderrader per leveransdag, samma underlag som försäljningsanalysen):
försäljningen av artiklarna/produktgruppen i kedjan och länet under perioden mot lika många dagar närmast före, nya listningar under
och fyra veckor efter perioden, och kostnad per extra kg när det finns en kostnad. Portalen skickar eller publicerar ingenting.
Utkast till utskick, inlägg och demomanus skrivs i chatten (MCP-verktyget marknadsplan ger underlaget).
"""
from datetime import date, timedelta

srv = None
READ = ("mkt_plan", "sale", "calls", "calls_admin", "mgmt_view", "manage_users")
WRITE = ("mkt_plan", "manage_users")
KINDS = {"demo": "Demo", "lansering": "Lansering", "publicering": "Inlägg / publicering", "utskick": "Utskick", "annat": "Annat"}
CHANNELS = {"butik": "Butik", "sociala": "Sociala medier", "nyhetsbrev": "Nyhetsbrev", "b2b": "B2B-portalen", "annat": "Annat"}
STATUS = {"planerad": "Planerad", "genomford": "Genomförd", "installd": "Inställd"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_activity (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  date_from TEXT NOT NULL,
  date_to TEXT NOT NULL,
  articles TEXT NOT NULL DEFAULT '',      -- artikelnummer, kommaseparerade
  product_group TEXT NOT NULL DEFAULT '', -- CATEGORY ur Fortnox, t.ex. KORV eller KORV:JUL
  price_list TEXT NOT NULL DEFAULT '',    -- kedja (prislista), tom = alla
  county TEXT NOT NULL DEFAULT '',        -- län, tomt = alla
  channel TEXT NOT NULL DEFAULT '',
  owner_id INTEGER,
  cost REAL,
  status TEXT NOT NULL DEFAULT 'planerad',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, updated_at TEXT, updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS mkt_log (id INTEGER PRIMARY KEY, activity_id INTEGER, at TEXT, who TEXT, what TEXT);
CREATE TABLE IF NOT EXISTS mkt_test (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  hypothesis TEXT NOT NULL,
  articles TEXT NOT NULL DEFAULT '',
  product_group TEXT NOT NULL DEFAULT '',
  date_from TEXT NOT NULL,
  date_to TEXT NOT NULL,
  test_customers TEXT NOT NULL DEFAULT '',     -- kundnummer, kommaseparerade
  control_customers TEXT NOT NULL DEFAULT '',
  owner_id INTEGER,
  status TEXT NOT NULL DEFAULT 'planerad',      -- planerad / pagar / avslutad
  conclusion TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, updated_at TEXT, updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS mkt_text (
  article_number TEXT PRIMARY KEY,
  text TEXT NOT NULL DEFAULT '',
  facts TEXT NOT NULL DEFAULT '',               -- sakuppgifter som får användas: ursprung, råvara, rökning, hållbarhet …
  status TEXT NOT NULL DEFAULT 'utkast',        -- utkast / godkand
  approved_by TEXT, approved_at TEXT,
  updated_at TEXT, updated_by TEXT
);
CREATE TABLE IF NOT EXISTS mkt_text_log (id INTEGER PRIMARY KEY, article_number TEXT, at TEXT, who TEXT, what TEXT);
"""
TEST_STATUS = {"planerad": "Planerad", "pagar": "Pågår", "avslutad": "Avslutad"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _users(c):
    return {r[0]: r[1] or r[2] for r in c.execute("SELECT id, display_name, username FROM users WHERE active=1 AND COALESCE(deleted,0)=0 AND role<>'counter'")}


def _arts(s):
    return [a.strip() for a in str(s or "").replace(";", ",").split(",") if a.strip()][:40]


def calendar(c, f, t):
    """Aktiviteter och kampanjer som berör perioden f–t (datum), sorterade på startdag."""
    users = _users(c)
    names = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    out = []
    for r in c.execute("SELECT * FROM mkt_activity WHERE date_to>=? AND date_from<=? ORDER BY date_from, id", (f.isoformat(), t.isoformat())):
        d = dict(r)
        d.update({"source": "aktivitet", "kind_sv": KINDS.get(r["kind"], r["kind"]), "channel_sv": CHANNELS.get(r["channel"], r["channel"] or ""),
                  "status_sv": STATUS.get(r["status"], r["status"]), "owner": users.get(r["owner_id"], ""),
                  "article_list": [{"nr": a, "name": names.get(a, "")} for a in _arts(r["articles"])]})
        out.append(d)
    try:
        for r in c.execute("SELECT k.id, k.name, k.price_list, k.date_from, k.date_to, k.status, (SELECT GROUP_CONCAT(article_number) FROM camp_rows WHERE camp_id=k.id) arts "
                           "FROM camp k WHERE k.date_to>=? AND k.date_from<=? AND k.status<>'utkast' ORDER BY k.date_from", (f.isoformat(), t.isoformat())):
            if not r["arts"]:
                continue
            out.append({"id": f"k{r['id']}", "source": "kampanj", "kind": "kampanj", "kind_sv": "Kampanj", "title": f"{r['name']} – {r['price_list']}",
                        "date_from": r["date_from"], "date_to": r["date_to"], "price_list": r["price_list"], "county": "", "channel": "b2b", "channel_sv": "Kampanjregistret",
                        "status_sv": "Publicerad" if r["status"] == "publicerad" else r["status"], "articles": r["arts"],
                        "article_list": [{"nr": a, "name": names.get(a, "")} for a in _arts(r["arts"])], "owner": "", "cost": None, "note": ""})
    except Exception:
        pass
    out.sort(key=lambda x: (x["date_from"], x["source"] != "kampanj", str(x["id"])))
    return out


def outcome(c, act, today=None):
    """Uppföljning av en aktivitet: försäljning under perioden mot lika lång period närmast före, nya listningar och kostnad per extra kg."""
    import salesq, insikter, crm, kpi
    for m in (salesq, insikter, crm, kpi):
        if getattr(m, "srv", None) is None:
            m.srv = srv
    today = today or date.today()
    f, t = _d(act["date_from"]), _d(act["date_to"])
    if not f or not t:
        return {"error": "Perioden saknas"}
    if f > today:
        return {"status": "inte påbörjad", "text": "Aktiviteten har inte börjat – uppföljningen räknas när perioden har startat."}
    t_eff = min(t, today)
    n = (t_eff - f).days + 1
    cf, ct = f - timedelta(days=n), f - timedelta(days=1)
    a = {"fran": f.isoformat(), "till": t_eff.isoformat(), "jamfor": "period", "jamfor_fran": cf.isoformat(), "jamfor_till": ct.isoformat(),
         "grund": "order", "uppdelning": "region" if act.get("county") else "total"}
    if _arts(act.get("articles")):
        a["artikel"] = ",".join(_arts(act["articles"]))
    if act.get("product_group"):
        a["produktgrupp"] = act["product_group"]
    if act.get("price_list"):
        a["kedja"] = act["price_list"]
    if not a.get("artikel") and not a.get("produktgrupp"):
        return {"status": "saknar urval", "text": "Ange artiklar eller produktgrupp på aktiviteten för att följa upp försäljningen."}
    try:
        r = salesq.analyse(c, a, names_ok=False, today=today)
    except ValueError as e:
        return {"error": str(e)}
    row = r.get("totalt") or {}
    if act.get("county"):
        row = next((x for x in r.get("rader", []) if x.get("nyckel") == act["county"]), {"kr": 0, "kg": None, "jmf_kr": 0, "jmf_kg": None})
    kg, pkg = row.get("kg") or 0, row.get("jmf_kg") or 0
    lift_kg = round(kg - pkg, 1)
    lift_kr = round((row.get("kr") or 0) - (row.get("jmf_kr") or 0))
    # nya listningar under perioden och fyra veckor efter
    new_lst = 0
    try:
        arts = set(_arts(act.get("articles")))
        lo, hi = f.isoformat(), (t + timedelta(days=28)).isoformat()
        chain = {x[0] for x in c.execute("SELECT customer_number FROM fx_customers WHERE price_list=?", (act["price_list"],))} if act.get("price_list") else None
        for cn, art in c.execute("SELECT customer_number, article_number FROM crm_listing WHERE status='listad' AND listed_on>=? AND listed_on<=?", (lo, hi)):
            if (not arts or art in arts) and (chain is None or cn in chain):
                new_lst += 1
    except Exception:
        pass
    cost = act.get("cost")
    return {"status": "pågår" if t >= today else "avslutad", "period": f"{f.isoformat()}–{t_eff.isoformat()}", "jamforelse": f"{cf.isoformat()}–{ct.isoformat()}",
            "kr": row.get("kr") or 0, "jmf_kr": row.get("jmf_kr") or 0, "forandring_kr": lift_kr, "forandring_pct": row.get("forandring_pct"),
            "kg": kg or None, "jmf_kg": pkg or None, "forandring_kg": lift_kg if (kg or pkg) else None,
            "nya_listningar": new_lst, "kostnad": cost, "kostnad_per_extra_kg": round(cost / lift_kg, 2) if cost and lift_kg > 0 else None,
            "text": ("Preliminärt – perioden pågår. " if t >= today else "") + "Ordervärde per leveransdag, exkl. moms och emballage, mot lika många dagar närmast före. "
                    "Säsong och andra kampanjer kan påverka; jämförelsen visar samband, inte orsak."}


# ------------------------------------------------------------------ webb
def _clean(c, d, cur=None):
    g = lambda k, dflt="": d.get(k, cur[k] if cur else dflt)
    kind = str(g("kind") or "")
    if kind not in KINDS:
        raise srv.ApiError(400, "Välj typ av aktivitet")
    title = str(g("title") or "").strip()[:160]
    if not title:
        raise srv.ApiError(400, "Ge aktiviteten en rubrik")
    f, t = _d(g("date_from")), _d(g("date_to") or g("date_from"))
    if not f or not t or t < f:
        raise srv.ApiError(400, "Ange period: från och till (ÅÅÅÅ-MM-DD)")
    if (t - f).days > 366:
        raise srv.ApiError(400, "Perioden får vara högst ett år")
    arts = _arts(g("articles"))
    for a in arts:
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (a,)).fetchone():
            raise srv.ApiError(400, f"Artikeln {a} finns inte i Fortnox-registret")
    ch = str(g("channel") or "")
    if ch and ch not in CHANNELS:
        raise srv.ApiError(400, "Okänd kanal")
    st = str(g("status") or "planerad")
    if st not in STATUS:
        raise srv.ApiError(400, "Okänd status")
    try:
        oid = int(g("owner_id") or 0) or None
    except (TypeError, ValueError):
        oid = None
    if oid and oid not in _users(c):
        raise srv.ApiError(400, "Välj ansvarig bland användarna")
    cost = g("cost", None)
    if cost in ("", None):
        cost = None
    else:
        try:
            cost = float(str(cost).replace(",", ".").replace(" ", ""))
        except ValueError:
            raise srv.ApiError(400, "Kostnad ska vara ett belopp")
        if cost < 0:
            raise srv.ApiError(400, "Kostnad kan inte vara negativ")
    import crm
    county = str(g("county") or "")
    if county and county not in crm.COUNTIES:
        raise srv.ApiError(400, "Okänt län")
    return {"kind": kind, "title": title, "date_from": f.isoformat(), "date_to": t.isoformat(), "articles": ",".join(arts),
            "product_group": str(g("product_group") or "").strip().upper()[:40], "price_list": str(g("price_list") or "").strip()[:40], "county": county,
            "channel": ch, "owner_id": oid, "cost": cost, "status": st, "note": str(g("note") or "").strip()[:1000]}


def _who(u):
    return (u["display_name"] or u["username"]) if u else ""


def api_meta(h, u):
    import crm
    with srv.db_lock:
        c = srv.db()
        lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_customers WHERE active=1 AND TRIM(COALESCE(price_list,''))<>''")})
        users = [{"id": k, "name": v} for k, v in sorted(_users(c).items(), key=lambda x: x[1].lower())]
    h.send_json({"kinds": KINDS, "channels": CHANNELS, "status": STATUS, "counties": crm.COUNTIES, "price_lists": lists, "users": users, "test_status": TEST_STATUS,
                 "me": u["id"], "can_edit": any(srv.can(u, p) for p in WRITE)})


def api_list(h, u):
    today = date.today()
    f = _d(h.query.get("fran")) or today - timedelta(days=28)
    t = _d(h.query.get("till")) or today + timedelta(days=56)
    if (t - f).days > 400:
        raise srv.ApiError(400, "Visa högst ett år åt gången")
    with srv.db_lock:
        h.send_json({"from": f.isoformat(), "to": t.isoformat(), "items": calendar(srv.db(), f, t)})


def api_outcome(h, u, aid):
    with srv.db_lock:
        c = srv.db()
        if str(aid).startswith("k"):
            r = c.execute("SELECT k.price_list, k.date_from, k.date_to, (SELECT GROUP_CONCAT(article_number) FROM camp_rows WHERE camp_id=k.id) articles FROM camp k WHERE k.id=?",
                          (int(str(aid)[1:]),)).fetchone()
            act = dict(r) if r else None
        else:
            r = c.execute("SELECT * FROM mkt_activity WHERE id=?", (int(aid),)).fetchone()
            act = dict(r) if r else None
        if not act:
            raise srv.ApiError(404, "Aktiviteten finns inte")
        h.send_json(outcome(c, act))


def api_add(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        v = _clean(c, d)
        ts = srv.now()
        aid = c.execute("INSERT INTO mkt_activity(kind, title, date_from, date_to, articles, product_group, price_list, county, channel, owner_id, cost, status, note, "
                        "created_at, created_by, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (v["kind"], v["title"], v["date_from"], v["date_to"], v["articles"], v["product_group"], v["price_list"], v["county"], v["channel"],
                         v["owner_id"], v["cost"], v["status"], v["note"], ts, u["id"], ts, u["id"])).lastrowid
        c.execute("INSERT INTO mkt_log(activity_id, at, who, what) VALUES(?,?,?,?)", (aid, ts, _who(u), f"ny: {KINDS[v['kind']]} {v['title']}"))
        c.commit()
    h.send_json({"ok": True, "id": aid})


def api_update(h, u, aid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM mkt_activity WHERE id=?", (int(aid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Aktiviteten finns inte")
        v = _clean(c, d, cur)
        ch = [f"{k}: {cur[k]} → {v[k]}" for k in v if str(cur[k] if cur[k] is not None else "") != str(v[k] if v[k] is not None else "")]
        c.execute("UPDATE mkt_activity SET kind=?, title=?, date_from=?, date_to=?, articles=?, product_group=?, price_list=?, county=?, channel=?, owner_id=?, cost=?, "
                  "status=?, note=?, updated_at=?, updated_by=? WHERE id=?",
                  (v["kind"], v["title"], v["date_from"], v["date_to"], v["articles"], v["product_group"], v["price_list"], v["county"], v["channel"], v["owner_id"],
                   v["cost"], v["status"], v["note"], srv.now(), u["id"], cur["id"]))
        c.execute("INSERT INTO mkt_log(activity_id, at, who, what) VALUES(?,?,?,?)", (cur["id"], srv.now(), _who(u), "; ".join(ch)[:1000] or "sparat utan ändring"))
        c.commit()
    h.send_json({"ok": True})


def api_log(h, u, aid):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM mkt_log WHERE activity_id=? ORDER BY id DESC", (int(aid),))]})


# ------------------------------------------------------------------ tester (7b)
def _custs(s):
    return [x.strip() for x in str(s or "").replace(";", ",").split(",") if x.strip()][:200]


def test_result(c, t, today=None):
    """Testbutiker mot jämförelsebutiker: försäljning (orderrader per leveransdag) under testperioden mot lika lång period närmast före.
    Effekt = testbutikernas förändring i procent minus jämförelsebutikernas, och skattade extra kg = testbutikernas utfall minus vad de
    hade sålt om de följt jämförelsebutikernas utveckling."""
    import kpi, salesq, insikter
    for m in (kpi, salesq, insikter):
        if getattr(m, "srv", None) is None:
            m.srv = srv
    today = today or date.today()
    f, to = _d(t["date_from"]), _d(t["date_to"])
    if f > today:
        return {"status": "inte påbörjat", "text": "Testet har inte börjat."}
    te = min(to, today)
    n = (te - f).days + 1
    bf, bt = f - timedelta(days=n), f - timedelta(days=1)
    arts = set(_arts(t.get("articles")))
    grp = (t.get("product_group") or "").upper()
    cats = salesq.categories(c) if grp else {}
    tc, cc = set(_custs(t.get("test_customers"))), set(_custs(t.get("control_customers")))
    names = {r[0]: r[1] for r in c.execute("SELECT customer_number, name FROM fx_customers")}
    per = {cn: [0.0, 0.0, 0.0, 0.0] for cn in tc | cc}   # kg nu, kg före, kr nu, kr före
    F, TE, BF, BT = f.isoformat(), te.isoformat(), bf.isoformat(), bt.isoformat()
    for od, dd, doc, cn, art, q, v, kg in kpi.lines(c):
        cn = str(cn)
        if cn not in per:
            continue
        if arts and art not in arts:
            continue
        if grp:
            m_, s_ = cats.get(art, ("", ""))
            if grp not in (m_, f"{m_}:{s_}" if s_ else m_):
                continue
        d = dd[:10]
        k = kg if kg is not None else 0
        if F <= d <= TE:
            per[cn][0] += k; per[cn][2] += v
        elif BF <= d <= BT:
            per[cn][1] += k; per[cn][3] += v
    def grp_sum(s):
        return [sum(per[cn][i] for cn in s) for i in range(4)]
    T, C = grp_sum(tc), grp_sum(cc)
    pct = lambda a, b: round((a - b) / b * 100, 1) if b else None
    use_kg = T[1] > 0 and C[1] > 0
    i0, i1 = (0, 1) if use_kg else (2, 3)
    tp, cp = pct(T[i0], T[i1]), pct(C[i0], C[i1])
    effect = round(tp - cp, 1) if tp is not None and cp is not None else None
    extra = round(T[i0] - T[i1] * (C[i0] / C[i1]), 1) if C[i1] and T[i1] else None
    warn = []
    if len(tc) < 3 or len(cc) < 3:
        warn.append("Färre än tre butiker i någon grupp – resultatet är osäkert.")
    if not C[i1]:
        warn.append("Jämförelsebutikerna sålde inget före testet – effekten kan inte räknas.")
    if te < to:
        warn.append("Testet pågår – preliminärt.")
    rows = [{"kund": cn, "namn": names.get(cn, ""), "grupp": "test" if cn in tc else "jämförelse", "kg": round(per[cn][0], 1), "jmf_kg": round(per[cn][1], 1),
             "kr": round(per[cn][2]), "jmf_kr": round(per[cn][3])} for cn in sorted(per, key=lambda x: (x not in tc, names.get(x, "")))]
    return {"status": "pågår" if te < to else "avslutat", "period": f"{F}–{TE}", "jamforelse": f"{BF}–{BT}", "matt": "kg" if use_kg else "kr",
            "test": {"butiker": len(tc), "nu": round(T[i0], 1), "fore": round(T[i1], 1), "forandring_pct": tp},
            "jamforelsegrupp": {"butiker": len(cc), "nu": round(C[i0], 1), "fore": round(C[i1], 1), "forandring_pct": cp},
            "effekt_procentenheter": effect, "extra": extra, "varningar": warn, "butiker": rows,
            "text": "Effekt = testbutikernas förändring minus jämförelsebutikernas, i procentenheter. Extra = testbutikernas utfall minus vad de hade sålt med "
                    "jämförelsebutikernas utveckling. Visar samband, inte säkert orsak."}


def _clean_test(c, d, cur=None):
    g = lambda k, dflt="": d.get(k, cur[k] if cur else dflt)
    title = str(g("title") or "").strip()[:160]
    if not title:
        raise srv.ApiError(400, "Ge testet en rubrik")
    hyp = str(g("hypothesis") or "").strip()[:1000]
    if not hyp:
        raise srv.ApiError(400, "Skriv hypotesen – vad tror ni händer och varför?")
    f, t = _d(g("date_from")), _d(g("date_to"))
    if not f or not t or t < f:
        raise srv.ApiError(400, "Ange period: från och till (ÅÅÅÅ-MM-DD)")
    if (t - f).days > 180:
        raise srv.ApiError(400, "Ett test får vara högst ett halvår")
    arts = _arts(g("articles"))
    for a in arts:
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (a,)).fetchone():
            raise srv.ApiError(400, f"Artikeln {a} finns inte i Fortnox-registret")
    grp = str(g("product_group") or "").strip().upper()[:40]
    if not arts and not grp:
        raise srv.ApiError(400, "Ange artiklar eller produktgrupp")
    tc, cc = _custs(g("test_customers")), _custs(g("control_customers"))
    if not tc or not cc:
        raise srv.ApiError(400, "Välj minst en testbutik och en jämförelsebutik")
    if set(tc) & set(cc):
        raise srv.ApiError(400, "En butik kan inte vara både test- och jämförelsebutik")
    for cn in tc + cc:
        if not c.execute("SELECT 1 FROM fx_customers WHERE customer_number=?", (cn,)).fetchone():
            raise srv.ApiError(400, f"Kunden {cn} finns inte")
    st = str(g("status") or "planerad")
    if st not in TEST_STATUS:
        raise srv.ApiError(400, "Okänd status")
    concl = str(g("conclusion") or "").strip()[:2000]
    if st == "avslutad" and not concl:
        raise srv.ApiError(400, "Skriv slutsatsen innan testet avslutas")
    try:
        oid = int(g("owner_id") or 0) or None
    except (TypeError, ValueError):
        oid = None
    if oid and oid not in _users(c):
        raise srv.ApiError(400, "Välj ansvarig bland användarna")
    return {"title": title, "hypothesis": hyp, "articles": ",".join(arts), "product_group": grp, "date_from": f.isoformat(), "date_to": t.isoformat(),
            "test_customers": ",".join(tc), "control_customers": ",".join(cc), "owner_id": oid, "status": st, "conclusion": concl}


TEST_COLS = ("title", "hypothesis", "articles", "product_group", "date_from", "date_to", "test_customers", "control_customers", "owner_id", "status", "conclusion")


def tests(c):
    users = _users(c)
    names = {r[0]: r[1] for r in c.execute("SELECT customer_number, name FROM fx_customers")}
    out = []
    for r in c.execute("SELECT * FROM mkt_test ORDER BY date_from DESC, id DESC"):
        d = dict(r)
        d.update({"owner": users.get(r["owner_id"], ""), "status_sv": TEST_STATUS.get(r["status"], r["status"]),
                  "test_list": [{"nr": x, "name": names.get(x, "")} for x in _custs(r["test_customers"])],
                  "control_list": [{"nr": x, "name": names.get(x, "")} for x in _custs(r["control_customers"])]})
        out.append(d)
    return out


def api_tests(h, u):
    with srv.db_lock:
        h.send_json({"tests": tests(srv.db())})


def api_test_add(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        v = _clean_test(c, d)
        ts = srv.now()
        tid = c.execute(f"INSERT INTO mkt_test({', '.join(TEST_COLS)}, created_at, created_by, updated_at, updated_by) VALUES({','.join('?' * (len(TEST_COLS) + 4))})",
                        tuple(v[k] for k in TEST_COLS) + (ts, u["id"], ts, u["id"])).lastrowid
        c.execute("INSERT INTO mkt_log(activity_id, at, who, what) VALUES(?,?,?,?)", (-tid, ts, _who(u), f"nytt test: {v['title']}"))
        c.commit()
    h.send_json({"ok": True, "id": tid})


def api_test_update(h, u, tid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM mkt_test WHERE id=?", (int(tid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Testet finns inte")
        v = _clean_test(c, d, cur)
        ch = [f"{k}: {cur[k]} → {v[k]}" for k in TEST_COLS if str(cur[k] if cur[k] is not None else "") != str(v[k] if v[k] is not None else "")]
        c.execute(f"UPDATE mkt_test SET {', '.join(k + '=?' for k in TEST_COLS)}, updated_at=?, updated_by=? WHERE id=?",
                  tuple(v[k] for k in TEST_COLS) + (srv.now(), u["id"], cur["id"]))
        c.execute("INSERT INTO mkt_log(activity_id, at, who, what) VALUES(?,?,?,?)", (-cur["id"], srv.now(), _who(u), "; ".join(ch)[:1000] or "sparat utan ändring"))
        c.commit()
    h.send_json({"ok": True})


def api_test_result(h, u, tid):
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM mkt_test WHERE id=?", (int(tid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Testet finns inte")
        h.send_json(test_result(c, dict(r)))


def api_test_log(h, u, tid):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM mkt_log WHERE activity_id=? ORDER BY id DESC", (-int(tid),))]})


def api_customers(h, u):
    """Kundsök för testbutiker. Inga kontaktuppgifter."""
    words = (h.query.get("q") or "").lower().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT customer_number, name, city, price_list FROM fx_customers WHERE active=1 ORDER BY name COLLATE NOCASE").fetchall()
    out = [{"customer_number": r[0], "name": r[1], "city": r[2] or "", "price_list": r[3] or ""} for r in rows
           if all(w in f"{r[1]} {r[0]} {r[2] or ''} {r[3] or ''}".lower() for w in words)]
    h.send_json({"customers": out[:40]})


# ------------------------------------------------------------------ godkänd produkttext (7b)
def texts(c, only_approved=False, arts=None):
    names = {r[0]: r[1] or "" for r in c.execute("SELECT article_number, description FROM fx_articles")}
    q = "SELECT * FROM mkt_text" + (" WHERE status='godkand'" if only_approved else "") + " ORDER BY article_number"
    out = []
    for r in c.execute(q):
        if arts is not None and r["article_number"] not in arts:
            continue
        d = dict(r)
        d["name"] = names.get(r["article_number"], "")
        out.append(d)
    return out


def api_texts(h, u):
    with srv.db_lock:
        h.send_json({"texts": texts(srv.db()), "can_approve": any(srv.can(u, p) for p in WRITE)})


def api_text_put(h, u, art):
    d = h.body() or {}
    import arenden
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
            raise srv.ApiError(404, "Artikeln finns inte i Fortnox-registret")
        cur = c.execute("SELECT * FROM mkt_text WHERE article_number=?", (art,)).fetchone()
        text = str(d.get("text", cur["text"] if cur else "") or "").strip()[:2000]
        facts = str(d.get("facts", cur["facts"] if cur else "") or "").strip()[:2000]
        if not text:
            raise srv.ApiError(400, "Skriv produkttexten")
        if arenden.scrub(text) != text or arenden.scrub(facts) != facts:
            raise srv.ApiError(400, "Ta bort telefonnummer och e-postadresser ur texten")
        approve = bool(d.get("approve"))
        who, ts = _who(u), srv.now()
        changed = not cur or cur["text"] != text or cur["facts"] != facts
        if approve:
            st, ab, at = "godkand", who, ts
        elif changed:
            st, ab, at = "utkast", None, None      # en ändrad text måste godkännas igen
        else:
            st, ab, at = cur["status"], cur["approved_by"], cur["approved_at"]
        c.execute("INSERT INTO mkt_text(article_number, text, facts, status, approved_by, approved_at, updated_at, updated_by) VALUES(?,?,?,?,?,?,?,?) "
                  "ON CONFLICT(article_number) DO UPDATE SET text=excluded.text, facts=excluded.facts, status=excluded.status, approved_by=excluded.approved_by, "
                  "approved_at=excluded.approved_at, updated_at=excluded.updated_at, updated_by=excluded.updated_by", (art, text, facts, st, ab, at, ts, who))
        c.execute("INSERT INTO mkt_text_log(article_number, at, who, what) VALUES(?,?,?,?)", (art, ts, who, ("godkänd" if approve else "ändrad – utkast" if changed else "sparad")))
        c.commit()
    h.send_json({"ok": True, "status": st})


def api_text_log(h, u, art):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM mkt_text_log WHERE article_number=? ORDER BY id DESC", (art,))]})


def api_articles(h, u):
    words = (h.query.get("q") or "").lower().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT article_number, description FROM fx_articles WHERE active=1 ORDER BY article_number").fetchall()
    h.send_json({"articles": [{"nr": r[0], "name": r[1] or ""} for r in rows if all(w in f"{r[0]} {r[1] or ''}".lower() for w in words)][:40]})


ROUTES = [("GET", r"/api/marknad/meta", api_meta, READ),
          ("GET", r"/api/marknad", api_list, READ),
          ("POST", r"/api/marknad", api_add, WRITE),
          ("PUT", r"/api/marknad/(\d+)", api_update, WRITE),
          ("GET", r"/api/marknad/(\d+)/logg", api_log, READ),
          ("GET", r"/api/marknad/(k?\d+)/utfall", api_outcome, READ),
          ("GET", r"/api/marknad/kunder", api_customers, READ),
          ("GET", r"/api/marknad/artiklar", api_articles, READ),
          ("GET", r"/api/marknad/tester", api_tests, READ),
          ("POST", r"/api/marknad/tester", api_test_add, WRITE),
          ("PUT", r"/api/marknad/tester/(\d+)", api_test_update, WRITE),
          ("GET", r"/api/marknad/tester/(\d+)/resultat", api_test_result, READ),
          ("GET", r"/api/marknad/tester/(\d+)/logg", api_test_log, READ),
          ("GET", r"/api/marknad/texter", api_texts, READ),
          ("PUT", r"/api/marknad/texter/([^/]+)", api_text_put, WRITE),
          ("GET", r"/api/marknad/texter/([^/]+)/logg", api_text_log, READ)]
