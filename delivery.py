"""Leveransplanering: leveransformer, orderstopp per veckodag, leveranskalender och beräkning av nästa leverans.

Allt är data (inget hårdkodat): leveransformer och stopptider administreras av Mattias i appen. Saknas en uppgift
(t.ex. orderstopp eller ledtid) markeras det som saknat – programmet gissar aldrig.

Begrepp
- Utleveransdag (out_weekday): dagen varorna lämnar fabriken. Stopptider är kopplade till leveransform + utleveransdag.
- Stopp: kind + klockslag + day_offset i arbetsdagar relativt utleveransdagen (0 = samma dag, -1 = arbetsdagen före).
  "eta" (beräknad leverans hos kund) räknas relativt utleveransdagen med positiv offset.
- Ledtid (lead_days): arbetsdagar från utleverans till leverans hos kund (0 = samma dag).
- Kalender: helgdagar följer kpi.holidays; avvikelser (stängt, flyttad utleverans, extra utleverans) gäller först
  när de är godkända.
"""
import json
from datetime import date, datetime, timedelta

srv = None
WD = ["Måndag", "Tisdag", "Onsdag", "Torsdag", "Fredag", "Lördag", "Söndag"]
STOP_KINDS = {"customer_last": "Kundens sista beställningstid", "internal": "Vår interna stopptid (orderregistrering)",
              "pick": "Sista tid plock/pack", "carrier": "Transportörens stopptid", "departure": "Avgång från fabriken",
              "eta": "Beräknad leverans hos kund"}
CAL_KINDS = {"closed": "Ingen utleverans", "moved": "Flyttad utleverans", "extra": "Extra utleverans", "vacation": "Semesterperiod (ingen utleverans)"}
DEFAULTS = {"margin_min": 60, "warn_min": 90, "urgent_min": 30}

SCHEMA = """
CREATE TABLE IF NOT EXISTS dl_forms (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, distributor TEXT NOT NULL DEFAULT '', terminal TEXT NOT NULL DEFAULT '',
  area TEXT NOT NULL DEFAULT '', transport_days TEXT NOT NULL DEFAULT '[]', out_days TEXT NOT NULL DEFAULT '[]',
  customer_days TEXT NOT NULL DEFAULT '[]', lead_days INTEGER, pick_minutes INTEGER, notes TEXT NOT NULL DEFAULT '',
  contacts TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS dl_stops (
  id INTEGER PRIMARY KEY, form_id INTEGER NOT NULL, out_weekday INTEGER NOT NULL, kind TEXT NOT NULL,
  time TEXT NOT NULL, day_offset INTEGER NOT NULL DEFAULT 0, terminal TEXT NOT NULL DEFAULT '', destination TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS dl_stops_f ON dl_stops(form_id, out_weekday);
CREATE TABLE IF NOT EXISTS dl_terminals (code TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS dl_calendar (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, date_from TEXT NOT NULL, date_to TEXT NOT NULL,
  form_id INTEGER, data TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'draft',
  created_by TEXT, created_at TEXT, approved_by TEXT, approved_at TEXT);
CREATE TABLE IF NOT EXISTS dl_log (id INTEGER PRIMARY KEY, at TEXT, username TEXT, what TEXT, detail TEXT);
"""


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    if "fx_match" not in {r[1] for r in c.execute("PRAGMA table_info(dl_forms)")}:
        # Vilka Fortnox-leveransdagar (= avgång från fabriken) som räknas till samma ringning, i arbetsdagar efter planerad
        # avgång: "0" = samma dag, "0,1" = samma dag eller dagen efter (Mattias 2026-12-04: Tempcon/Mejeriet levereras
        # samma dag och dagen efter). Ändras per leveransform.
        c.execute("ALTER TABLE dl_forms ADD COLUMN fx_match TEXT NOT NULL DEFAULT '0'")
        c.execute("UPDATE dl_forms SET fx_match='0,1' WHERE lower(name) LIKE '%mejeri%' OR lower(name) LIKE '%tempcon%'")
    if "fx_code" not in {r[1] for r in c.execute("PRAGMA table_info(dl_forms)")}:
        c.execute("ALTER TABLE dl_forms ADD COLUMN fx_code TEXT NOT NULL DEFAULT ''")  # leveranssättets kod i Fortnox
    c.commit()


def sync_forms_from_fortnox(c=None):
    """Leveransformerna = leveranssätten i Fortnox register. Varje leveranssätt blir (eller uppdaterar) en leveransform med
    samma kod; kundprofiler i ringlistan får sin form från kundkortets leveranssätt. Formens tider/stopp (ifyllda här) rörs inte.
    Former som bara kom från Excel och som inte finns i Fortnox märks men raderas inte. Returnerar en sammanfattning."""
    own = c is None
    if own:
        srv.db_lock.acquire()
        c = srv.db()
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(dl_forms)")}
        if "fx_code" not in cols:
            c.execute("ALTER TABLE dl_forms ADD COLUMN fx_code TEXT NOT NULL DEFAULT ''")
        c.execute("CREATE TABLE IF NOT EXISTS fx_wayofdelivery (code TEXT PRIMARY KEY, description TEXT NOT NULL DEFAULT '', fetched_at TEXT)")
        wod = {r[0]: r[1] or r[0] for r in c.execute("SELECT code, description FROM fx_wayofdelivery")}
        # koder som används på kundkorten (finns även om registret inte kunnat läsas)
        cust = {}
        for cn, det in c.execute("SELECT customer_number, detail FROM fx_customers WHERE detail IS NOT NULL"):
            try:
                code = str((json.loads(det or "{}").get("WayOfDelivery") or "")).strip()
            except ValueError:
                code = ""
            if code:
                cust[cn] = code
                wod.setdefault(code, code)
        made = upd = 0
        ids = {}
        for code, desc in wod.items():
            r = c.execute("SELECT id, name FROM dl_forms WHERE fx_code=?", (code,)).fetchone()
            if not r:  # finns en form med samma namn (t.ex. från Excel) – koppla den i stället för att skapa en dubblett
                r = c.execute("SELECT id, name FROM dl_forms WHERE fx_code='' AND (lower(name)=lower(?) OR lower(name)=lower(?))", (desc, code)).fetchone()
            if r:
                c.execute("UPDATE dl_forms SET fx_code=?, name=CASE WHEN ?<>'' AND NOT EXISTS(SELECT 1 FROM dl_forms x WHERE x.name=? AND x.id<>dl_forms.id) THEN ? ELSE name END, "
                          "active=1, updated_at=? WHERE id=?", (code, desc, desc, desc, srv.now(), r[0]))
                ids[code] = r[0]
                upd += 1
            else:
                fm = "0,1" if any(w in desc.lower() for w in ("mejeri", "tempcon")) else "0"
                ids[code] = c.execute("INSERT INTO dl_forms(name, fx_code, notes, fx_match, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                                      (desc if not c.execute("SELECT 1 FROM dl_forms WHERE name=?", (desc,)).fetchone() else f"{desc} ({code})", code,
                                       "Hämtad från Fortnox leveranssätt – fyll i utleveransdagar, ledtid och stopptider.", fm, srv.now(), srv.now())).lastrowid
                made += 1
        # kundprofiler i ringlistan: formen från kundkortets leveranssätt
        moved = 0
        try:
            for pid, cn, fid in c.execute("SELECT id, customer_number, form_id FROM rl_profiles WHERE active=1 AND customer_number IS NOT NULL").fetchall():
                code = cust.get(cn)
                if code and ids.get(code) and ids[code] != fid:
                    c.execute("UPDATE rl_profiles SET form_id=?, updated_at=? WHERE id=?", (ids[code], srv.now(), pid))
                    c.execute("INSERT INTO rl_audit(profile_id, at, username, field, old, new) VALUES(?,?,?,?,?,?)",
                              (pid, srv.now(), "Fortnox", "form_id", str(fid), f"{ids[code]} (leveranssätt {code} på kundkortet)"))
                    moved += 1
        except Exception:
            pass
        not_fx = c.execute("SELECT COUNT(*) FROM dl_forms WHERE fx_code='' AND active=1").fetchone()[0]
        c.commit()
        out = {"from_register": len([1 for k in wod if k in dict(c.execute("SELECT code, 1 FROM fx_wayofdelivery").fetchall())]),
               "codes": len(wod), "created": made, "linked": upd, "profiles_moved": moved, "customers_with_code": len(cust), "forms_not_in_fortnox": not_fx}
        c.execute("INSERT INTO settings(key, value) VALUES('dl_fx_sync', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps({**out, "at": srv.now()}),))
        c.commit()
        return out
    finally:
        if own:
            srv.db_lock.release()


def fx_offsets(f):
    try:
        out = sorted({int(x) for x in str((f or {}).get("fx_match") or "0").split(",") if x.strip().lstrip("-").isdigit()})
        return out or [0]
    except Exception:
        return [0]


# ------------------------------------------------------------------ hjälp
def _j(s, d=None):
    try:
        return json.loads(s) if s else (d if d is not None else [])
    except ValueError:
        return d if d is not None else []


def setting(key):
    v = srv.get_setting("dl_" + key, "")
    try:
        return int(v) if v != "" else DEFAULTS[key]
    except ValueError:
        return DEFAULTS[key]


def is_workday(d):
    import kpi
    return kpi.is_workday(d)


def holiday_name(d):
    import kpi
    if d not in kpi.holidays(d.year):
        return ""
    names = {(1, 1): "Nyårsdagen", (1, 6): "Trettondedag jul", (5, 1): "Första maj", (6, 6): "Nationaldagen",
             (12, 24): "Julafton", (12, 25): "Juldagen", (12, 26): "Annandag jul", (12, 31): "Nyårsafton"}
    if (d.month, d.day) in names:
        return names[(d.month, d.day)]
    if d.month == 6:
        return "Midsommarafton"
    import kpi as k
    e = k._easter(d.year)
    return {e - timedelta(days=2): "Långfredagen", e + timedelta(days=1): "Annandag påsk", e + timedelta(days=39): "Kristi himmelsfärdsdag"}.get(d, "Helgdag")


def shift_workdays(d, n):
    """n arbetsdagar framåt (n>0) eller bakåt (n<0) från d. n=0 → d."""
    step = 1 if n > 0 else -1
    while n:
        d += timedelta(days=step)
        if is_workday(d):
            n -= step
    return d


def _at(d, hhmm):
    try:
        h, m = (int(x) for x in str(hhmm).split(":"))
        return datetime(d.year, d.month, d.day, h, m)
    except Exception:
        return None


def log(c, u, what, detail):
    c.execute("INSERT INTO dl_log(at, username, what, detail) VALUES(?,?,?,?)", (srv.now(), u["username"] if u else "system", what, json.dumps(detail, ensure_ascii=False)[:4000]))


# ------------------------------------------------------------------ data
def forms(c, active_only=False):
    out = []
    stops = {}
    for r in c.execute("SELECT * FROM dl_stops ORDER BY out_weekday, day_offset, time"):
        stops.setdefault(r["form_id"], []).append(dict(r))
    for r in c.execute("SELECT * FROM dl_forms" + (" WHERE active=1" if active_only else "") + " ORDER BY active DESC, lower(name)"):
        f = dict(r)
        for k in ("transport_days", "out_days", "customer_days"):
            f[k] = _j(f[k])
        f["stops"] = stops.get(f["id"], [])
        out.append(f)
    return out


def calendar(c, approved_only=True):
    q = "SELECT * FROM dl_calendar" + (" WHERE status='approved'" if approved_only else "") + " ORDER BY date_from"
    return [{**dict(r), "data": _j(r["data"], {})} for r in c.execute(q)]


def _cal_index(cal):
    """{form_id|None: {"closed": set(dates), "moved": {from: to}, "extra": {date: like_weekday}}}"""
    idx = {}
    for e in cal:
        x = idx.setdefault(e["form_id"], {"closed": set(), "moved": {}, "extra": {}})
        a, b = date.fromisoformat(e["date_from"]), date.fromisoformat(e["date_to"])
        if e["kind"] in ("closed", "vacation"):
            d = a
            while d <= b:
                x["closed"].add(d)
                d += timedelta(days=1)
        elif e["kind"] == "moved" and e["data"].get("to"):
            x["moved"][a] = date.fromisoformat(e["data"]["to"])
        elif e["kind"] == "extra":
            x["extra"][a] = int(e["data"].get("like_weekday") or a.isoweekday())
    return idx


class Ctx:
    """Allt som behövs för beräkningar under en förfrågan (läses en gång)."""

    def __init__(self, c, now=None):
        self.now = now or datetime.now().replace(second=0, microsecond=0)
        self.today = self.now.date()
        self.forms = {f["id"]: f for f in forms(c)}
        self.cal = _cal_index(calendar(c))
        self.margin = setting("margin_min")
        self.warn = setting("warn_min")
        self.urgent = setting("urgent_min")


def _departures(ctx, f, out_days, start, days=28):
    """Utleveransdatum för formen från start, med helgdagar och godkända kalenderavvikelser."""
    fid = f["id"] if f else None
    gen, spec = ctx.cal.get(None, {"closed": set(), "moved": {}, "extra": {}}), ctx.cal.get(fid, {"closed": set(), "moved": {}, "extra": {}})
    moved = {**gen["moved"], **spec["moved"]}
    extra = {**gen["extra"], **spec["extra"]}
    closed = gen["closed"] | spec["closed"]
    res = []
    d = start
    for _ in range(days):
        if d in extra:
            res.append((d, extra[d], "extra"))
        elif d.isoweekday() in out_days:
            if d in moved:
                res.append((moved[d], d.isoweekday(), "moved"))
            elif d not in closed and is_workday(d):
                res.append((d, d.isoweekday(), ""))
        d += timedelta(days=1)
    res = [x for x in res if x[0] >= start and x[0] not in closed]
    res.sort()
    return res


def plan(ctx, p, horizon_from=None):
    """Nästa leverans för en kundprofil. p: dict med form_id, delivery_days, out_days, lead_days, stop_overrides.
    Returnerar en förklarbar plan; saknade uppgifter anges i 'missing' i stället för att gissas."""
    f = ctx.forms.get(p.get("form_id"))
    missing, warnings, src = [], [], {}
    out_days = p.get("out_days") or (f["out_days"] if f else [])
    src["out_days"] = "kundprofil" if p.get("out_days") else ("leveransform" if f and f["out_days"] else "")
    lead = p.get("lead_days") if p.get("lead_days") is not None else (f["lead_days"] if f else None)
    src["lead"] = "kundprofil" if p.get("lead_days") is not None else ("leveransform" if f and f["lead_days"] is not None else "")
    ddays = p.get("delivery_days") or []
    start = horizon_from or ctx.today
    if not f:
        missing.append("leveransform")
    res = {"form": f["name"] if f else None, "delivery_date": None, "departure": None, "stops": [], "deadline": None, "deadline_kind": None,
           "contact_by": None, "remaining_min": None, "status": "unknown", "missing": missing, "warnings": warnings, "sources": src, "special": ""}
    deps = _departures(ctx, f, out_days, start - timedelta(days=7)) if out_days else []
    if not out_days:
        missing.append("utleveransdagar")
    chosen = None
    for dep, wd, how in deps:
        deliv = shift_workdays(dep, lead) if lead is not None else None
        if ddays and deliv and deliv.isoweekday() not in ddays and how != "moved":
            continue
        rules = [s for s in (f["stops"] if f else []) if s["out_weekday"] == wd]
        stops = []
        for s in rules:
            t = (p.get("stop_overrides") or {}).get(s["kind"]) or s["time"]
            day = shift_workdays(dep, s["day_offset"]) if s["kind"] != "eta" else shift_workdays(dep, max(0, s["day_offset"]))
            stops.append({"kind": s["kind"], "label": STOP_KINDS.get(s["kind"], s["kind"]), "at": _at(day, t),
                          "source": "kundundantag" if (p.get("stop_overrides") or {}).get(s["kind"]) else f"{f['name']} {WD[wd - 1].lower()}",
                          "terminal": s["terminal"], "destination": s["destination"]})
        last = next((s for s in stops if s["kind"] == "customer_last"), None) or next((s for s in stops if s["kind"] == "internal"), None)
        if last and last["at"] and last["at"].date() < start:
            continue
        if not last and dep < start:
            continue
        chosen = (dep, wd, how, deliv, stops, last)
        break
    if not chosen:
        if ddays and not out_days:  # ingen leveransform – nästa leveransdag enligt kundens leveransdagar
            d = start + timedelta(days=1)
            for _ in range(14):
                if d.isoweekday() in ddays and is_workday(d):
                    res["delivery_date"] = d.isoformat()
                    break
                d += timedelta(days=1)
            res["special"] = "Beräknad enbart från kundens leveransdagar"
        return res
    dep, wd, how, deliv, stops, last = chosen
    if lead is None:
        missing.append("transportledtid")
        if ddays:  # närmaste leveransdag efter utleverans enligt kundens leveransdagar – markeras som osäker
            d = dep
            for _ in range(10):
                if d.isoweekday() in ddays and d >= dep and is_workday(d):  # aldrig en helgdag (som när ledtiden finns)
                    deliv = d
                    break
                d += timedelta(days=1)
            warnings.append("Leveransdagen är härledd från kundens leveransdagar – ledtid saknas")
    if not last:
        missing.append(f"orderstopp ({f['name'] if f else '–'}, utleverans {WD[wd - 1].lower()})")
    res.update({"departure": dep.isoformat(), "delivery_date": deliv.isoformat() if deliv else None,
                "stops": [{**s, "at": s["at"].isoformat(sep=" ") if s["at"] else None} for s in sorted(stops, key=lambda s: s["at"] or datetime.max)],
                "special": {"moved": "Flyttad utleverans (kalender)", "extra": "Extra utleverans (kalender)"}.get(how, "")})
    hn = holiday_name(dep + timedelta(days=1)) or holiday_name(dep - timedelta(days=1))
    if hn and how:
        res["special"] += f" – {hn}"
    if last and last["at"]:
        dl = last["at"]
        res["deadline"], res["deadline_kind"] = dl.isoformat(sep=" "), last["kind"]
        cb = dl - timedelta(minutes=ctx.margin)
        res["contact_by"] = cb.isoformat(sep=" ")
        rem = int((dl - ctx.now).total_seconds() // 60)
        res["remaining_min"] = rem
        res["status"] = "passed" if rem < 0 else "urgent" if rem <= ctx.urgent else "warn" if rem <= ctx.warn else "ok"
        if p.get("call_time"):
            ct = _at(dl.date(), p["call_time"])
            if ct and ct > cb:
                warnings.append(f"Önskad ringtid {p['call_time']} ligger efter säkerhetsmarginalen (ring senast {cb:%H:%M}). Föreslå tidigare tid eller e-post/SMS i förväg.")
    return res


# ------------------------------------------------------------------ API
def _need(u, perm="calls_delivery"):
    ps = srv.perms_of(u)
    if perm not in ps and "manage_users" not in ps:
        raise srv.ApiError(403, srv.perm_denied((perm,)))


def _days(v):
    return sorted({int(x) for x in (v or []) if str(x).isdigit() and 1 <= int(x) <= 7})


def fortnox_forms(h, u):
    """Hämtar leveranssätten från Fortnox (om behörigheten Inställningar finns) och bygger om leveransformerna och
    kundprofilernas form från dem. Utan behörigheten används koderna på de kundkort som redan är hämtade."""
    _need(u)
    note = ""
    try:
        import fortnox
        if fortnox.connected() and "settings" in fortnox.scopes():
            fortnox._sync_wod()
        else:
            note = "Behörigheten Inställningar saknas – bara koderna på kundkorten användes (utan namn)."
    except Exception as e:
        note = f"Kunde inte läsa leveranssätten från Fortnox: {e}"
    out = sync_forms_from_fortnox()
    h.send_json({**out, "note": note})


def get_all(h, u):
    with srv.db_lock:
        c = srv.db()
        fs = forms(c)
        cal = calendar(c, approved_only=False)
        terms = [dict(r) for r in c.execute("SELECT * FROM dl_terminals ORDER BY code")]
        use = {}
        try:
            for r in c.execute("SELECT form_id, COUNT(*) FROM rl_profiles WHERE active=1 GROUP BY form_id"):
                use[r[0]] = r[1]
        except Exception:
            pass
    for f in fs:
        f["customers"] = use.get(f["id"], 0)
        f["missing"] = [WD[d - 1] for d in f["out_days"] if not any(s["out_weekday"] == d and s["kind"] in ("customer_last", "internal") for s in f["stops"])]
    try:
        fxs = json.loads(srv.get_setting("dl_fx_sync", "") or "null")
    except ValueError:
        fxs = None
    h.send_json({"forms": fs, "calendar": cal, "terminals": terms, "kinds": STOP_KINDS, "cal_kinds": CAL_KINDS, "weekdays": WD[:5],
                 "settings": {k: setting(k) for k in DEFAULTS}, "fx_sync": fxs})


def save_form(h, u, fid=None):
    _need(u)
    d = h.body()
    name = srv.txt(d, "name", 80)
    if not name:
        raise srv.ApiError(400, "Namn saknas")
    vals = (name, srv.txt(d, "distributor", 120), srv.txt(d, "terminal", 40), srv.txt(d, "area", 200),
            json.dumps(_days(d.get("transport_days"))), json.dumps(_days(d.get("out_days"))), json.dumps(_days(d.get("customer_days"))),
            int(d["lead_days"]) if str(d.get("lead_days", "")).lstrip("-").isdigit() else None,
            int(d["pick_minutes"]) if str(d.get("pick_minutes", "")).isdigit() else None,
            srv.txt(d, "notes", 4000), srv.txt(d, "contacts", 2000), srv.txt(d, "color", 20), 1 if d.get("active", True) else 0,
            ",".join(str(x) for x in fx_offsets({"fx_match": d.get("fx_match", "0")})))
    with srv.db_lock:
        c = srv.db()
        try:
            if fid:
                c.execute("UPDATE dl_forms SET name=?, distributor=?, terminal=?, area=?, transport_days=?, out_days=?, customer_days=?, lead_days=?, "
                          "pick_minutes=?, notes=?, contacts=?, color=?, active=?, fx_match=?, updated_at=? WHERE id=?", vals + (srv.now(), fid))
            else:
                fid = c.execute("INSERT INTO dl_forms(name, distributor, terminal, area, transport_days, out_days, customer_days, lead_days, pick_minutes, "
                                "notes, contacts, color, active, fx_match, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", vals + (srv.now(), srv.now())).lastrowid
        except Exception as e:
            if "UNIQUE" in str(e):
                raise srv.ApiError(400, "Det finns redan en leveransform med det namnet")
            raise
        log(c, u, "leveransform", {"id": fid, **d})
        c.commit()
    h.send_json({"ok": True, "id": fid})


def save_stops(h, u, fid):
    """Ersätter formens stopptider (hela matrisen) – enkelt att redigera i veckomatrisen."""
    _need(u)
    d = h.body()
    rows = []
    for s in d.get("stops") or []:
        k = s.get("kind")
        t = str(s.get("time") or "").strip().replace(".", ":")
        if k not in STOP_KINDS or not t:
            continue
        if len(t) <= 2 and t.isdigit():
            t += ":00"
        try:
            hh, mm = (int(x) for x in t.split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60
        except Exception:
            raise srv.ApiError(400, f"Ogiltig tid: {s.get('time')}")
        wd = int(s.get("out_weekday") or 0)
        if not 1 <= wd <= 7:
            raise srv.ApiError(400, "Ogiltig veckodag")
        off = int(s.get("day_offset") or 0)
        rows.append((fid, wd, k, f"{hh:02d}:{mm:02d}", max(-5, min(5, off)), srv.txt(s, "terminal", 40), srv.txt(s, "destination", 80), srv.txt(s, "note", 300)))
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM dl_forms WHERE id=?", (fid,)).fetchone():
            raise srv.ApiError(404, "Leveransformen finns inte")
        old = [dict(r) for r in c.execute("SELECT out_weekday, kind, time, day_offset FROM dl_stops WHERE form_id=?", (fid,))]
        c.execute("DELETE FROM dl_stops WHERE form_id=?", (fid,))  # formens egna stopptider ersätts (gamla sparas i loggen)
        c.executemany("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset, terminal, destination, note) VALUES(?,?,?,?,?,?,?,?)", rows)
        log(c, u, "stopptider", {"form_id": fid, "före": old, "efter": len(rows)})
        c.commit()
    h.send_json({"ok": True, "n": len(rows)})


def _parse_time(t):
    t = str(t or "").strip().replace(".", ":")
    if len(t) <= 2 and t.isdigit():
        t += ":00"
    try:
        hh, mm = (int(x) for x in t.split(":"))
        assert 0 <= hh < 24 and 0 <= mm < 60
    except Exception:
        raise srv.ApiError(400, f"Ogiltig tid: {t}")
    return f"{hh:02d}:{mm:02d}"


def bulk(h, u):
    """Ändra flera leveransformer på en gång (återkoppling [5]). Bara det som skickas ändras:
    set: out_days, lead_days, fx_match, active, pick_minutes – samma värde på alla valda former.
    stop: {kind, time, day_offset, weekdays} – sätter en stopptid för valda utleveransdagar på alla valda former
          (ersätter bara den raden; övriga tider och extra stopptider lämnas kvar). time tom = ta bort den tiden.
    copy_from: id – kopierar hela stopptidsmatrisen från en annan form till de valda.
    Inga tider hittas på: allt som sparas har användaren skrivit in."""
    _need(u)
    d = h.body()
    ids = sorted({int(x) for x in d.get("ids") or [] if str(x).isdigit()})
    if not ids:
        raise srv.ApiError(400, "Välj minst en leveransform")
    s = d.get("set") or {}
    sets, vals = [], []
    if "out_days" in s:
        sets.append("out_days=?"); vals.append(json.dumps(_days(s["out_days"])))
    if "lead_days" in s:
        v = str(s["lead_days"]).strip()
        if v and not (v.isdigit() and int(v) <= 10):
            raise srv.ApiError(400, "Transportledtid ska vara 0–10 arbetsdagar")
        sets.append("lead_days=?"); vals.append(int(v) if v else None)
    if "pick_minutes" in s:
        v = str(s["pick_minutes"]).strip()
        if v and not v.isdigit():
            raise srv.ApiError(400, "Plock/pack anges i minuter")
        sets.append("pick_minutes=?"); vals.append(int(v) if v else None)
    if "fx_match" in s:
        sets.append("fx_match=?"); vals.append(",".join(str(x) for x in fx_offsets({"fx_match": s["fx_match"]})))
    if "active" in s:
        sets.append("active=?"); vals.append(1 if s["active"] else 0)
    stop = d.get("stop") or None
    if stop:
        if stop.get("kind") not in STOP_KINDS:
            raise srv.ApiError(400, "Okänd sorts stopptid")
        wds = _days(stop.get("weekdays"))
        if not wds:
            raise srv.ApiError(400, "Välj minst en utleveransdag för stopptiden")
        tm = _parse_time(stop["time"]) if str(stop.get("time") or "").strip() else None
        off = max(-5, min(5, int(stop.get("day_offset") or 0)))
    src = int(d["copy_from"]) if str(d.get("copy_from") or "").isdigit() else None
    if not sets and not stop and not src:
        raise srv.ApiError(400, "Välj vad som ska ändras")
    with srv.db_lock:
        c = srv.db()
        found = [r[0] for r in c.execute(f"SELECT id FROM dl_forms WHERE id IN ({','.join('?' * len(ids))})", ids)]
        if len(found) != len(ids):
            raise srv.ApiError(404, "En eller flera leveransformer finns inte")
        if src and not c.execute("SELECT 1 FROM dl_forms WHERE id=?", (src,)).fetchone():
            raise srv.ApiError(404, "Formen att kopiera från finns inte")
        old = {f["id"]: {**{k: f[k] for k in ("out_days", "lead_days", "pick_minutes", "fx_match", "active")}, "stops": [
            {k: x[k] for k in ("out_weekday", "kind", "time", "day_offset", "terminal", "destination")} for x in f["stops"]]}
            for f in forms(c) if f["id"] in ids}
        if sets:
            c.executemany(f"UPDATE dl_forms SET {', '.join(sets)}, updated_at=? WHERE id=?", [tuple(vals) + (srv.now(), i) for i in ids])
        n_stops = 0
        if src:
            rows = [tuple(r) for r in c.execute("SELECT out_weekday, kind, time, day_offset, terminal, destination, note FROM dl_stops WHERE form_id=?", (src,))]
            for i in ids:
                if i == src:
                    continue
                c.execute("DELETE FROM dl_stops WHERE form_id=?", (i,))  # matrisen ersätts (gamla sparas i loggen)
                c.executemany("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset, terminal, destination, note) VALUES(?,?,?,?,?,?,?,?)", [(i,) + r for r in rows])
                n_stops += len(rows)
        if stop:
            for i in ids:
                for wd in wds:
                    c.execute("DELETE FROM dl_stops WHERE form_id=? AND out_weekday=? AND kind=? AND terminal='' AND destination=''", (i, wd, stop["kind"]))
                    if tm:
                        c.execute("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset) VALUES(?,?,?,?,?)", (i, wd, stop["kind"], tm, off))
                        n_stops += 1
        log(c, u, "massändring leveransformer", {"ids": ids, "set": s, "stop": stop, "copy_from": src, "före": old})
        c.commit()
    h.send_json({"ok": True, "forms": len(ids), "stops": n_stops})


def save_terminal(h, u):
    _need(u)
    d = h.body()
    code = srv.txt(d, "code", 20).upper()
    if not code:
        raise srv.ApiError(400, "Kod saknas")
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO dl_terminals(code, name, notes) VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name, notes=excluded.notes",
                  (code, srv.txt(d, "name", 120), srv.txt(d, "notes", 500)))
        c.commit()
    h.send_json({"ok": True})


def save_settings(h, u):
    _need(u)
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        for k in DEFAULTS:
            if str(d.get(k, "")).isdigit():
                c.execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("dl_" + k, str(int(d[k]))))
        c.commit()
    h.send_json({"ok": True})


def _affected(c, e):
    """Kundprofiler som påverkas av en kalenderavvikelse (för förhandsgranskning före godkännande)."""
    try:
        q = "SELECT p.id, p.customer_name, p.label, p.form_id FROM rl_profiles p WHERE p.active=1" + (" AND p.form_id=?" if e["form_id"] else "")
        rows = c.execute(q, (e["form_id"],) if e["form_id"] else ()).fetchall()
    except Exception:
        return []
    a, b = date.fromisoformat(e["date_from"]), date.fromisoformat(e["date_to"])
    wds = set()
    d = a
    while d <= b:
        wds.add(d.isoweekday())
        d += timedelta(days=1)
    fs = {f["id"]: f for f in forms(c)}
    out = []
    for r in rows:
        f = fs.get(r["form_id"])
        if f and (not f["out_days"] or wds & set(f["out_days"])):
            out.append({"id": r["id"], "customer": r["customer_name"], "label": r["label"], "form": f["name"]})
        elif not f and not e["form_id"]:
            out.append({"id": r["id"], "customer": r["customer_name"], "label": r["label"], "form": "–"})
    return out


def save_cal(h, u, cid=None):
    _need(u)
    d = h.body()
    kind = d.get("kind")
    if kind not in CAL_KINDS:
        raise srv.ApiError(400, "Välj typ av avvikelse")
    try:
        a = date.fromisoformat(d.get("date_from"))
        b = date.fromisoformat(d.get("date_to") or d.get("date_from"))
    except Exception:
        raise srv.ApiError(400, "Ogiltigt datum")
    if b < a:
        raise srv.ApiError(400, "Slutdatum före startdatum")
    data = {}
    if kind == "moved":
        try:
            data["to"] = date.fromisoformat(d.get("to")).isoformat()
        except Exception:
            raise srv.ApiError(400, "Ange vilket datum utleveransen flyttas till")
    if kind == "extra":
        data["like_weekday"] = int(d.get("like_weekday") or a.isoweekday())
    fid = int(d["form_id"]) if str(d.get("form_id") or "").isdigit() else None
    with srv.db_lock:
        c = srv.db()
        vals = (srv.txt(d, "name", 120) or CAL_KINDS[kind], kind, a.isoformat(), b.isoformat(), fid, json.dumps(data))
        if cid:  # ändring → tillbaka till utkast (måste godkännas igen)
            c.execute("UPDATE dl_calendar SET name=?, kind=?, date_from=?, date_to=?, form_id=?, data=?, status='draft', approved_by=NULL, approved_at=NULL WHERE id=?", vals + (cid,))
        else:
            cid = c.execute("INSERT INTO dl_calendar(name, kind, date_from, date_to, form_id, data, status, created_by, created_at) VALUES(?,?,?,?,?,?,'draft',?,?)",
                            vals + (u["username"], srv.now())).lastrowid
        log(c, u, "kalender", {"id": cid, **d})
        c.commit()
        e = dict(c.execute("SELECT * FROM dl_calendar WHERE id=?", (cid,)).fetchone())
        aff = _affected(c, e)
    h.send_json({"ok": True, "id": cid, "affected": aff})


def cal_action(h, u, cid):
    _need(u)
    d = h.body()
    act = d.get("action")
    with srv.db_lock:
        c = srv.db()
        e = c.execute("SELECT * FROM dl_calendar WHERE id=?", (cid,)).fetchone()
        if not e:
            raise srv.ApiError(404, "Finns inte")
        if act == "preview":
            return h.send_json({"affected": _affected(c, dict(e))})
        if act == "approve":
            c.execute("UPDATE dl_calendar SET status='approved', approved_by=?, approved_at=? WHERE id=?", (u["username"], srv.now(), cid))
        elif act == "draft":
            c.execute("UPDATE dl_calendar SET status='draft', approved_by=NULL, approved_at=NULL WHERE id=?", (cid,))
        elif act == "delete":
            c.execute("UPDATE dl_calendar SET status='deleted' WHERE id=?", (cid,))
        else:
            raise srv.ApiError(400, "Okänd åtgärd")
        log(c, u, "kalender " + act, {"id": cid})
        c.commit()
    h.send_json({"ok": True})


def holidays_upcoming(h, u):
    import kpi
    t = date.today()
    out = []
    for y in (t.year, t.year + 1):
        for d in sorted(kpi.holidays(y)):
            if t <= d <= t + timedelta(days=400) and d.weekday() < 5:
                out.append({"date": d.isoformat(), "weekday": WD[d.weekday()], "name": holiday_name(d)})
    h.send_json({"holidays": out})


ROUTES = [
    ("GET", r"/api/leverans", get_all, ("calls", "sale", "calls_admin")),
    ("POST", r"/api/leverans/former", save_form, "any"),
    ("POST", r"/api/leverans/former/massandring", bulk, "any"),
    ("PUT", r"/api/leverans/former/(\d+)", save_form, "any"),
    ("PUT", r"/api/leverans/former/(\d+)/stopp", save_stops, "any"),
    ("POST", r"/api/leverans/terminaler", save_terminal, "any"),
    ("PUT", r"/api/leverans/installningar", save_settings, "any"),
    ("POST", r"/api/leverans/kalender", save_cal, "any"),
    ("PUT", r"/api/leverans/kalender/(\d+)", save_cal, "any"),
    ("POST", r"/api/leverans/kalender/(\d+)/atgard", cal_action, "any"),
    ("GET", r"/api/leverans/helgdagar", holidays_upcoming, ("calls", "sale", "calls_admin")),
    ("POST", r"/api/leverans/fortnox", fortnox_forms, "any"),
]
