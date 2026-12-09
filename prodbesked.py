"""Produktionsbesked – hur mycket som får säljas per artikel och leveransvecka (etapp 4, Mattias 2026-12-09).

Produktionschefen (behörigheten prod_commit, eller administratör) lämnar en gång i veckan besked för de två kommande leveransveckorna:
mängd i artikelns enhet, preliminär eller bekräftad, sista dag för extra volym och eventuellt hinder (råvara, kapacitet, förpackning).
Vem och när sparas. Beskedet är ett eget underlag och ersätter inte lagersaldot.

Bredvid beskedet visas (bara läsning):
  prognos  = produktionsprognosen för veckan ("att räkna med", prognos.build)
  bokat    = Fortnox-ordrar med leveransdag i veckan, inte makulerade
  Portalen = direktorder och kampanjorder sparade i Portalen med leveransdag i veckan (kan redan vara inlagda i Fortnox – räknas inte in i bokat)
  kvar     = besked − bokat
Saknat besked visas som "inget besked", aldrig som noll. Ett besked som inte ändrats på sju dagar märks inaktuellt.
Veckodagen för beskedet är en inställning (standard torsdag); den dagen påminner Portalen om kampanjartiklar utan besked.
Inget skrivs till Fortnox. Inga befintliga tabeller ändras.
"""
import json
from collections import defaultdict
from datetime import date, datetime, timedelta

srv = None
READ = ("prod_commit", "forecast", "sale", "calls", "calls_admin", "mgmt_view", "manage_stock", "manage_users")
WRITE = ("prod_commit", "manage_users")
STATUS = {"preliminar": "Preliminärt", "bekraftad": "Bekräftat"}
OBSTACLES = {"": "Inget", "ravara": "Råvara", "kapacitet": "Kapacitet", "forpackning": "Förpackning", "annat": "Annat"}
WD = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
STALE_DAYS = 7
DEFAULT_DAY = 3   # torsdag (produktionsplaneringen) – ändras på sidan

SCHEMA = """
CREATE TABLE IF NOT EXISTS prod_commit (
  id INTEGER PRIMARY KEY,
  week TEXT NOT NULL,                 -- leveransveckans måndag ÅÅÅÅ-MM-DD
  article_number TEXT NOT NULL,
  qty REAL NOT NULL,                  -- i artikelns enhet i Fortnox
  status TEXT NOT NULL DEFAULT 'preliminar',
  last_extra TEXT NOT NULL DEFAULT '', -- sista dag för extra volym
  obstacle TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT,
  UNIQUE(week, article_number)
);
CREATE TABLE IF NOT EXISTS prod_commit_log (
  id INTEGER PRIMARY KEY, at TEXT, who TEXT, week TEXT, article_number TEXT, what TEXT
);
"""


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


def monday(d):
    return d - timedelta(days=d.weekday())


def _d(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def week_of(v, today=None):
    """Veckans måndag ur ÅÅÅÅ-MM-DD, ÅÅÅÅ-VV eller förskjutning 0–4 från innevarande vecka."""
    import re
    today = today or date.today()
    s = str(v if v is not None else "").strip()
    if s == "":
        return monday(today) + timedelta(weeks=1)
    if re.fullmatch(r"-?\d", s):
        return monday(today) + timedelta(weeks=max(-4, min(8, int(s))))
    m = re.fullmatch(r"(\d{4})\s*-?\s*[Vv]?(\d{1,2})", s)
    if m:
        return date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    d = _d(s)
    if not d:
        raise ValueError("Vecka anges som ÅÅÅÅ-MM-DD, ÅÅÅÅ-VV eller 0–4 (veckor framåt)")
    return monday(d)


def day_setting():
    try:
        v = int(srv.get_setting("prodbesked_day", str(DEFAULT_DAY)) or DEFAULT_DAY)
        return v if 0 <= v <= 6 else DEFAULT_DAY
    except (TypeError, ValueError):
        return DEFAULT_DAY


def _stale(at, now=None):
    try:
        t = datetime.fromisoformat(str(at)[:19])
    except (TypeError, ValueError):
        return True
    return ((now or datetime.now()) - t).days >= STALE_DAYS


def commits(c, weeks=None):
    """{(vecka, artikel): rad} – alla besked, eller bara för angivna veckor (måndagar)."""
    try:
        if weeks:
            q = ",".join("?" * len(weeks))
            rows = c.execute(f"SELECT * FROM prod_commit WHERE week IN ({q})", [w.isoformat() for w in weeks]).fetchall()
        else:
            rows = c.execute("SELECT * FROM prod_commit").fetchall()
    except Exception:
        return {}
    return {(r["week"], r["article_number"]): dict(r) for r in rows}


def describe(r, unit="", now=None):
    """Beskedet som dict för API/MCP. r = rad ur prod_commit eller None."""
    if not r:
        return {"besked": "inget besked", "finns": False}
    stale = _stale(r["updated_at"], now)
    txt = f"{STATUS.get(r['status'], r['status']).lower()} {_n(r['qty'])} {unit}".strip()
    if stale:
        txt += f" (inaktuellt – ändrat {str(r['updated_at'])[:10]})"
    return {"besked": txt, "finns": True, "antal": r["qty"], "status": r["status"], "status_sv": STATUS.get(r["status"], r["status"]),
            "sista_dag_extra_volym": r["last_extra"] or None, "hinder": r["obstacle"] or None, "hinder_sv": OBSTACLES.get(r["obstacle"]) if r["obstacle"] else None,
            "anteckning": r["note"] or None, "av": r["updated_by"] or r["created_by"], "andrat": r["updated_at"], "inaktuellt": stale}


def lookup(cm, art, delivery, unit="", now=None):
    """Besked för en artikel och leveransdag (används av säljplanen). cm = commits(c)."""
    if not delivery:
        return {"besked": "leveransdag saknas", "finns": False}
    wk = monday(delivery).isoformat()
    d = describe(cm.get((wk, art)), unit, now)
    d["vecka"] = monday(delivery).isocalendar()[1]
    return d


def _n(x):
    return (f"{x:,.1f}".rstrip("0").rstrip(".") if x % 1 else f"{x:,.0f}").replace(",", " ").replace(".", ",")


def booked(c, wk):
    """({artikel: antal i Fortnox-ordrar}, {artikel: antal i Portalens egna ordrar}) med leveransdag i veckan."""
    lo, hi = wk.isoformat(), (wk + timedelta(days=6)).isoformat()
    fx, po = defaultdict(float), defaultdict(float)
    for a, q in c.execute("SELECT r.article_number, SUM(COALESCE(r.ordered, r.delivered, 0)) FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc "
                          "WHERE o.cancelled=0 AND o.delivery_date>=? AND o.delivery_date<=? AND r.article_number<>'' GROUP BY 1", (lo, hi)):
        if q:
            fx[a] += q
    for tbl, rows in (("do_orders", "do_rows"), ("camp_orders", "camp_order_rows")):
        try:
            for a, q in c.execute(f"SELECT r.article_number, SUM(COALESCE(r.qty,0)) FROM {rows} r JOIN {tbl} o ON o.id=r.order_id "
                                  "WHERE o.status<>'makulerad' AND o.delivery_date>=? AND o.delivery_date<=? GROUP BY 1", (lo, hi)):
                if q:
                    po[a] += q
        except Exception:
            pass
    return fx, po


def campaign_articles(c, wk):
    """{artikel: "ICA −15 %, COOP −10 %"} för publicerade kampanjer den veckan."""
    out = defaultdict(list)
    try:
        for a, pl, d in c.execute("SELECT r.article_number, k.price_list, r.discount_pct FROM camp_rows r JOIN camp k ON k.id=r.camp_id "
                                  "WHERE k.status='publicerad' AND k.date_from=? ORDER BY k.price_list", (wk.isoformat(),)):
            out[a].append(f"{pl}" + (f" −{_n(d)} %" if d else ""))
    except Exception:
        pass
    return {a: ", ".join(v) for a, v in out.items()}


def overview(c, wk, today=None, now=None):
    today = today or date.today()
    import kpi
    import insikter
    try:
        skip = set(insikter._mark_articles(c, "korder", "korder"))
        exc = insikter.excluder()
    except Exception:
        skip, exc = set(), (lambda a: False)
    arts = {r[0]: {"name": r[1] or "", "unit": (r[2] or "").lower(), "active": bool(r[3])} for r in
            c.execute("SELECT article_number, description, unit, active FROM fx_articles")}
    kg = kpi._weights(c)
    cm = commits(c, [wk])
    fx, po = booked(c, wk)
    camps = campaign_articles(c, wk)
    fc = {}
    try:
        import prognos
        offset = (wk - monday(today)).days // 7
        if 0 <= offset <= 4:
            for r in prognos.build(c, today, offset, _inner=True)["rows"]:
                fc[r["article"]] = r["need"]
    except Exception:
        pass
    keys = set(camps) | {a for (_, a) in cm} | set(fx) | set(po) | {a for a, v in fc.items() if v >= 1}
    rows = []
    for a in keys:
        if a in skip or exc(a) or a not in arts:
            continue
        info = arts[a]
        r = cm.get((wk.isoformat(), a))
        d = describe(r, info["unit"], now)
        b = round(fx.get(a, 0.0), 1)
        row = {"article": a, "name": info["name"], "unit": info["unit"], "kg_per_unit": kg.get(a), "campaign": camps.get(a),
               "forecast": fc.get(a), "booked": b, "portal": round(po.get(a, 0.0), 1) or None, "commit": d if d["finns"] else None,
               "remaining": round(r["qty"] - b, 1) if r else None, "over": bool(r and b > r["qty"])}
        rows.append(row)
    rows.sort(key=lambda x: (not x["campaign"], x["commit"] is None, -(x["forecast"] or 0) - x["booked"], x["article"]))
    n_c = sum(1 for x in rows if x["commit"])
    miss = [x["article"] for x in rows if x["campaign"] and (not x["commit"] or x["commit"]["inaktuellt"])]
    y, w, _ = wk.isocalendar()
    return {"week": w, "year": y, "from": wk.isoformat(), "to": (wk + timedelta(days=6)).isoformat(), "rows": rows,
            "commits": n_c, "campaign_missing": miss, "day": day_setting(), "day_sv": WD[day_setting()],
            "statuses": STATUS, "obstacles": OBSTACLES,
            "notes": ["Besked anges i artikelns enhet i Fortnox. Saknat besked är inte noll – det betyder att produktionen inte har svarat.",
                      "Bokat = Fortnox-ordrar med leveransdag (avgång från fabriken) i veckan som inte är makulerade. Kvar = besked − bokat.",
                      "Portalen = direktorder och kampanjorder sparade i Portalen med leveransdag i veckan. De kan redan vara inlagda i Fortnox och räknas därför inte in i bokat.",
                      "Prognos = produktionsprognosens Att räkna med för veckan (det största av prognos och bokat).",
                      f"Ett besked som inte ändrats på {STALE_DAYS} dagar märks inaktuellt. Lagersaldot används inte – beskedet ersätter inte saldot."]}


# ------------------------------------------------------------------ påminnelse
def _check(c):
    """På beskedsdagen (och resten av veckan): påminn om kampanjartiklar utan aktuellt besked för de två kommande veckorna."""
    import notify
    today = date.today()
    keys = set()
    if today.weekday() >= day_setting():
        for k in (1, 2):
            wk = monday(today) + timedelta(weeks=k)
            camps = campaign_articles(c, wk)
            cm = commits(c, [wk])
            miss = [a for a in camps if not cm.get((wk.isoformat(), a)) or _stale(cm[(wk.isoformat(), a)]["updated_at"])]
            if not cm or miss:
                key = f"prodbesked:{wk.isoformat()}"
                keys.add(key)
                n = wk.isocalendar()[1]
                body = (f"{len(miss)} kampanjartiklar saknar aktuellt besked ({', '.join(miss[:8])}{' m.fl.' if len(miss) > 8 else ''})." if miss
                        else "Inga besked är lämnade för veckan.")
                notify.notify("prodbesked", f"Produktionsbesked vecka {n}", body, "normal", "prod_commit", link=f"/prodbesked?vecka={wk.isoformat()}",
                              action="Lämna besked: mängd, preliminärt eller bekräftat, sista dag för extra volym och eventuella hinder.", dedup_key=key, c=c)
    try:
        for (k,) in c.execute("SELECT DISTINCT dedup_key FROM notifications WHERE dedup_key LIKE 'prodbesked:%' AND status!='done'").fetchall():
            if k not in keys:
                notify.resolve(k, "beskedet är lämnat", c=c)
    except Exception:
        pass


# ------------------------------------------------------------------ webb
def _who(u):
    return (u.get("display_name") or u.get("username") or "") if isinstance(u, dict) else (u["display_name"] or u["username"])


def api_get(h, u):
    try:
        wk = week_of(h.query.get("vecka"))
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    with srv.db_lock:
        out = overview(srv.db(), wk)
    out["can_edit"] = any(srv.can(u, p) for p in WRITE)
    h.send_json(out)


def _num(v, name):
    try:
        x = float(str(v).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        raise srv.ApiError(400, f"{name} ska vara ett tal")
    if x != x or x < 0 or x > 10_000_000:
        raise srv.ApiError(400, f"{name} är utanför tillåtet intervall")
    return x


def api_put(h, u):
    d = h.body() or {}
    try:
        wk = week_of(d.get("vecka"))
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    art = str(d.get("artikel") or "").strip()
    qty = _num(d.get("antal"), "Antal")
    st = str(d.get("status") or "preliminar")
    if st not in STATUS:
        raise srv.ApiError(400, "Status ska vara preliminar eller bekraftad")
    ob = str(d.get("hinder") or "")
    if ob not in OBSTACLES:
        raise srv.ApiError(400, "Okänt hinder")
    le = str(d.get("sista_dag") or "").strip()
    if le:
        ld = _d(le)
        if not ld:
            raise srv.ApiError(400, "Sista dag för extra volym ska vara ÅÅÅÅ-MM-DD")
        if ld > wk + timedelta(days=6):
            raise srv.ApiError(400, "Sista dag för extra volym kan inte ligga efter leveransveckan")
        le = ld.isoformat()
    note = str(d.get("anteckning") or "").strip()[:300]
    who, ts = _who(u), srv.now()
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
            raise srv.ApiError(400, "Artikeln finns inte i Fortnox-registret")
        old = c.execute("SELECT * FROM prod_commit WHERE week=? AND article_number=?", (wk.isoformat(), art)).fetchone()
        if old:
            c.execute("UPDATE prod_commit SET qty=?, status=?, last_extra=?, obstacle=?, note=?, updated_at=?, updated_by=? WHERE id=?",
                      (qty, st, le, ob, note, ts, who, old["id"]))
            what = f"ändrat: {old['qty']:g} {old['status']} → {qty:g} {st}" + (f", hinder {ob}" if ob else "")
        else:
            c.execute("INSERT INTO prod_commit(week, article_number, qty, status, last_extra, obstacle, note, created_at, created_by, updated_at, updated_by) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (wk.isoformat(), art, qty, st, le, ob, note, ts, who, ts, who))
            what = f"nytt: {qty:g} {st}" + (f", hinder {ob}" if ob else "")
        c.execute("INSERT INTO prod_commit_log(at, who, week, article_number, what) VALUES(?,?,?,?,?)", (ts, who, wk.isoformat(), art, what))
        _check(c)
        c.commit()
    h.send_json({"ok": True})


def api_delete(h, u):
    d = h.body() or {}
    try:
        wk = week_of(d.get("vecka"))
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    art = str(d.get("artikel") or "").strip()
    with srv.db_lock:
        c = srv.db()
        n = c.execute("DELETE FROM prod_commit WHERE week=? AND article_number=?", (wk.isoformat(), art)).rowcount
        if n:
            c.execute("INSERT INTO prod_commit_log(at, who, week, article_number, what) VALUES(?,?,?,?,?)", (srv.now(), _who(u), wk.isoformat(), art, "borttaget"))
        _check(c)
        c.commit()
    h.send_json({"ok": True, "removed": n})


def api_copy(h, u):
    """Kopiera förra veckans besked till vald vecka som preliminära (bara artiklar som saknar besked)."""
    d = h.body() or {}
    try:
        wk = week_of(d.get("vecka"))
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    prev = wk - timedelta(weeks=1)
    who, ts = _who(u), srv.now()
    with srv.db_lock:
        c = srv.db()
        n = 0
        for r in c.execute("SELECT * FROM prod_commit WHERE week=?", (prev.isoformat(),)).fetchall():
            if c.execute("SELECT 1 FROM prod_commit WHERE week=? AND article_number=?", (wk.isoformat(), r["article_number"])).fetchone():
                continue
            c.execute("INSERT INTO prod_commit(week, article_number, qty, status, last_extra, obstacle, note, created_at, created_by, updated_at, updated_by) "
                      "VALUES(?,?,?,'preliminar','',?,?,?,?,?,?)", (wk.isoformat(), r["article_number"], r["qty"], r["obstacle"], r["note"], ts, who, ts, who))
            c.execute("INSERT INTO prod_commit_log(at, who, week, article_number, what) VALUES(?,?,?,?,?)", (ts, who, wk.isoformat(), r["article_number"], f"kopierat från vecka {prev.isocalendar()[1]}: {r['qty']:g} preliminar"))
            n += 1
        _check(c)
        c.commit()
    h.send_json({"ok": True, "copied": n})


def api_log(h, u):
    try:
        wk = week_of(h.query.get("vecka"))
    except ValueError as e:
        raise srv.ApiError(400, str(e))
    with srv.db_lock:
        rows = [dict(r) for r in srv.db().execute("SELECT at, who, article_number, what FROM prod_commit_log WHERE week=? ORDER BY id DESC LIMIT 200", (wk.isoformat(),))]
    h.send_json({"log": rows})


def api_settings(h, u):
    d = h.body() or {}
    try:
        v = int(d.get("dag"))
    except (TypeError, ValueError):
        raise srv.ApiError(400, "Välj veckodag")
    if not 0 <= v <= 6:
        raise srv.ApiError(400, "Välj veckodag")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key,value) VALUES('prodbesked_day',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(v),))
        c.commit()
        _check(c)
        c.commit()
    h.send_json({"ok": True, "day": v, "day_sv": WD[v]})


ROUTES = [("GET", r"/api/prodbesked", api_get, READ),
          ("GET", r"/api/prodbesked/logg", api_log, READ),
          ("PUT", r"/api/prodbesked", api_put, WRITE),
          ("DELETE", r"/api/prodbesked", api_delete, WRITE),
          ("POST", r"/api/prodbesked/kopiera", api_copy, WRITE),
          ("PUT", r"/api/prodbesked/installningar", api_settings, WRITE)]
