"""Säljmötet – en sida som samlar det veckans säljmöte behöver (Mattias 2026-12-09/10: förslag 1 "Säljmötet på måndag", "Du kan jobba vidare").

Allt hämtas ur det som redan finns i Portalen – inget räknas på nytt här:
  * Förra veckan per säljare (säljaktiviteten: kampanj/KORDER och övrigt, öppnade kunder, kontakter).
  * Kampanjveckor de kommande tre veckorna (kampanjregistret) och hur många kampanjorder som lagts i Portalen.
  * Produktionsbesked för mötesveckan och nästa (saknade besked, slutsålt/över besked, kampanjvaror utan besked).
  * Listningar att följa upp, öppna ärenden (försenade och livsmedelssäkerhet först), marknadsplanen två veckor fram, aktiva överskott.
  * Beslut och att göra – punkter med ansvarig och klart-datum. Öppna punkter från tidigare möten följer med tills de bockas av.
Lagersaldot används inte. Inget skickas eller skrivs till Fortnox.
"""
from datetime import date, timedelta

srv = None
PERMS = ("sale", "calls", "calls_admin", "mgmt_view", "manage_users")
SCHEMA = """
CREATE TABLE IF NOT EXISTS sm_points (
  id INTEGER PRIMARY KEY,
  meeting TEXT NOT NULL,          -- mötesveckans måndag
  kind TEXT NOT NULL DEFAULT 'gora',   -- beslut / gora
  text TEXT NOT NULL,
  owner_id INTEGER,
  due TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'oppen',  -- oppen / klar
  done_at TEXT, done_by TEXT,
  created_at TEXT, created_by TEXT, updated_at TEXT
);
"""
KINDS = {"beslut": "Beslut", "gora": "Att göra"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def monday(d):
    return d - timedelta(days=d.weekday())


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _users(c):
    return {r[0]: r[1] or r[2] for r in c.execute("SELECT id, display_name, username FROM users WHERE active=1 AND COALESCE(deleted,0)=0 AND role<>'counter' AND customer_number IS NULL")}


def _safe(fn, default):
    try:
        return fn()
    except Exception as e:   # en del som inte går att räkna ska inte stoppa mötet – visas som fel i den delen
        return {"error": f"{e.__class__.__name__}: {str(e)[:160]}", **(default if isinstance(default, dict) else {})}


def _sales(c, mon):
    import saljaktivitet
    saljaktivitet.srv = saljaktivitet.srv or srv
    b = saljaktivitet.build(c, today=mon - timedelta(days=1))   # söndagen före mötesveckan → "week" = förra veckan
    keep = ("orders_value", "orders_n", "korder_value", "korder_n", "other_value", "other_n", "opened", "contacts", "answered", "pitched", "korder_pct")
    rows = [{"seller": s["seller"], **{k: s["week"].get(k) for k in keep}}
            for s in b["sellers"] if s.get("known")]
    rows.sort(key=lambda x: -(x["orders_value"] or 0))
    return {"week_from": (mon - timedelta(days=7)).isoformat(), "week_to": (mon - timedelta(days=1)).isoformat(), "rows": rows,
            "team": {k: b["team"]["week"].get(k) for k in keep}}


def _campaigns(c, mon):
    lo, hi = mon.isoformat(), (mon + timedelta(days=20)).isoformat()
    out = []
    for r in c.execute("SELECT k.id, k.name, k.price_list, k.date_from, k.date_to, k.status, "
                       "(SELECT COUNT(*) FROM camp_rows WHERE camp_id=k.id) n_rows, "
                       "(SELECT COUNT(*) FROM camp_orders o WHERE o.camp_id=k.id AND o.status<>'makulerad') n_orders, "
                       "(SELECT COALESCE(SUM(total),0) FROM camp_orders o WHERE o.camp_id=k.id AND o.status<>'makulerad') value "
                       "FROM camp k WHERE k.date_to>=? AND k.date_from<=? ORDER BY k.date_from, k.price_list", (lo, hi)):
        d = dict(r)
        d["articles"] = [x[0] for x in c.execute("SELECT a.description FROM camp_rows r LEFT JOIN fx_articles a ON a.article_number=r.article_number WHERE r.camp_id=? ORDER BY r.sort, r.id", (r["id"],))][:12]
        out.append(d)
    return {"rows": out}


def _prod(c, mon):
    import prodbesked
    prodbesked.srv = prodbesked.srv or srv
    weeks = []
    for wk in (mon, mon + timedelta(days=7)):
        o = prodbesked.overview(c, wk)
        rows = o.get("rows", [])
        missing = [r for r in rows if r.get("commit") is None and (r.get("campaign") or (r.get("forecast") or 0) > 0)]
        over = [r for r in rows if r.get("over")]
        weeks.append({"week": o.get("week"), "from": o.get("from"), "to": o.get("to"), "rows": len(rows), "with_commit": sum(1 for r in rows if r.get("commit") is not None),
                      "missing": [{"article": r["article"], "name": r["name"], "campaign": r.get("campaign"), "forecast": r.get("forecast")} for r in missing[:12]],
                      "missing_n": len(missing), "over": [{"article": r["article"], "name": r["name"], "commit": r.get("commit"), "booked": r.get("booked"), "unit": r.get("unit")} for r in over[:12]],
                      "campaign_missing": o.get("campaign_missing") or []})
    return {"weeks": weeks, "day_sv": ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"][prodbesked.day_setting()]}


def _listings(c):
    import listning
    listning.srv = listning.srv or srv
    b = listning.build(c, status="uppfoljning")
    rows = [{"customer": r["customer"], "article": r["article"], "article_number": r["article_number"], "state": r.get("state"), "responsible": r.get("responsible"),
             "listed_on": r.get("listed_on"), "last_order": r.get("last_order")} for r in b["rows"]]
    return {"n": len(rows), "rows": rows[:15]}


def _cases(c, today):
    import arenden
    arenden.srv = arenden.srv or srv
    rows = arenden.build(c, today=today, status="oppna")
    rows.sort(key=lambda x: (not x["food_safety"], not x["overdue"], x["follow_up"] or ""))
    return {"n": len(rows), "overdue": sum(1 for x in rows if x["overdue"]), "food": sum(1 for x in rows if x["food_safety"]),
            "rows": [{"id": x["id"], "customer": x["customer"], "kind": x["kind_sv"], "reason": x["reason_sv"], "owner": x["owner"], "follow_up": x["follow_up"],
                      "overdue": x["overdue"], "food_safety": x["food_safety"], "status": x["status_sv"]} for x in rows[:12]]}


def _marketing(c, mon):
    import marknad
    marknad.srv = marknad.srv or srv
    items = [x for x in marknad.calendar(c, mon, mon + timedelta(days=13)) if x["source"] == "aktivitet" and x.get("status") != "installd"]
    return {"rows": [{"kind": x["kind_sv"], "title": x["title"], "from": x["date_from"], "to": x["date_to"], "channel": x.get("channel_sv"), "owner": x.get("owner"),
             "chain": x.get("price_list"), "status": x.get("status_sv")} for x in items[:15]]}


def _surplus(c, today):
    import overskott
    overskott.srv = overskott.srv or srv
    return {"rows": [{"name": o["name"], "article_number": o["article_number"], "left": o["left"], "unit": o["unit"], "sold": o["sold"], "valid_until": o["valid_until"],
             "best_before": o["best_before"]} for o in overskott.overview(c, today) if o["status"] == "aktiv" and not o["expired"] and o["left"] > 0]}


def points(c, mon):
    users = _users(c)
    rows = []
    for r in c.execute("SELECT * FROM sm_points WHERE meeting=? OR (status='oppen' AND meeting<?) OR (status='klar' AND done_at>=?) ORDER BY status='klar', due='', due, id",
                       (mon.isoformat(), mon.isoformat(), mon.isoformat())):
        d = dict(r)
        d.update({"owner": users.get(r["owner_id"], ""), "kind_sv": KINDS.get(r["kind"], r["kind"]), "carried": r["meeting"] < mon.isoformat(),
                  "overdue": r["status"] == "oppen" and bool(r["due"]) and r["due"] < date.today().isoformat()})
        rows.append(d)
    return rows


def build(c, mon, today=None):
    today = today or date.today()
    return {"meeting": mon.isoformat(), "week": mon.isocalendar()[1], "prev": (mon - timedelta(days=7)).isoformat(), "next": (mon + timedelta(days=7)).isoformat(),
            "sales": _safe(lambda: _sales(c, mon), {"rows": []}),
            "campaigns": _safe(lambda: _campaigns(c, mon), {"rows": []}),
            "production": _safe(lambda: _prod(c, mon), {"weeks": []}),
            "listings": _safe(lambda: _listings(c), {"rows": []}),
            "cases": _safe(lambda: _cases(c, today), {"rows": []}),
            "marketing": _safe(lambda: _marketing(c, mon), {"rows": []}),
            "surplus": _safe(lambda: _surplus(c, today), {"rows": []}),
            "points": points(c, mon), "users": [{"id": k, "name": v} for k, v in sorted(_users(c).items(), key=lambda x: x[1].lower())], "kinds": KINDS,
            "notes": ["Förra veckans försäljning: ordervärde exkl. moms och emballage per säljare (Vår referens), kampanj = KORDER. Källa: säljaktiviteten.",
                      "Lagersaldot används inte. Produktionsbesked saknas = produktionen har inte svarat, inte noll."]}


# ------------------------------------------------------------------ webb
def _who(u):
    return u["display_name"] or u["username"]


def api_get(h, u):
    mon = monday(_d(h.query.get("vecka")) or date.today())
    with srv.db_lock:
        h.send_json(build(srv.db(), mon))


def _clean(c, d, cur=None):
    g = lambda k, dflt="": d.get(k, cur[k] if cur else dflt)
    text = str(g("text") or "").strip()[:500]
    if not text:
        raise srv.ApiError(400, "Skriv vad som ska göras eller vad som beslutades")
    import arenden
    if arenden.scrub(text) != text:
        raise srv.ApiError(400, "Ta bort telefonnummer och e-postadresser ur punkten")
    kind = str(g("kind") or "gora")
    if kind not in KINDS:
        raise srv.ApiError(400, "Okänd typ")
    due = str(g("due") or "").strip()[:10]
    if due and not _d(due):
        raise srv.ApiError(400, "Klart-datum ska vara ÅÅÅÅ-MM-DD")
    try:
        oid = int(g("owner_id") or 0) or None
    except (TypeError, ValueError):
        oid = None
    if oid and oid not in _users(c):
        raise srv.ApiError(400, "Välj ansvarig bland användarna")
    return {"text": text, "kind": kind, "due": due, "owner_id": oid}


def api_add(h, u):
    d = h.body() or {}
    mon = monday(_d(d.get("meeting")) or date.today())
    with srv.db_lock:
        c = srv.db()
        v = _clean(c, d)
        pid = c.execute("INSERT INTO sm_points(meeting, kind, text, owner_id, due, created_at, created_by, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                        (mon.isoformat(), v["kind"], v["text"], v["owner_id"], v["due"], srv.now(), _who(u), srv.now())).lastrowid
        c.commit()
    h.send_json({"ok": True, "id": pid})


def api_update(h, u, pid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM sm_points WHERE id=?", (int(pid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Punkten finns inte")
        v = _clean(c, d, cur)
        st = str(d.get("status", cur["status"]))
        if st not in ("oppen", "klar"):
            raise srv.ApiError(400, "Okänd status")
        done_at, done_by = (cur["done_at"], cur["done_by"]) if st == cur["status"] else ((srv.now(), _who(u)) if st == "klar" else (None, None))
        c.execute("UPDATE sm_points SET kind=?, text=?, owner_id=?, due=?, status=?, done_at=?, done_by=?, updated_at=? WHERE id=?",
                  (v["kind"], v["text"], v["owner_id"], v["due"], st, done_at, done_by, srv.now(), cur["id"]))
        c.commit()
    h.send_json({"ok": True})


ROUTES = [("GET", r"/api/saljmote", api_get, PERMS),
          ("POST", r"/api/saljmote/punkt", api_add, PERMS),
          ("PUT", r"/api/saljmote/punkt/(\d+)", api_update, PERMS)]
