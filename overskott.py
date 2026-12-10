"""Överskott – en egen ordertyp som följer direktorderns regler (Mattias 2026-12-09).

Ett överskott läggs upp med artikel, antal, bäst före, sista dag, vilka kedjor (prislistor) eller kunder som får se det, och en
prisgräns: antingen ett LÄGSTA PRIS i kronor eller en HÖGSTA RABATT i procent på kundens vanliga pris ("Vi sätter ett lägsta pris
säljaren får sätta på det … eller en lägsta procent"). Kundpriset (det kunden får när den beställer själv) anges på samma sätt och
kan aldrig vara under gränsen. Säljaren kan sätta eget pris per order men aldrig under gränsen – servern stoppar det.

Beställningen görs som en direktorder: kundens leveransdagar, emballaget först, Vår/Er referens, mejl till orderkontoret. En order
med överskott får märkningsraden OORDER (Överskottsorder, samma upplägg som KORDER för kampanjer – "det ska få en egen artikel").
Antalet räknas ned med det som ligger på direktorder som inte är makulerade; det går inte att sälja mer än som finns.
Portalen skriver ingenting till Fortnox. Lagersaldot används inte (opålitligt) – antalet i överskottet är det som gäller.
"""
import re
from datetime import date

srv = None
MARK = "OORDER"
MARK_NAME = "Överskottsorder"
READ = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")
WRITE = ("calls_admin", "mgmt_view", "manage_users")
KINDS = {"pris": "Lägsta pris (kr)", "rabatt": "Högsta rabatt (%)"}
STATUS = {"utkast": "Utkast", "aktiv": "Aktiv", "avslutad": "Avslutad"}   # utkast syns inte för kunderna (som en kampanjvecka som inte är aktiv)
SCHEMA = """
CREATE TABLE IF NOT EXISTS ovs_offers (
  id INTEGER PRIMARY KEY,
  article_number TEXT NOT NULL,
  qty REAL NOT NULL,
  best_before TEXT NOT NULL DEFAULT '',
  valid_until TEXT NOT NULL,
  floor_kind TEXT NOT NULL DEFAULT 'pris',   -- pris = lägsta pris i kr, rabatt = högsta rabatt i % på kundens pris
  floor_value REAL NOT NULL,
  cust_value REAL NOT NULL,                  -- kundens pris (kr) eller kundens rabatt (%) när kunden beställer själv
  lists TEXT NOT NULL DEFAULT '',            -- prislistor (kedjor), kommaseparerade; tomt + inga kunder = alla
  customers TEXT NOT NULL DEFAULT '',        -- kundnummer, kommaseparerade
  message TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'aktiv',
  created_at TEXT, created_by INTEGER, updated_at TEXT, updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS ovs_log (id INTEGER PRIMARY KEY, offer_id INTEGER, at TEXT, who TEXT, what TEXT);
"""


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()
    import kampanjorder as ko   # kundinloggningen får se sina överskott (inget annat härifrån)
    ko.CUSTOMER_OK = tuple(f for f in ko.CUSTOMER_OK if f is not for_customer_api) + (for_customer_api,)


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _split(s, n=300):
    return [x.strip() for x in re.split(r"[,;\s]+", str(s or "")) if x.strip()][:n]


def _num(v, what):
    try:
        x = float(str(v).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        raise srv.ApiError(400, f"{what} måste vara en siffra")
    if x != x:
        raise srv.ApiError(400, f"{what} måste vara en siffra")
    return x


def sold(c, oid):
    """Antal som ligger på direktorder (inte makulerade) för överskottet."""
    r = c.execute("SELECT COALESCE(SUM(r.qty),0) FROM do_rows r JOIN do_orders o ON o.id=r.order_id WHERE r.offer_id=? AND o.status<>'makulerad'", (oid,)).fetchone()
    return float(r[0] or 0)


def left(c, o):
    return round(max(0.0, float(o["qty"]) - sold(c, o["id"])), 3)


def floor_price(o, list_price):
    """Lägsta tillåtna à-pris för en kund."""
    if o["floor_kind"] == "rabatt":
        return None if list_price is None else round(list_price * (1 - o["floor_value"] / 100), 2)
    return round(o["floor_value"], 2)


def cust_price(o, list_price):
    """À-priset när kunden beställer själv."""
    if o["floor_kind"] == "rabatt":
        return None if list_price is None else round(list_price * (1 - o["cust_value"] / 100), 2)
    return round(o["cust_value"], 2)


def in_scope(o, cust):
    lists, custs = set(_split(o["lists"])), set(_split(o["customers"]))
    if not lists and not custs:
        return True
    return cust["customer_number"] in custs or (cust.get("price_list") or "") in lists


def active(o, today=None):
    today = today or date.today()
    return o["status"] == "aktiv" and (_d(o["valid_until"]) or today) >= today


def for_customer(c, cust, pricer, today=None, own=False):
    """Aktiva överskott med något kvar som kunden får se, med kundens priser."""
    out = []
    for o in c.execute("SELECT * FROM ovs_offers WHERE status='aktiv' ORDER BY valid_until, id"):
        if not active(o, today) or not in_scope(o, cust):
            continue
        a = pricer.article(o["article_number"])
        if not a or not a["active"]:
            continue
        lft = left(c, o)
        if lft <= 0:
            continue
        info = pricer.info(a)
        lp = info["price"]
        cp, fp = cust_price(o, lp), floor_price(o, lp)
        if cp is None or fp is None:
            continue   # kundens pris saknas och gränsen är en rabatt – kan inte räknas, visas inte
        d = {"offer": o["id"], "article": a["article_number"], "name": a["description"] or "", "unit": a["unit"] or "st", "left": lft,
             "best_before": o["best_before"], "valid_until": o["valid_until"], "message": o["message"], "price": cp, "list_price": lp,
             "vat": info["vat"], "pack": info["pack"]}
        if not own:
            d.update({"floor": fp, "floor_kind": o["floor_kind"], "floor_value": o["floor_value"]})
        out.append(d)
    return out


def check_row(c, oid, cust, list_price, price, own, today=None):
    """Kontroll för en överskottsrad i en direktorder. Returnerar (offer, pris). Kastar ApiError med begriplig text."""
    o = c.execute("SELECT * FROM ovs_offers WHERE id=?", (oid,)).fetchone()
    if not o or not active(o, today):
        raise srv.ApiError(400, "Överskottet är inte längre aktivt")
    if not in_scope(o, cust):
        raise srv.ApiError(400, "Överskottet gäller inte den här kunden")
    fp, cp = floor_price(o, list_price), cust_price(o, list_price)
    if fp is None or cp is None:
        raise srv.ApiError(400, "Kundens pris saknas – överskottets rabatt kan inte räknas")
    if own or price in (None, ""):
        return o, cp
    p = round(_num(price, "Priset"), 2)
    if p < fp - 0.004:
        raise srv.ApiError(400, f"Lägsta pris för överskottet är {fp:.2f} kr".replace(".", ","))
    return o, p


# ------------------------------------------------------------------ administration
COLS = ("article_number", "qty", "best_before", "valid_until", "floor_kind", "floor_value", "cust_value", "lists", "customers", "message", "status")


def _clean(c, d, cur=None):
    g = lambda k, dflt="": d.get(k, cur[k] if cur else dflt)
    art = str(g("article_number") or "").strip()
    a = c.execute("SELECT article_number, active FROM fx_articles WHERE article_number=?", (art,)).fetchone()
    if not a:
        raise srv.ApiError(400, "Välj en artikel ur Fortnox-registret")
    if art.upper() in (MARK, "KORDER"):
        raise srv.ApiError(400, "Märkningsartiklar kan inte säljas som överskott")
    qty = _num(g("qty"), "Antal")
    if qty <= 0 or qty > 1_000_000:
        raise srv.ApiError(400, "Antal måste vara större än 0")
    if cur:
        s = sold(c, cur["id"])
        if qty < s - 1e-9:
            raise srv.ApiError(400, f"Antalet kan inte vara lägre än det som redan är sålt ({s:g})")
    vu = _d(g("valid_until"))
    if not vu:
        raise srv.ApiError(400, "Ange sista beställningsdag")
    if (not cur or vu.isoformat() != cur["valid_until"]) and vu < date.today():
        raise srv.ApiError(400, "Sista beställningsdag kan inte vara passerad")
    bb = str(g("best_before") or "").strip()[:10]
    if bb and not _d(bb):
        raise srv.ApiError(400, "Bäst före ska vara ett datum (ÅÅÅÅ-MM-DD)")
    kind = str(g("floor_kind") or "pris")
    if kind not in KINDS:
        raise srv.ApiError(400, "Välj lägsta pris eller högsta rabatt")
    fv, cv = _num(g("floor_value"), "Gränsen"), _num(g("cust_value"), "Kundpriset")
    if kind == "pris":
        if fv <= 0:
            raise srv.ApiError(400, "Lägsta pris måste vara större än 0")
        if cv < fv:
            raise srv.ApiError(400, "Kundpriset kan inte vara lägre än lägsta pris")
    else:
        if not (0 <= fv < 100):
            raise srv.ApiError(400, "Högsta rabatt ska vara mellan 0 och 99 %")
        if not (0 <= cv <= fv):
            raise srv.ApiError(400, "Kundens rabatt kan inte vara större än högsta rabatt")
    lists = _split(g("lists"))
    known = {r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_customers WHERE TRIM(COALESCE(price_list,''))<>''")}
    for pl in lists:
        if pl not in known:
            raise srv.ApiError(400, f"Okänd prislista {pl}")
    custs = _split(g("customers"))
    for cn in custs:
        if not c.execute("SELECT 1 FROM fx_customers WHERE customer_number=?", (cn,)).fetchone():
            raise srv.ApiError(400, f"Kunden {cn} finns inte")
    st = str(g("status") or "aktiv")
    if st not in STATUS:
        raise srv.ApiError(400, "Okänd status")
    import arenden
    msg = str(g("message") or "").strip()[:500]
    if arenden.scrub(msg) != msg:
        raise srv.ApiError(400, "Ta bort telefonnummer och e-postadresser ur meddelandet")
    return {"article_number": art, "qty": qty, "best_before": bb, "valid_until": vu.isoformat(), "floor_kind": kind, "floor_value": round(fv, 2),
            "cust_value": round(cv, 2), "lists": ",".join(lists), "customers": ",".join(custs), "message": msg, "status": st}


def _who(u):
    return (u["display_name"] or u["username"]) if u else ""


def overview(c, today=None):
    today = today or date.today()
    names = {r[0]: (r[1] or "", r[2] or "st", r[3]) for r in c.execute("SELECT article_number, description, unit, sales_price FROM fx_articles")}
    cn = {r[0]: r[1] for r in c.execute("SELECT customer_number, name FROM fx_customers")}
    out = []
    for o in c.execute("SELECT * FROM ovs_offers ORDER BY status='avslutad', id"):
        d = dict(o)
        s = sold(c, o["id"])
        nm = names.get(o["article_number"], ("", "st", None))
        d.update({"name": nm[0], "unit": nm[1], "ord_price": nm[2], "sold": round(s, 3),
                  "left": round(max(0.0, o["qty"] - s), 3), "expired": (_d(o["valid_until"]) or today) < today,
                  "customer_list": [{"nr": x, "name": cn.get(x, "")} for x in _split(o["customers"])]})
        d["orders"] = [dict(r) for r in c.execute(
            "SELECT o.id, o.customer_number, o.customer_name, o.delivery_date, o.our_ref, o.status, r.qty, r.price FROM do_rows r JOIN do_orders o ON o.id=r.order_id "
            "WHERE r.offer_id=? ORDER BY o.id DESC", (o["id"],))]
        d["value"] = round(sum(x["qty"] * x["price"] for x in d["orders"] if x["status"] != "makulerad"), 2)
        out.append(d)
    return out


def api_list(h, u):
    with srv.db_lock:
        c = srv.db()
        lists = sorted({r[0] for r in c.execute("SELECT DISTINCT price_list FROM fx_customers WHERE active=1 AND TRIM(COALESCE(price_list,''))<>''")})
        mark = c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (MARK,)).fetchone() is not None
        h.send_json({"offers": overview(c), "kinds": KINDS, "price_lists": lists, "can_edit": any(srv.can(u, p) for p in WRITE), "mark": MARK, "mark_exists": mark})


def defaults(c, art):
    """Förifyllt när en artikel läggs till som rad (som i kampanjlistorna): antal = en back, sista dag om en vecka, lägsta pris 80 % och
    kundpris 90 % av artikelkortets pris. Raden blir ett utkast som inte syns för kunderna förrän den bockas i som Aktiv."""
    from datetime import timedelta
    a = c.execute("SELECT sales_price FROM fx_articles WHERE article_number=?", (art,)).fetchone()
    try:
        import direktorder
        pack = (direktorder.Pricer(c, None).flags.get(art) or {}).get("pack")
    except Exception:
        pack = None
    sp = float(a["sales_price"]) if a and a["sales_price"] else 0.0
    return {"article_number": art, "qty": pack or 1, "valid_until": (date.today() + timedelta(days=7)).isoformat(), "floor_kind": "pris",
            "floor_value": round(sp * 0.8, 2) if sp else 1, "cust_value": round(sp * 0.9, 2) if sp else 1, "status": "utkast"}


def api_add(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        if d.get("snabb"):
            d = {**defaults(c, str(d.get("article_number") or "").strip()), **{k: v for k, v in d.items() if k not in ("snabb", "article_number")}}
        v = _clean(c, d)
        ts = srv.now()
        oid = c.execute(f"INSERT INTO ovs_offers({', '.join(COLS)}, created_at, created_by, updated_at, updated_by) VALUES({','.join('?' * (len(COLS) + 4))})",
                        tuple(v[k] for k in COLS) + (ts, u["id"], ts, u["id"])).lastrowid
        c.execute("INSERT INTO ovs_log(offer_id, at, who, what) VALUES(?,?,?,?)", (oid, ts, _who(u), f"nytt överskott: {v['article_number']} {v['qty']:g}"))
        c.commit()
    h.send_json({"ok": True, "id": oid})


def api_update(h, u, oid):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM ovs_offers WHERE id=?", (int(oid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Överskottet finns inte")
        v = _clean(c, d, cur)
        if v["article_number"] != cur["article_number"] and sold(c, cur["id"]) > 0:
            raise srv.ApiError(400, "Artikeln kan inte bytas när det finns order på överskottet")
        ch = [f"{k}: {cur[k]} → {v[k]}" for k in COLS if str(cur[k]) != str(v[k])]
        c.execute(f"UPDATE ovs_offers SET {', '.join(k + '=?' for k in COLS)}, updated_at=?, updated_by=? WHERE id=?", tuple(v[k] for k in COLS) + (srv.now(), u["id"], cur["id"]))
        c.execute("INSERT INTO ovs_log(offer_id, at, who, what) VALUES(?,?,?,?)", (cur["id"], srv.now(), _who(u), "; ".join(ch)[:1000] or "sparat utan ändring"))
        c.commit()
    h.send_json({"ok": True})


def api_delete(h, u, oid):
    with srv.db_lock:
        c = srv.db()
        cur = c.execute("SELECT * FROM ovs_offers WHERE id=?", (int(oid),)).fetchone()
        if not cur:
            raise srv.ApiError(404, "Överskottet finns inte")
        if c.execute("SELECT 1 FROM do_rows WHERE offer_id=?", (cur["id"],)).fetchone():
            raise srv.ApiError(400, "Överskottet har order och kan inte tas bort – sätt det som Avslutat i stället")
        c.execute("DELETE FROM ovs_offers WHERE id=?", (cur["id"],))
        c.execute("INSERT INTO ovs_log(offer_id, at, who, what) VALUES(?,?,?,?)", (cur["id"], srv.now(), _who(u), f"borttaget: {cur['article_number']}"))
        c.commit()
    h.send_json({"ok": True})


def api_log(h, u, oid):
    with srv.db_lock:
        h.send_json({"log": [dict(r) for r in srv.db().execute("SELECT at, who, what FROM ovs_log WHERE offer_id=? ORDER BY id DESC", (int(oid),))]})


def api_articles(h, u):
    words = (h.query.get("q") or "").casefold().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT article_number, description, unit FROM fx_articles WHERE active=1 ORDER BY description COLLATE NOCASE").fetchall()
    h.send_json({"articles": [{"nr": r[0], "name": r[1] or "", "unit": r[2] or "st"} for r in rows
                              if r[0] not in (MARK, "KORDER") and all(w in f"{r[0]} {r[1] or ''}".casefold() for w in words)][:30]})


def api_customers(h, u):
    words = (h.query.get("q") or "").casefold().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT customer_number, name, city, price_list FROM fx_customers WHERE active=1 ORDER BY name COLLATE NOCASE").fetchall()
    h.send_json({"customers": [{"nr": r[0], "name": r[1], "city": r[2] or "", "price_list": r[3] or ""} for r in rows
                               if all(w in f"{r[0]} {r[1]} {r[2] or ''} {r[3] or ''}".casefold() for w in words)][:30]})


def for_customer_api(h, u):
    """GET /api/overskott/kund?kund=NR – överskott kunden får se (kundinloggning: alltid den egna butiken, utan prisgränser)."""
    import kampanjorder as ko, direktorder
    own = ko.is_customer(u)
    nr = own or str(h.query.get("kund") or "").strip()
    with srv.db_lock:
        c = srv.db()
        cust = ko._customer(c, nr)
        offers = for_customer(c, cust, direktorder.Pricer(c, cust["price_list"]), own=bool(own))
    h.send_json({"offers": offers})


ROUTES = [("GET", r"/api/overskott/kund", for_customer_api, READ),
          ("GET", r"/api/overskott/artiklar", api_articles, WRITE),
          ("GET", r"/api/overskott/kunder", api_customers, WRITE),
          ("GET", r"/api/overskott", api_list, READ),
          ("POST", r"/api/overskott", api_add, WRITE),
          ("PUT", r"/api/overskott/(\d+)", api_update, WRITE),
          ("DELETE", r"/api/overskott/(\d+)", api_delete, WRITE),
          ("GET", r"/api/overskott/(\d+)/logg", api_log, READ)]
