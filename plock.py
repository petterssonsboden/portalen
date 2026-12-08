"""Plocklista ur Portalens egen kopia av ordrarna – fungerar även när Fortnox är nere (uppgift fd-pick, "Arbeta vidare när Fortnox är nere").

Allt läses ur Portalens kopia (fx_orders, fx_order_rows, fx_customers, fx_wayofdelivery). Inget anrop till Fortnox och ingenting
skrivs – varken i Portalen eller i Fortnox. Sidan visar alltid när kopian senast hämtades och, om Fortnox inte nås, samma
varningstext som statusraden, så att ingen tror att listan är färskare än den är.

Regler:
 * Dagen är avgångsdagen (Fortnox leveransdag = dagen ordern lämnar fabriken, fast regel 2026-12-04).
 * Med: alla order den dagen som inte är makulerade. Fakturerade order märks men tas med (de kan redan vara packade).
 * Antal = beställt antal. Har ordern redan ett levererat antal som skiljer sig visas det bredvid.
 * Raden KORDER (kampanjmärkning) och textrader utan antal plockas inte – textraderna visas som meddelande på ordern.
 * Emballage (enligt säljreglerna) visas på ordern men räknas inte in i plocksumman per artikel.
 * Order vars rader ännu inte hämtats från Fortnox listas för sig – de kan inte plockas ur kopian.
 * Inga priser på plocklistan. Följesedeln med pris finns redan (/foljesedel?order=…) och har egen behörighet.
"""
import json
import re
from collections import defaultdict
from datetime import date, timedelta

srv = None
SCHEMA = """
CREATE TABLE IF NOT EXISTS fd_pick_snap (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,                      -- avgångsdagen som plocklistan visade
  down_since TEXT NOT NULL DEFAULT '',    -- avbrottets början (fortnox.health) – en ögonblicksbild per dag och avbrott
  data_at TEXT NOT NULL DEFAULT '',       -- när kopian senast hämtats från Fortnox
  first_at TEXT, taken_at TEXT,           -- första och senaste gången listan visades under avbrottet
  taken_by TEXT NOT NULL DEFAULT '',
  orders TEXT NOT NULL DEFAULT '{}',      -- {doc: {customer_number, customer_name, way, rows: [[art, benämning, enhet, antal]], no_rows}}
  reviewed_by TEXT, reviewed_at TEXT,
  UNIQUE(day, down_since)
);
"""
PERMS = ("calls", "calls_admin", "sale", "manage_stock", "manage_users")
SLIP_PERMS = ("calls", "calls_admin", "sale", "mgmt_view", "manage_users")   # samma som följesedeln (kampanj.PERMS)
NO_WAY = "Utan leveranssätt"


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _j(s):
    try:
        return json.loads(s or "{}") or {}
    except (ValueError, TypeError):
        return {}


def build(c, day):
    """Plocklistan för en avgångsdag. Returnerar en dict (ingen databasändring)."""
    import kpi
    ocols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
    rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
    has = lambda col, expr, default: expr if col in ocols else default
    orders = [dict(r) for r in c.execute(
        "SELECT doc, customer_number, customer_name, order_date, delivery_date, rows_fetched, %s inv, %s nc, %s oref, %s raw FROM fx_orders "
        "WHERE cancelled=0 AND delivery_date=? ORDER BY customer_name, doc" % (
            has("invoice_ref", "COALESCE(invoice_ref,'')", "''"), has("not_completed", "not_completed", "1"),
            has("our_ref", "COALESCE(our_ref,'')", "''"), has("raw", "raw", "NULL")), (day,))]
    try:
        import insikter
        rules = insikter.get_rules()
        exc = insikter.excluder(rules)
        words = [x.lower() for x in rules.get("exclude_words", insikter.DEFAULT_RULES["exclude_words"]) if x]
        marks = set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        exc, words, marks = (lambda a: False), ["emballage"], {"KORDER"}
    try:
        wod = {r[0]: (r[1] or r[0]) for r in c.execute("SELECT code, description FROM fx_wayofdelivery")}
    except Exception:
        wod = {}
    ccols = {r[1] for r in c.execute("PRAGMA table_info(fx_customers)")}
    cust_way = {}
    if "detail" in ccols and orders:
        nrs = sorted({o["customer_number"] for o in orders})
        for cn, det in c.execute("SELECT customer_number, detail FROM fx_customers WHERE customer_number IN (%s)" % ",".join("?" * len(nrs)), nrs):
            code = str(_j(det).get("WayOfDelivery") or "").strip()
            if code:
                cust_way[cn] = code
    wts = kpi._weights(c)
    groups = {}
    missing = []
    total = defaultdict(lambda: {"qty": 0.0, "orders": set(), "kg": 0.0, "kg_known": True})
    names = {}
    for o in orders:
        raw = _j(o["raw"])
        code = str(raw.get("WayOfDelivery") or "").strip() or cust_way.get(o["customer_number"], "")
        way = wod.get(code, code) if code else NO_WAY
        base = {"doc": o["doc"], "customer_number": o["customer_number"], "customer_name": o["customer_name"] or "",
                "our_ref": o["oref"] or str(raw.get("OurReference") or ""), "your_ref": str(raw.get("YourReference") or ""),
                "invoiced": bool(o["inv"]), "way": way}
        if not o["rows_fetched"]:
            missing.append(base)
            continue
        rows = c.execute("SELECT article_number a, description t, unit, COALESCE(ordered,0) q, %s dq FROM fx_order_rows WHERE doc=? ORDER BY id"
                         % ("delivered" if "delivered" in rcols else "NULL"), (o["doc"],)).fetchall()
        out, msgs, kg, no_w = [], [], 0.0, 0
        for r in rows:
            a, t, unit = (r["a"] or "").strip(), (r["t"] or "").strip(), (r["unit"] or "").strip()
            if a and a in marks:
                continue
            q = r["q"] or 0
            if not q:
                if t and not (r["dq"] or 0):
                    msgs.append(t)
                continue
            emb = bool(a) and (exc(a) or any(w in t.lower() for w in words) or unit.lower() == "emb")
            dq = r["dq"]
            row = {"article": a, "name": t, "unit": unit, "qty": q, "packaging": emb,
                   "delivered": dq if (dq not in (None, 0) and abs((dq or 0) - q) > 1e-9) else None}
            out.append(row)
            if emb:
                continue
            key = (a or t, unit)
            names.setdefault(key, (a, t, unit))
            tt = total[key]
            tt["qty"] += q
            tt["orders"].add(o["doc"])
            w = q if unit.lower() in ("kg", "kilo") else (q * wts[a] if a in wts else None)
            if w is None:
                no_w += 1
                tt["kg_known"] = False
            else:
                kg += w
                tt["kg"] += w
            g = groups.setdefault(way, {"way": way, "code": code, "orders": [], "_tot": defaultdict(float)})
            g["_tot"][key] += q
        g = groups.setdefault(way, {"way": way, "code": code, "orders": [], "_tot": defaultdict(float)})
        g["orders"].append(dict(base, rows=out, messages=msgs, kg=round(kg, 2), no_weight=no_w,
                                items=sum(1 for x in out if not x["packaging"])))
    glist = []
    for way in sorted(groups, key=lambda w: (w == NO_WAY, w.lower())):
        g = groups.pop(way)
        tot = g.pop("_tot")
        g["totals"] = [{"article": names[k][0], "name": names[k][1], "unit": names[k][2], "qty": round(v, 3)} for k, v in sorted(tot.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1]))]
        g["kg"] = round(sum(o["kg"] for o in g["orders"]), 2)
        glist.append(g)
    totals = [{"article": names[k][0], "name": names[k][1], "unit": names[k][2], "qty": round(v["qty"], 3), "orders": len(v["orders"]),
               "kg": round(v["kg"], 2) if v["kg_known"] else None} for k, v in sorted(total.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1]))]
    return {"date": day, "orders": sum(len(g["orders"]) for g in glist), "groups": glist, "totals": totals, "missing_rows": missing,
            "kg": round(sum(g["kg"] for g in glist), 2)}


def _source():
    """När kopian senast hämtades och om Fortnox nås just nu (bara läsning)."""
    out = {"data_at": "", "age": "", "down": None}
    try:
        import fortnox
        hl = fortnox.health()
        out["data_at"] = str(hl.get("data_at") or "").replace("T", " ")[:16]
        out["age"] = fortnox.age_text(hl.get("data_age_min")) if hl.get("data_at") else ""
        out["down"] = fortnox.down_text(hl) or None
        out["connected"] = bool(fortnox.connected())
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------- Avstämning efter avbrott (fd-reconcile)
# När plocklistan visas medan Fortnox inte nås sparas vad listan innehöll (en ögonblicksbild per avgångsdag och avbrott).
# Kopian ändras inte under avbrottet, så den senaste bilden är det som plockades. När Fortnox svarar igen och kopian har
# hämtats på nytt jämförs bilden med kopian: nya order, ändrade rader, makulerade eller flyttade order. Allt är bara
# läsning av Portalens egen kopia – ingenting skickas till Fortnox och ingen order ändras. Det enda som sparas är
# ögonblicksbilden och vem som markerat avstämningen som genomgången.
# Orderkön (order som läggs i Portalen under avbrottet och skickas i kapp, fd-queue) är inte byggd – den kräver
# Mattias godkännande att skriva order till Fortnox. Därför finns inget "skickat i kapp" att visa än.
SNAP_DAYS_BACK, SNAP_DAYS_AHEAD = 3, 14     # ögonblicksbilder bara för avgångsdagar nära idag
QUEUE_NOTE = "Order som läggs i Portalen under ett avbrott och skickas i kapp (orderkön) finns inte än – den kräver ditt godkännande att skriva order till Fortnox."


def _ts(v):
    return str(v or "").replace("T", " ")[:19]


def _snap_orders(data):
    """Plocklistans innehåll i kort form: {doc: {...rader...}}. Bara det som behövs för att jämföra."""
    out = {}
    for g in data["groups"]:
        for o in g["orders"]:
            out[o["doc"]] = {"customer_number": o["customer_number"], "customer_name": o["customer_name"], "way": g["way"],
                             "rows": [[r["article"], r["name"], r["unit"], r["qty"]] for r in o["rows"]], "no_rows": False}
    for o in data["missing_rows"]:
        out[o["doc"]] = {"customer_number": o["customer_number"], "customer_name": o["customer_name"], "way": o.get("way") or "",
                         "rows": [], "no_rows": True}
    return out


def snapshot(c, day, data, hl, user):
    """Spara (eller uppdatera) ögonblicksbilden för dagen under pågående avbrott. Returnerar True om något sparades."""
    if not hl or not hl.get("down") or not hl.get("since"):
        return False
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return False
    if not (-SNAP_DAYS_BACK <= (d - date.today()).days <= SNAP_DAYS_AHEAD):
        return False
    c.executescript(SCHEMA)  # äldre databas där tabellen saknas
    now = srv.now()
    c.execute("INSERT INTO fd_pick_snap(day, down_since, data_at, first_at, taken_at, taken_by, orders) VALUES(?,?,?,?,?,?,?) "
              "ON CONFLICT(day, down_since) DO UPDATE SET data_at=excluded.data_at, taken_at=excluded.taken_at, "
              "taken_by=excluded.taken_by, orders=excluded.orders",
              (day, _ts(hl["since"]), _ts(hl.get("data_at")), now, now, (str(user["username"]) if user else "")[:60],
               json.dumps(_snap_orders(data), ensure_ascii=False)))
    c.commit()
    return True


def _rowsum(rows):
    m = defaultdict(float)
    names = {}
    for a, t, unit, q in rows:
        k = ((a or t or "").strip(), (unit or "").strip())
        m[k] += q or 0
        names.setdefault(k, t or "")
    return m, names


def compare(c, snap_orders, day):
    """Jämför en ögonblicksbild med Portalens nuvarande kopia för samma avgångsdag."""
    now = _snap_orders(build(c, day))
    changes = []
    for doc, o in sorted(now.items(), key=lambda kv: (kv[1]["customer_name"].lower(), kv[0])):
        if doc in snap_orders:
            continue
        if o["no_rows"]:
            changes.append(dict(_head(doc, o), kind="new_norows", text="Ny order – raderna har inte hämtats än, se den i Fortnox"))
        else:
            changes.append(dict(_head(doc, o), kind="new", text="Ny order efter utskriften – plocka den", rows=_fmt(o["rows"])))
    for doc, s in sorted(snap_orders.items(), key=lambda kv: (kv[1]["customer_name"].lower(), kv[0])):
        o = now.get(doc)
        if o is None:
            r = c.execute("SELECT cancelled, delivery_date FROM fx_orders WHERE doc=?", (doc,)).fetchone()
            if r is None:
                txt, kind = "Finns inte längre i kopian – kontrollera i Fortnox", "gone"
            elif r["cancelled"]:
                txt, kind = "Makulerad – ska inte levereras, ta ur det plockade", "cancelled"
            else:
                txt, kind = f"Flyttad till avgång {r['delivery_date']} – ska inte med {day}", "moved"
            changes.append(dict(_head(doc, s), kind=kind, text=txt))
            continue
        if s["no_rows"] and not o["no_rows"]:
            changes.append(dict(_head(doc, o), kind="rows_now", text="Kunde inte plockas ur kopian under avbrottet – plocka nu", rows=_fmt(o["rows"])))
            continue
        if o["no_rows"]:
            continue
        a, an = _rowsum(s["rows"])
        b, bn = _rowsum(o["rows"])
        diff = []
        for k in sorted(set(a) | set(b)):
            if abs(a.get(k, 0) - b.get(k, 0)) > 1e-9:
                diff.append({"article": k[0] if k[0] != (an.get(k) or bn.get(k)) else "", "name": bn.get(k) or an.get(k) or "",
                             "unit": k[1], "before": round(a.get(k, 0), 3), "now": round(b.get(k, 0), 3)})
        if diff:
            changes.append(dict(_head(doc, o), kind="changed", text="Ändrad efter utskriften", diff=diff))
    touched = {x["doc"] for x in changes}
    return {"changes": changes, "orders_now": len(now), "unchanged": len([d for d in snap_orders if d in now and d not in touched])}


def _head(doc, o):
    return {"doc": doc, "customer_number": o["customer_number"], "customer_name": o["customer_name"], "way": o["way"]}


def _fmt(rows):
    return [{"article": a, "name": t, "unit": u, "qty": q} for a, t, u, q in rows]


def reconcile(c, hl, show_all=False):
    """Alla ögonblicksbilder som inte markerats som genomgångna (eller alla de senaste med show_all)."""
    c.executescript(SCHEMA)
    lim = (date.today() - timedelta(days=SNAP_DAYS_AHEAD + 7)).isoformat()
    q = "SELECT * FROM fd_pick_snap WHERE " + ("taken_at>=?" if show_all else "(reviewed_at IS NULL OR reviewed_at='') AND taken_at>=?")
    r = c.execute("SELECT value FROM settings WHERE key='fx_ord_last_sync'").fetchone()
    orders_at = _ts(r[0] if r else "")   # när orderhämtningen senast blev klar (startades) – den som ger nya/ändrade order
    items = []
    for r in c.execute(q + " ORDER BY day, id LIMIT 30", (lim,)).fetchall():
        it = {"id": r["id"], "day": r["day"], "down_since": r["down_since"], "data_at": r["data_at"], "first_at": r["first_at"],
              "taken_at": r["taken_at"], "taken_by": r["taken_by"], "reviewed_by": r["reviewed_by"] or "", "reviewed_at": r["reviewed_at"] or ""}
        snap = _j(r["orders"])
        it["orders"] = len(snap)
        still_down = bool(hl and hl.get("down") and _ts(hl.get("since")) == r["down_since"])
        it["orders_at"] = orders_at
        if still_down or not orders_at or orders_at <= _ts(r["taken_at"]):
            it["state"] = "waiting"
            it["text"] = ("Fortnox nås fortfarande inte – avstämningen görs när ordrarna har hämtats igen." if still_down
                          else "Ordrarna har inte hämtats från Fortnox sedan plocklistan visades – avstämningen görs efter nästa hämtning.")
        else:
            it.update(compare(c, snap, r["day"]))
            it["state"] = "changes" if it["changes"] else "ok"
            it["text"] = (f"{len(it['changes'])} skillnader mot plocklistan som visades under avbrottet." if it["changes"]
                          else "Inga skillnader – plocklistan från avbrottet stämmer med Fortnox.")
        items.append(it)
    return items


def api_reconcile(h, u):
    """GET /api/plocklista/avstamning[?alla=1] – avstämning efter Fortnox-avbrott: plocklistor som visades medan Fortnox
    inte nåddes jämförs med Portalens kopia efter att Fortnox svarat igen (nya, ändrade, makulerade och flyttade order).
    Bara läsning – inga anrop till Fortnox."""
    _staff_only(u)
    qs = getattr(h, "query", {}) or {}
    hl = _health()
    with srv.db_lock:
        items = reconcile(srv.db(), hl, show_all=str(qs.get("alla") or "") == "1")
    h.send_json({"items": items, "queue_note": QUEUE_NOTE, "source": _source(), "can_review": True})


def api_review(h, u, sid):
    """POST /api/plocklista/avstamning/<id>/klar – markera en avstämning som genomgången (sparas bara i Portalen)."""
    _staff_only(u)
    with srv.db_lock:
        c = srv.db()
        c.executescript(SCHEMA)
        r = c.execute("SELECT id FROM fd_pick_snap WHERE id=?", (int(sid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Avstämningen finns inte")
        c.execute("UPDATE fd_pick_snap SET reviewed_by=?, reviewed_at=? WHERE id=?", (u["username"][:60], srv.now(), int(sid)))
        c.commit()
    h.send_json({"ok": True})


def _health():
    try:
        import fortnox
        return fortnox.health()
    except Exception:
        return {}


def _staff_only(u):
    try:
        import kampanjorder
        if kampanjorder.is_customer(u):
            raise srv.ApiError(403, "Plocklistan är bara för Petterssons personal")
    except srv.ApiError:
        raise
    except Exception:
        pass


def api(h, u):
    """GET /api/plocklista?datum=ÅÅÅÅ-MM-DD – plocklista för en avgångsdag ur Portalens kopia av ordrarna (utan Fortnox).
    Per leveranssätt: varje order med rader och en summa per artikel, plus en summa för hela dagen. Inga priser."""
    try:
        import kampanjorder
        if kampanjorder.is_customer(u):
            raise srv.ApiError(403, "Plocklistan är bara för Petterssons personal")
    except srv.ApiError:
        raise
    except Exception:
        pass
    qs = getattr(h, "query", {}) or {}
    day = str(qs.get("datum") or qs.get("date") or "").strip() or date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise srv.ApiError(400, "Datum ska skrivas ÅÅÅÅ-MM-DD")
    try:
        date.fromisoformat(day)
    except ValueError:
        raise srv.ApiError(400, "Ogiltigt datum")
    hl = _health()
    with srv.db_lock:
        c = srv.db()
        out = build(c, day)
        out["snapshot"] = snapshot(c, day, out, hl, u)
        days = [r[0] for r in c.execute("SELECT delivery_date, COUNT(*) FROM fx_orders WHERE cancelled=0 AND delivery_date>=? "
                                        "GROUP BY delivery_date ORDER BY delivery_date LIMIT 10", (date.today().isoformat(),))]
    out["source"] = _source()
    out["upcoming"] = days
    out["can_slip"] = any(srv.can(u, p) for p in SLIP_PERMS)
    out["generated_at"] = srv.now()
    h.send_json(out)


ROUTES = [
    ("GET", r"/api/plocklista", api, PERMS),
    ("GET", r"/api/plocklista/avstamning", api_reconcile, PERMS),
    ("POST", r"/api/plocklista/avstamning/(\d{1,9})/klar", api_review, PERMS),
]
