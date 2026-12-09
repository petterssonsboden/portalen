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
"""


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
    h.send_json({"kinds": KINDS, "channels": CHANNELS, "status": STATUS, "counties": crm.COUNTIES, "price_lists": lists, "users": users,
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


ROUTES = [("GET", r"/api/marknad/meta", api_meta, READ),
          ("GET", r"/api/marknad", api_list, READ),
          ("POST", r"/api/marknad", api_add, WRITE),
          ("PUT", r"/api/marknad/(\d+)", api_update, WRITE),
          ("GET", r"/api/marknad/(\d+)/logg", api_log, READ),
          ("GET", r"/api/marknad/(k?\d+)/utfall", api_outcome, READ)]
