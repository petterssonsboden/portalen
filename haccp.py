"""Quality steg 1 – plangranskning: HACCP-planerna A–H ur pärmen granskas punkt för punkt och fastställs som nya utgåvor.
(Mattias beslut d-haccp-plans: "Granska och uppdatera direkt i Quality-modulen".)

Så fungerar det:
- Planernas kontrollpunkter (CCP/CP) läses ur inventeringen av pärmen (devtools/haccp_inventory.json) och läggs upp som
  FÖRSLAG med status "att granska". Originaltexten sparas bredvid och ändras aldrig.
- Varje punkt jämförs med faroanalysen från 2021 för samma produktgrupp (samma faronummer): skiljer sig gränsvärde eller
  klassning visas faroanalysens text bredvid. Punkter som finns i faroanalysen men saknas i planen visas som förslag att
  lägga till – texten kopieras ordagrant ur faroanalysen.
- Kvalitetsansvarig sätter varje punkt till oförändrad, ändrad (med ny text), struken eller lägger till nya.
- När inga punkter är kvar att granska kan planen fastställas som ny utgåva: en låst kopia med vem och när.

Systemet hittar aldrig på gränsvärden, frekvenser eller åtgärder – all text kommer ur era dokument eller skrivs av er.
Att fastställa en utgåva aktiverar inga kontroller och ändrar inga rutiner i produktionen (det är ett senare, eget beslut).
"""
import json
import os

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS hp_points (
  id INTEGER PRIMARY KEY, plan TEXT NOT NULL, src_idx INTEGER, origin TEXT NOT NULL DEFAULT 'plan',   -- plan | faroanalys | egen
  status TEXT NOT NULL DEFAULT 'att granska', fields TEXT NOT NULL, original TEXT, comment TEXT NOT NULL DEFAULT '',
  user_id INTEGER, at TEXT
);
CREATE INDEX IF NOT EXISTS idx_hp_plan ON hp_points(plan);
CREATE TABLE IF NOT EXISTS hp_log (id INTEGER PRIMARY KEY, point_id INTEGER, plan TEXT, action TEXT, status TEXT, fields TEXT, comment TEXT, user_id INTEGER, at TEXT);
CREATE TABLE IF NOT EXISTS hp_editions (id INTEGER PRIMARY KEY, plan TEXT NOT NULL, edition TEXT NOT NULL, approved_by INTEGER, approved_at TEXT,
  note TEXT NOT NULL DEFAULT '', snapshot TEXT NOT NULL);
"""
PERMS = ("quality_admin", "manage_users")
STATUS = {"att granska": "Att granska", "oförändrad": "Oförändrad", "ändrad": "Ändrad", "struken": "Struken", "ny": "Ny"}
FIELDS = [("step_nr", "Steg nr", 20), ("step", "Processteg", 200), ("hazard_nr", "Fara nr", 20), ("hazard", "Fara", 1000), ("prevent", "Förebyggande åtgärd", 1500),
          ("limit", "Kritisk gräns / gränsvärde", 1000), ("monitor_freq", "Övervakning – hur ofta", 500), ("doc_freq", "Dokumentation – hur ofta", 500),
          ("corrective", "Korrigerande åtgärd", 1500), ("class", "Klass (CCP/CP)", 5), ("ansvarig", "Ansvarig", 100)]
CMP = [("limit", "gränsvärde"), ("class", "klass"), ("monitor_freq", "övervakning"), ("corrective", "korrigerande åtgärd")]
_inv_cache = {"mtime": None, "data": None}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _inv():
    p = os.path.join(srv.BASE, "devtools", "haccp_inventory.json")
    try:
        mt = os.path.getmtime(p)
        if _inv_cache["mtime"] != mt:
            with open(p, encoding="utf-8") as f:
                _inv_cache.update(mtime=mt, data=json.load(f))
        return _inv_cache["data"]
    except (OSError, ValueError):
        return None


def _clean(d):
    return {k: " ".join(str((d or {}).get(k) or "").split())[:mx] if k not in ("hazard", "prevent", "limit", "corrective") else str((d or {}).get(k) or "").strip()[:mx]
            for k, _, mx in FIELDS}


def _norm(s):
    return " ".join(str(s or "").lower().replace("°c", "c").replace("º", "").split())


def _plan(inv, g):
    return next((p for p in inv["plans"] if p["group"] == g), None)


def _analysis(inv, g):
    """Faroanalysen för gruppen (den första med rader). {faronummer: rad}."""
    a = next((a for a in inv["analyses"] if a.get("group") == g and a.get("rows")), None)
    return a, ({r["hazard_nr"]: r for r in a["rows"] if r.get("hazard_nr")} if a else {})


def _seed(c, inv):
    """Lägger upp planernas punkter som förslag första gången. Befintliga rader rörs aldrig."""
    have = {r[0] for r in c.execute("SELECT DISTINCT plan FROM hp_points WHERE origin='plan'")}
    n = 0
    for p in inv["plans"]:
        if p["group"] in have:
            continue
        for i, r in enumerate(p["rows"]):
            f = _clean(r)
            c.execute("INSERT INTO hp_points(plan, src_idx, origin, status, fields, original) VALUES(?,?,?,?,?,?)",
                      (p["group"], i, "plan", "att granska", json.dumps(f, ensure_ascii=False), json.dumps(f, ensure_ascii=False)))
            n += 1
    if n:
        c.commit()
    return n


def _name(c, uid):
    r = c.execute("SELECT COALESCE(NULLIF(display_name,''), username) FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    return r[0] if r else None


def _points(c, inv, g):
    a, amap = _analysis(inv, g)
    out, seen = [], set()
    for r in c.execute("SELECT * FROM hp_points WHERE plan=? ORDER BY COALESCE(src_idx, 100000), id", (g,)):
        f = json.loads(r["fields"])
        o = json.loads(r["original"]) if r["original"] else None
        x = {"id": r["id"], "status": r["status"], "status_sv": STATUS[r["status"]], "origin": r["origin"], "fields": f, "original": o, "comment": r["comment"],
             "by": _name(c, r["user_id"]), "at": r["at"], "changed": [k for k, _, _ in FIELDS if o and f.get(k) != o.get(k)], "analysis": None, "diff": []}
        hn = f.get("hazard_nr") or (o or {}).get("hazard_nr")
        if hn:
            seen.add(hn)
        ar = amap.get(hn)
        if ar:
            ac = _clean(ar)
            x["analysis"] = {k: ac[k] for k in ("step", "hazard", "limit", "class", "monitor_freq", "corrective")}
            x["diff"] = [lbl for k, lbl in CMP if _norm(ac.get(k)) and _norm(ac.get(k)) != _norm(f.get(k)) and not (k in ("monitor_freq", "corrective") and len(_norm(ac.get(k))) < 4)]
        elif a and hn:
            x["diff"] = ["finns inte i faroanalysen 2021"]
        out.append(x)
    missing = [{"hazard_nr": k, **{f: _clean(v)[f] for f in ("step_nr", "step", "hazard", "limit", "class", "monitor_freq", "corrective", "prevent")}}
               for k, v in amap.items() if k not in seen and v.get("class") in ("CCP", "CP")]
    return out, missing, a


def _edition_next(c, p):
    n = c.execute("SELECT COUNT(*) FROM hp_editions WHERE plan=?", (p["group"],)).fetchone()[0]
    try:
        return str(int(p.get("edition") or 0) + 1 + n)
    except ValueError:
        return f"{p.get('edition') or ''}+{n + 1}"


def _need():
    inv = _inv()
    if not inv or not inv.get("plans"):
        raise srv.ApiError(404, "Inventeringen av HACCP-pärmen saknas (devtools/haccp_inventory.json)")
    return inv


def api_list(h, u):
    inv = _need()
    with srv.db_lock:
        c = srv.db()
        _seed(c, inv)
        out = []
        for p in inv["plans"]:
            pts, missing, a = _points(c, inv, p["group"])
            cnt = {s: sum(1 for x in pts if x["status"] == s) for s in STATUS}
            ed = c.execute("SELECT edition, approved_at, approved_by FROM hp_editions WHERE plan=? ORDER BY id DESC LIMIT 1", (p["group"],)).fetchone()
            live = [x for x in pts if x["status"] != "struken"]
            out.append({"group": p["group"], "name": p["group_name"], "source_date": p.get("date"), "source_edition": p.get("edition"), "file": p.get("file"),
                        "points": len(pts), "counts": cnt, "ccp": sum(1 for x in live if x["fields"].get("class") == "CCP"), "cp": sum(1 for x in live if x["fields"].get("class") == "CP"),
                        "differs": sum(1 for x in pts if x["diff"] and x["status"] == "att granska"), "missing": len(missing),
                        "analysis_date": a.get("date") if a else None, "has_analysis": bool(a),
                        "next_edition": _edition_next(c, p),
                        "edition": {"edition": ed["edition"], "at": ed["approved_at"], "by": _name(c, ed["approved_by"])} if ed else None})
    h.send_json({"plans": out, "statuses": STATUS, "source": inv.get("source"), "generated": inv.get("generated")})


def api_plan(h, u, g):
    inv = _need()
    p = _plan(inv, g)
    if not p:
        raise srv.ApiError(404, "Planen finns inte")
    with srv.db_lock:
        c = srv.db()
        _seed(c, inv)
        pts, missing, a = _points(c, inv, g)
        eds = [{"id": r["id"], "edition": r["edition"], "at": r["approved_at"], "by": _name(c, r["approved_by"]), "note": r["note"], "points": len(json.loads(r["snapshot"]))}
               for r in c.execute("SELECT * FROM hp_editions WHERE plan=? ORDER BY id DESC", (g,))]
        nxt = _edition_next(c, p)
    h.send_json({"group": g, "name": p["group_name"], "source_date": p.get("date"), "source_edition": p.get("edition"), "file": p.get("file"),
                 "analysis": {"date": a.get("date"), "file": a.get("file"), "rows": len(a["rows"])} if a else None,
                 "points": pts, "missing": missing, "editions": eds, "next_edition": nxt, "statuses": STATUS,
                 "fields": [{"key": k, "label": l} for k, l, _ in FIELDS], "left": sum(1 for x in pts if x["status"] == "att granska")})


def api_point(h, u, pid):
    """Body: {"status": "oförändrad"|"ändrad"|"struken"|"att granska", "fields": {...}, "comment": "..."}"""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM hp_points WHERE id=?", (pid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Punkten finns inte")
        f = json.loads(r["fields"])
        if isinstance(d.get("fields"), dict):
            new = _clean({**f, **d["fields"]})
            if new.get("class") not in ("CCP", "CP"):
                raise srv.ApiError(400, "Klass ska vara CCP eller CP")
            if not new.get("hazard") or not new.get("step"):
                raise srv.ApiError(400, "Processteg och fara måste fyllas i")
            f = new
        st = d.get("status") or r["status"]
        if st not in STATUS:
            raise srv.ApiError(400, "Ogiltig status")
        o = json.loads(r["original"]) if r["original"] else None
        changed = bool(o) and any(f.get(k) != o.get(k) for k, _, _ in FIELDS)
        if r["origin"] != "plan" and st in ("oförändrad", "ändrad"):
            st = "ny"   # en tillagd punkt är alltid "ny" tills planen fastställts
        elif st == "oförändrad" and changed:
            st = "ändrad"
        elif st == "ändrad" and not changed:
            raise srv.ApiError(400, "Texten är inte ändrad – välj Oförändrad, eller ändra texten först")
        cm = srv.txt(d, "comment", 2000) if "comment" in d else r["comment"]
        c.execute("UPDATE hp_points SET status=?, fields=?, comment=?, user_id=?, at=? WHERE id=?", (st, json.dumps(f, ensure_ascii=False), cm, u["id"], srv.now(), pid))
        c.execute("INSERT INTO hp_log(point_id, plan, action, status, fields, comment, user_id, at) VALUES(?,?,?,?,?,?,?,?)",
                  (pid, r["plan"], "granskad", st, json.dumps(f, ensure_ascii=False), cm, u["id"], srv.now()))
        c.commit()
    h.send_json({"ok": True, "status": st})


def api_add(h, u, g):
    """Body: {"from_analysis": "9.1.1"} (kopierar faroanalysens rad ordagrant) eller {"fields": {...}} (egen punkt)."""
    inv = _need()
    if not _plan(inv, g):
        raise srv.ApiError(404, "Planen finns inte")
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        if d.get("from_analysis"):
            _, amap = _analysis(inv, g)
            ar = amap.get(str(d["from_analysis"]))
            if not ar:
                raise srv.ApiError(404, "Raden finns inte i faroanalysen")
            if any(json.loads(x["fields"]).get("hazard_nr") == ar["hazard_nr"] for x in c.execute("SELECT fields FROM hp_points WHERE plan=?", (g,))):
                raise srv.ApiError(409, "Punkten finns redan i planen")
            f, origin, cm = _clean(ar), "faroanalys", f"Tillagd ur faroanalysen ({ar['hazard_nr']})"
        else:
            f, origin, cm = _clean(d.get("fields")), "egen", srv.txt(d, "comment", 2000)
            if not f.get("hazard") or not f.get("step"):
                raise srv.ApiError(400, "Processteg och fara måste fyllas i")
        if f.get("class") not in ("CCP", "CP"):
            raise srv.ApiError(400, "Klass ska vara CCP eller CP")
        pid = c.execute("INSERT INTO hp_points(plan, src_idx, origin, status, fields, original, comment, user_id, at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (g, None, origin, "ny", json.dumps(f, ensure_ascii=False), None, cm, u["id"], srv.now())).lastrowid
        c.execute("INSERT INTO hp_log(point_id, plan, action, status, fields, comment, user_id, at) VALUES(?,?,?,?,?,?,?,?)",
                  (pid, g, "tillagd", "ny", json.dumps(f, ensure_ascii=False), cm, u["id"], srv.now()))
        c.commit()
    h.send_json({"id": pid})


def api_approve(h, u, g):
    """Fastställer planen som ny utgåva: låst kopia av alla punkter som inte är strukna. Kräver att allt är granskat."""
    inv = _need()
    p = _plan(inv, g)
    if not p:
        raise srv.ApiError(404, "Planen finns inte")
    note = srv.txt(h.body(), "note", 1000)
    with srv.db_lock:
        c = srv.db()
        pts, missing, _ = _points(c, inv, g)
        left = sum(1 for x in pts if x["status"] == "att granska")
        if left:
            raise srv.ApiError(409, f"{left} punkter är inte granskade än – gå igenom dem först")
        live = [x for x in pts if x["status"] != "struken"]
        if not live:
            raise srv.ApiError(409, "Planen har inga punkter kvar")
        ed = _edition_next(c, p)
        snap = [{"fields": x["fields"], "status": x["status"], "origin": x["origin"], "comment": x["comment"]} for x in live]
        c.execute("INSERT INTO hp_editions(plan, edition, approved_by, approved_at, note, snapshot) VALUES(?,?,?,?,?,?)",
                  (g, ed, u["id"], srv.now(), note, json.dumps(snap, ensure_ascii=False)))
        c.execute("INSERT INTO hp_log(point_id, plan, action, status, fields, comment, user_id, at) VALUES(NULL,?,?,?,?,?,?,?)",
                  (g, "fastställd", ed, "", note, u["id"], srv.now()))
        # efter fastställandet är utgåvan den nya utgångspunkten: ändrade/nya blir "oförändrad" mot den, strukna tas bort ur arbetslistan
        for x in pts:
            if x["status"] == "struken":
                c.execute("DELETE FROM hp_points WHERE id=?", (x["id"],))
            else:
                c.execute("UPDATE hp_points SET status='oförändrad', origin='plan', original=fields WHERE id=?", (x["id"],))
        c.commit()
    h.send_json({"ok": True, "edition": ed, "points": len(live), "missing_from_analysis": len(missing)})


def api_edition(h, u, eid):
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM hp_editions WHERE id=?", (eid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Utgåvan finns inte")
        inv = _inv() or {"plans": []}
        p = _plan(inv, r["plan"]) or {}
        out = {"plan": r["plan"], "name": p.get("group_name", ""), "edition": r["edition"], "at": r["approved_at"], "by": _name(c, r["approved_by"]), "note": r["note"],
               "points": json.loads(r["snapshot"]), "fields": [{"key": k, "label": l} for k, l, _ in FIELDS]}
    h.send_json(out)


ROUTES = [
    ("GET", r"/api/kvalitet/planer", api_list, PERMS),
    ("GET", r"/api/kvalitet/planer/([A-Z])", api_plan, PERMS),
    ("POST", r"/api/kvalitet/planer/([A-Z])/punkt", api_add, PERMS),
    ("POST", r"/api/kvalitet/planer/([A-Z])/faststall", api_approve, PERMS),
    ("PUT", r"/api/kvalitet/punkt/(\d+)", api_point, PERMS),
    ("GET", r"/api/kvalitet/utgava/(\d+)", api_edition, PERMS),
]
