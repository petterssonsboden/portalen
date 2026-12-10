"""Informationsskärmar / live-dashboard (Petterssons 4.0, Fas 2).

Generell skärmplattform:
- Skärmprofiler (namn, vyer i ordning, sekunder per vy, inställningar, privat = ledningsskärm).
- Skärmenheter (kiosk-PC): kopplas med en engångskod (giltig 15 min). Enheten får en egen slumpad
  enhetsnyckel i en HttpOnly-cookie; i databasen sparas bara dess SHA-256. Ingen hemlighet i URL:en.
- En enhet kan bara läsa data för sin egen profil. Data filtreras på servern efter profilens vyer och
  inställningar (t.ex. visas inga säljarnamn om profilen inte tillåter det).
- Inloggade användare med rätt behörighet kan förhandsgranska en profil.
- Data kommer från den lokala nyckeltalsmotorn (kpi.py) – aldrig direkt från Fortnox. Inga AI-anrop.
"""
import hashlib
import json
import secrets
import time
from datetime import date

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS disp_profiles (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  views TEXT NOT NULL DEFAULT '[]',      -- [{"type": "sales", "seconds": 25}, ...]
  settings TEXT NOT NULL DEFAULT '{}',   -- {"names": false, "animations": true, "refresh": 45, "pinned_top": true}
  private INTEGER NOT NULL DEFAULT 0,    -- ledningsskärm: kräver behörigheten mgmt_view för att skapas/förhandsgranskas
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS disp_devices (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  profile_id INTEGER REFERENCES disp_profiles(id),
  token_hash TEXT,
  pair_code TEXT,
  pair_expires REAL,
  created_at TEXT,
  last_seen TEXT,
  last_ip TEXT,
  last_ok TEXT,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS disp_milestones (
  key TEXT PRIMARY KEY,                  -- t.ex. record:day:2026-12-04, goal:week:2026-11-30
  text TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS disp_log (
  id INTEGER PRIMARY KEY,
  at TEXT, user_id INTEGER, action TEXT, detail TEXT
);
"""

VIEWS = {
    "sales": "Försäljning live",
    "team": "Säljteamet",
    "growth": "Tillväxt",
    "records": "Rekord & milstolpar",
    "products": "Produkter",
    "management": "Ledning (privat)",
    "defekt": "Defektering & orderstopp",
    "activity": "Säljaraktivitet (med namn)",
    "week": "Veckans försäljning",
    "orderdepth": "Orderdjup – kommande ordrar",
    "sellers": "Säljare försäljning (med namn)",
    "vip": "Veckans viktiga varor",
    "korder": "Säljarna – kampanjorder (med namn)",
    "temps": "Temperaturer (Celsiview)",
}
PUBLIC_VIEWS = {"sales", "team", "growth", "records", "products", "defekt", "activity", "week", "orderdepth", "sellers", "vip", "korder", "temps"}
TEMPLATES = [
    ("Säljkontoret", [("sales", 30), ("team", 25), ("growth", 25), ("records", 20), ("products", 20)], {"names": False}, 0),
    ("VD-kontoret", [("sales", 25), ("management", 35), ("growth", 25), ("records", 20)], {"names": True}, 1),
    ("Orderkontoret – defektering", [("defekt", 600)], {"names": False, "rotate": False, "pinned_top": False}, 0),
    ("Produktionen – veckans försäljning och orderdjup", [("week", 40), ("orderdepth", 40)], {"names": False}, 0),
    ("Säljkontoret – säljare försäljning", [("sellers", 600)], {"names": True, "rotate": False}, 0),
    ("Produktionen – veckans viktiga varor", [("vip", 600)], {"names": False, "rotate": False}, 0),
    ("Säljkontoret – kampanjorder per säljare", [("korder", 600)], {"names": True, "rotate": False}, 0),
]
COOKIE = "lagerapp_display"


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    if not conn.execute("SELECT 1 FROM disp_profiles").fetchone():
        for name, views, st, priv in TEMPLATES:
            conn.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)",
                         (name, json.dumps([{"type": t, "seconds": s} for t, s in views]),
                          json.dumps({"animations": True, "refresh": 45, "pinned_top": True, **st}), priv, srv.now()))
    if not conn.execute("SELECT 1 FROM settings WHERE key='disp_tpl_defekt_v1'").fetchone():  # ny mall för befintliga installationer (en gång)
        name, views, st, priv = TEMPLATES[2]
        if not conn.execute("SELECT 1 FROM disp_profiles WHERE name=?", (name,)).fetchone():
            conn.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)",
                         (name, json.dumps([{"type": t, "seconds": s} for t, s in views]), json.dumps({"animations": True, "refresh": 30, **st}), priv, srv.now()))
        conn.execute("INSERT INTO settings(key, value) VALUES('disp_tpl_defekt_v1', '1')")
    if not conn.execute("SELECT 1 FROM settings WHERE key='disp_tpl_signage_v1'").fetchone():  # veckans försäljning, orderdjup, säljare (en gång)
        for name, views, st, priv in TEMPLATES[3:5]:
            if not conn.execute("SELECT 1 FROM disp_profiles WHERE name=?", (name,)).fetchone():
                conn.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)",
                             (name, json.dumps([{"type": t, "seconds": s} for t, s in views]), json.dumps({"animations": True, "refresh": 60, **st}), priv, srv.now()))
        conn.execute("INSERT INTO settings(key, value) VALUES('disp_tpl_signage_v1', '1')")
    if not conn.execute("SELECT 1 FROM settings WHERE key='disp_tpl_vip_v1'").fetchone():  # veckans viktiga varor (en gång)
        name, views, st, priv = TEMPLATES[5]
        if not conn.execute("SELECT 1 FROM disp_profiles WHERE name=?", (name,)).fetchone():
            conn.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)",
                         (name, json.dumps([{"type": t, "seconds": s} for t, s in views]), json.dumps({"animations": True, "refresh": 60, **st}), priv, srv.now()))
        conn.execute("INSERT INTO settings(key, value) VALUES('disp_tpl_vip_v1', '1')")
    if not conn.execute("SELECT 1 FROM settings WHERE key='disp_tpl_korder_v1'").fetchone():  # säljarna – kampanjorder (en gång)
        name, views, st, priv = TEMPLATES[6]
        if not conn.execute("SELECT 1 FROM disp_profiles WHERE name=?", (name,)).fetchone():
            conn.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)",
                         (name, json.dumps([{"type": t, "seconds": s} for t, s in views]), json.dumps({"animations": True, "refresh": 60, **st}), priv, srv.now()))
        conn.execute("INSERT INTO settings(key, value) VALUES('disp_tpl_korder_v1', '1')")
    conn.commit()


def _h(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def _log(c, u, action, detail=""):
    c.execute("INSERT INTO disp_log(at,user_id,action,detail) VALUES(?,?,?,?)", (srv.now(), u["id"] if u else None, action, detail[:500]))


def _profile(c, pid):
    r = c.execute("SELECT * FROM disp_profiles WHERE id=?", (pid,)).fetchone()
    if not r:
        return None
    p = dict(r)
    p["views"] = json.loads(p["views"] or "[]")
    p["settings"] = json.loads(p["settings"] or "{}")
    return p


def _cookie(h):
    raw = h.headers.get("Cookie") or ""
    for part in raw.split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return ""


def _device(c, h):
    tok = _cookie(h)
    if not tok:
        return None
    r = c.execute("SELECT * FROM disp_devices WHERE token_hash=? AND revoked=0", (_h(tok),)).fetchone()
    return dict(r) if r else None


# ------------------------------------------------------------------ data per vy (filtreras på servern)
def build(c, p):
    import kpi
    o = kpi.overview(c)
    types = {v["type"] for v in p["views"]}
    st = p["settings"]
    k = o["k"]
    out = {"profile": {"name": p["name"], "views": p["views"], "settings": {x: st.get(x) for x in ("animations", "refresh", "pinned_top", "names", "rotate", "sound")}},
           "generated": srv.now(), "today": o["today"], "history_from": o["history_from"], "sync": o["sync"],
           "top": {"today": k["today"]["value"], "today_goal": o["goals"].get("today"), "week_goal": o["goals"].get("week")}}
    try:  # Fortnox nås inte: skärmen säger det, sedan när och hur gamla siffrorna är (inga felmeddelanden eller detaljer)
        import fortnox
        hl = fortnox.health() if fortnox.connected() else None
        if hl and hl["down"]:
            out["fortnox_down"] = {"since": hl["since"], "data_at": hl.get("data_at") or "", "age": fortnox.age_text(hl.get("data_age_min"))}
    except Exception:
        pass
    if "sales" in types:
        out["sales"] = {"today": k["today"], "week": k["week"], "month": k["month"], "goals": o["goals"], "last30": o["last30"]}
    if "growth" in types:
        out["growth"] = {"r12": k["r12"], "year": k["year"], "years": o["years"], "months24": o["months24"], "forecast": o["forecast"],
                         "budget_year": o["budget_year"], "long_goal": o["long_goal"]}
    if "records" in types:
        with_m = [dict(r) for r in c.execute("SELECT text, at FROM disp_milestones ORDER BY at DESC LIMIT 8")]
        out["records"] = {"records": o["records"], "milestones": with_m, "history_from": o["history_from"]}
    if "team" in types:
        out["team"] = {"customers": o["customers"], "placements": o["placements"], "goals": o["goals"]}
        if st.get("names") or p["private"]:
            import kpi as _k
            out["team"]["sellers"] = [{x: s.get(x) for x in ("seller", "month", "month_ly", "month_goal", "month_pct")} for s in _k.seller_overview(c)
                                      if s["seller"] != "(saknar säljare)"]
    if "products" in types:
        out["products"] = {"top": o["top_articles"]}
    if "management" in types and p["private"]:
        import insikter
        a = insikter.analyse(c)
        try:
            import sales
            iv = sales.summary(c)
            inv = {"r12": iv["periods"]["r12"], "year": iv["periods"]["year"]} if iv.get("available") else None
        except Exception:
            inv = None
        out["management"] = {"invoiced": inv, "r12": k["r12"], "year": k["year"], "forecast": o["forecast"], "customers": o["customers"],
                             "lost": [{"customer": x["customer"], "value": x["year_value"], "last": x["last"]} for x in a["lost"][:8]],
                             "declining": [{"customer": x["customer"], "diff": x["diff"]} for x in a["trends"]["q"]["down"][:8]],
                             "stopped_value": round(sum(x["value_month"] for x in a["stopped"])),
                             "sellers": [{x: s.get(x) for x in ("seller", "month", "month_ly", "year", "year_ly", "month_goal", "month_pct")} for s in kpi.seller_overview(c)]}
    if "defekt" in types:
        out["defekt"] = defekt(c, o, st)
    if "activity" in types and (st.get("names") or p["private"]):  # individuella resultat bara där namn är tillåtna (säljkontoret)
        import saljaktivitet
        out["activity"] = saljaktivitet.screen(c)
    if "temps" in types:   # samma mätplatser, ordning och gränser som temperaturskylten
        try:
            import skylt
            if skylt.srv is None:
                skylt.srv = srv
            out["temps"] = skylt.view()
        except Exception as e:
            out["temps"] = {"title": "Temperaturer", "locations": [], "error": f"Temperaturerna kunde inte hämtas ({e.__class__.__name__})", "now": 0, "stale_min": 120}
    if "korder" in types and (st.get("names") or p["private"]):  # namn per person bara där namn är tillåtna
        import saljaktivitet
        out["korder"] = saljaktivitet.korder(c)
    if types & {"week", "orderdepth", "sellers", "vip"}:
        import signage
        if "vip" in types:
            out["vip"] = signage.vip(c)
        if "week" in types:
            out["week"] = signage.week(c)
        if "orderdepth" in types:
            out["orderdepth"] = signage.orderdepth(c)
        if "sellers" in types and (st.get("names") or p["private"]):  # namn och belopp per person bara där namn är tillåtna
            out["sellers"] = signage.sellers(c)
    _milestones(c, o)
    return out


def defekt(c, o, st):
    """Orderkontorets skärm: ringlista, orderstopp och dagens orderingång. Inga kundnamn, kontaktuppgifter,
    anteckningar eller individuella resultat – bara teamets gemensamma läge. Alla meddelanden räknas fram ur data."""
    import ringlista
    from datetime import date, timedelta
    try:
        s = ringlista.summary(c)
    except Exception as e:
        return {"error": f"Ringlistan kunde inte läsas: {e}"}
    forms = set(st.get("calls_forms") or [])
    cd = [g for g in s["countdown"] if not forms or g["form"] in forms]
    k = o["k"]["today"]
    since = (date.today() - timedelta(days=7)).isoformat()
    prev = (date.today() - timedelta(days=14)).isoformat()
    def per(a, b):
        rows = [dict(r) for r in c.execute("SELECT profile_id, dkey, outcome, answered, at FROM rl_contacts WHERE at >= ? AND at < ?", (a, b))]
        g = {}
        for r in sorted(rows, key=lambda r: r["at"]):
            g.setdefault((r["profile_id"], r["dkey"]), r)
        first = [r for r in g.values() if r["answered"] is not None]
        return {"first_pct": round(sum(1 for r in first if r["answered"]) / len(first) * 100) if first else None,
                "avoided": sum(1 for r in rows if r["outcome"] == "done"), "contacts": len(g)}
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    cur, old = per(since, tomorrow), per(prev, since)
    missed = c.execute("SELECT COUNT(*) FROM rl_state WHERE missed=1 AND dkey >= ?", (since,)).fetchone()[0]
    msgs = []
    for g in cd:
        if g["status"] == "red" and g["remaining"]:
            msgs.append({"level": "red", "text": f"Prioritera {g['form']} – {g['remaining']} kunder återstår före orderstopp {g['time']}"})
        elif g["status"] == "yellow" and g["remaining"]:
            msgs.append({"level": "yellow", "text": f"{g['form']}: orderstopp {g['time']} närmar sig – {g['remaining']} kvar"})
    if s["callbacks"]:
        msgs.append({"level": "blue", "text": f"{s['callbacks']} kunder väntar på återuppringning"})
    if s["ordered"]:
        msgs.append({"level": "green", "text": f"{s['ordered']} kunder har redan beställt"})
    if s["planned"] and not s["remaining"]:
        msgs.append({"level": "green", "text": "Dagens defektering är färdig – bra jobbat!"})
    work = s["remaining"] * 4
    open_min = sum(max(0, g["remaining_min"]) for g in cd[-1:]) if cd else None
    if open_min is not None and s["remaining"] and work > open_min:
        msgs.append({"level": "red", "text": f"Beräknat arbete ({work} min) överstiger tiden till sista orderstoppet ({open_min} min)"})
    try:
        import delivery
        hs = [d for d in sorted(__import__("kpi").holidays(date.today().year) | __import__("kpi").holidays(date.today().year + 1)) if date.today() < d <= date.today() + timedelta(days=10) and d.weekday() < 5]
        if hs:
            msgs.append({"level": "blue", "text": f"Helgdag {delivery.holiday_name(hs[0]).lower()} {hs[0].strftime('%d/%m')} – kontrollera leveranskalendern"})
    except Exception:
        pass
    return {"planned": s["planned"], "done": s["done"], "remaining": s["remaining"], "ordered": s["ordered"], "callbacks": s["callbacks"], "risk": s["risk"],
            "progress": round(s["done"] / s["planned"] * 100) if s["planned"] else 0, "countdown": cd, "messages": msgs[:6],
            "orders_today": {"value": k["value"], "orders": k["orders"], "kg": k["kg"], "kg_coverage": k["kg_coverage"]},
            "placements_week": o["placements"]["week"], "first_pct": cur["first_pct"], "first_pct_prev": old["first_pct"],
            "avoided": cur["avoided"], "avoided_prev": old["avoided"], "missed_week": missed,
            "saved_min_est": cur["avoided"] * 4, "sound": bool(st.get("sound")), "now": s["now"]}


def _milestones(c, o):
    """Spara uppnådda milstolpar en gång (visas inte igen vid omladdning)."""
    rec, g = o["records"], o["goals"]
    new = []
    if rec["day"]["is_record"]:
        new.append((f"record:day:{o['today']}", f"Nytt dagsrekord: {rec['day']['current']:,} kr".replace(",", " ")))
    if rec["week"]["is_record"]:
        new.append((f"record:week:{o['k']['week']['from']}", f"Nytt veckorekord: {rec['week']['current']:,} kr".replace(",", " ")))
    if rec["month"]["is_record"]:
        new.append((f"record:month:{o['today'][:7]}", f"Nytt månadsrekord: {rec['month']['current']:,} kr".replace(",", " ")))
    for nm, sv in (("week", "Veckans"), ("month", "Månadens")):
        if g.get(nm) and g[nm]["pct"] is not None and g[nm]["pct"] >= 100:
            new.append((f"goal:{nm}:{o['k'][nm]['from']}", f"{sv} försäljningsmål är uppnått!"))
    for key, text in new:
        c.execute("INSERT OR IGNORE INTO disp_milestones(key,text,at) VALUES(?,?,?)", (key, text, srv.now()))
    if new:
        c.commit()


# ------------------------------------------------------------------ publika (enhets-)anrop
def pair(h, u):
    """Kiosk-PC:n skickar engångskoden; får en enhetsnyckel i en HttpOnly-cookie."""
    d = h.body()
    code = str(d.get("code") or "").strip().replace(" ", "")
    ip = srv.sakerhet.client_ip(h)
    if not srv.sakerhet.pair_allowed(ip):
        raise srv.ApiError(429, "För många felaktiga koder. Vänta 15 minuter.")
    bad = False
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM disp_devices WHERE pair_code=? AND revoked=0", (code,)).fetchone() if code else None
        if not r or (r["pair_expires"] or 0) < time.time():
            bad = True
            # Felaktiga koder räknas mot ALLA väntande koder: efter 20 fel måste en ny kod skapas (granskningen F3)
            if srv.sakerhet.pair_failed(ip) and code:
                c.execute("UPDATE disp_devices SET pair_code=NULL, pair_expires=NULL WHERE pair_code IS NOT NULL")
                c.commit()
    if bad:
        time.sleep(1)  # bromsa gissningar – utanför låset, annars fryser hela Portalen (granskningen F3)
        raise srv.ApiError(400, "Fel eller utgången kod. Skapa en ny kod under Sälj → Skärmar.")
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM disp_devices WHERE pair_code=? AND revoked=0", (code,)).fetchone()
        if not r or (r["pair_expires"] or 0) < time.time():
            raise srv.ApiError(400, "Fel eller utgången kod. Skapa en ny kod under Sälj → Skärmar.")
        tok = secrets.token_urlsafe(40)
        c.execute("UPDATE disp_devices SET token_hash=?, pair_code=NULL, pair_expires=NULL, last_seen=?, last_ip=? WHERE id=?",
                  (_h(tok), srv.now(), srv.sakerhet.client_ip(h), r["id"]))
        _log(c, None, "pair", f"enhet {r['id']} {r['name']} kopplad från {srv.sakerhet.client_ip(h)}")
        c.commit()
    secure = srv.sakerhet.cookie_flags(h) or ("; Secure" if getattr(srv, "HTTPS", False) else "")
    h.send_json({"ok": True, "name": r["name"]},
                headers={"Set-Cookie": f"{COOKIE}={tok}; Path=/api/display; HttpOnly; SameSite=Strict; Max-Age=315360000{secure}"})


# ------------------------------------------------------------------ dölj alla skärmar (besök)
HIDE_PERMS = ("display_admin", "mgmt_view", "manage_users")


def hidden():
    """Sant när alla skärmar ska visa bara loggan (Mattias 2026-12-07: när konkurrenter eller andra besökare kommer förbi)."""
    try:
        return srv.get_setting("disp_hidden", "") == "1"
    except Exception:
        return False


def hide_public(h, u):
    """Skärmarna frågar var 4:e sekund. Svarar bara ja eller nej – inga uppgifter om vem eller varför."""
    h.send_json({"hidden": hidden()})


def _hide_state():
    return {"hidden": hidden(), "by": srv.get_setting("disp_hidden_by", ""), "at": srv.get_setting("disp_hidden_at", "")}


def hide_get(h, u):
    h.send_json(_hide_state())


def hide_set(h, u):
    on = bool((h.body() or {}).get("on"))
    with srv.db_lock:
        c = srv.db()
        for k, v in (("disp_hidden", "1" if on else ""), ("disp_hidden_by", (u["display_name"] if "display_name" in u.keys() else "") or u["username"]), ("disp_hidden_at", srv.now())):
            c.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        c.commit()
    print(f"Skärmar: {'dolda' if on else 'visas igen'} av {u['username']}")
    h.send_json(_hide_state())


def data(h, u):
    """Skärmens data. Kiosk: enhetscookie. Förhandsgranskning: inloggad användare + ?preview=<profil>."""
    if hidden():   # inga siffror lämnar servern medan skärmarna är dolda
        h.send_json({"hidden": True})
        return
    qs = getattr(h, "query", {}) or {}
    with srv.db_lock:
        c = srv.db()
        prof = None
        if qs.get("preview"):
            usr = h.current_user()
            if not usr:   # inloggningen har gått ut (eller saknas) – 401 så att sidan kan säga det
                raise srv.ApiError(401, "Inloggningen har gått ut – logga in i Portalen igen")
            if not srv.can(usr, "display_admin"):
                raise srv.ApiError(403, "Förhandsgranskning kräver behörigheten Skärmar")
            prof = _profile(c, int(qs["preview"]) if str(qs["preview"]).isdigit() else 0)
            if prof and prof["private"] and not srv.can(usr, "mgmt_view"):
                raise srv.ApiError(403, "Ledningsskärmen kräver ledningsbehörighet")
        else:
            dev = _device(c, h)
            if not dev:
                raise srv.ApiError(401, "Skärmen är inte kopplad")
            c.execute("UPDATE disp_devices SET last_seen=?, last_ip=? WHERE id=?", (srv.now(), srv.sakerhet.client_ip(h), dev["id"]))
            prof = _profile(c, dev["profile_id"]) if dev["profile_id"] else None
            if not prof:
                c.commit()
                h.send_json({"unassigned": True, "device": dev["name"]})
                return
        if not prof:
            raise srv.ApiError(404, "Skärmprofilen finns inte")
        out = build(c, prof)
        if not qs.get("preview"):
            c.execute("UPDATE disp_devices SET last_ok=? WHERE id=?", (srv.now(), dev["id"]))
        c.commit()
    h.send_json(out)


# ------------------------------------------------------------------ administration
def admin_list(h, u):
    with srv.db_lock:
        c = srv.db()
        profs = [_profile(c, r[0]) for r in c.execute("SELECT id FROM disp_profiles ORDER BY id")]
        devs = [{k: v for k, v in dict(r).items() if k not in ("token_hash",)} | {"paired": bool(r["token_hash"])}
                for r in c.execute("SELECT * FROM disp_devices ORDER BY revoked, id")]
        log = [dict(r) for r in c.execute("SELECT l.at, l.action, l.detail, u.username FROM disp_log l LEFT JOIN users u ON u.id=l.user_id ORDER BY l.id DESC LIMIT 30")]
    if not srv.can(u, "mgmt_view"):
        profs = [p for p in profs if not p["private"]]
    for d in devs:
        if d.get("pair_expires") and d["pair_expires"] < time.time():
            d["pair_code"] = None
    h.send_json({"profiles": profs, "devices": devs, "views": VIEWS, "log": log, "can_private": srv.can(u, "mgmt_view")})


def _clean_profile(d, u):
    name = srv.txt(d, "name", 80)
    if not name:
        raise srv.ApiError(400, "Ange ett namn")
    priv = 1 if d.get("private") else 0
    if priv and not srv.can(u, "mgmt_view"):
        raise srv.ApiError(403, "Bara ledningen kan skapa privata ledningsskärmar")
    views = []
    for v in d.get("views") or []:
        t = v.get("type")
        if t in VIEWS and (t in PUBLIC_VIEWS or priv):
            views.append({"type": t, "seconds": max(8, min(600, int(v.get("seconds") or 25)))})
    if not views:
        raise srv.ApiError(400, "Välj minst en vy")
    s = d.get("settings") or {}
    st = {"names": bool(s.get("names")), "animations": s.get("animations") is not False, "pinned_top": s.get("pinned_top") is not False,
          "refresh": max(20, min(600, int(s.get("refresh") or 45))), "rotate": s.get("rotate") is not False,
          "sound": bool(s.get("sound")), "calls_forms": [str(x)[:80] for x in (s.get("calls_forms") or [])][:30]}
    return name, json.dumps(views), json.dumps(st), priv


def profile_save(h, u, pid=None):
    name, views, st, priv = _clean_profile(h.body(), u)
    with srv.db_lock:
        c = srv.db()
        if pid:
            old = c.execute("SELECT private FROM disp_profiles WHERE id=?", (pid,)).fetchone()
            if not old:
                raise srv.ApiError(404, "Profilen finns inte")
            if old[0] and not srv.can(u, "mgmt_view"):
                raise srv.ApiError(403, "Bara ledningen kan ändra ledningsskärmen")
            c.execute("UPDATE disp_profiles SET name=?, views=?, settings=?, private=?, updated_at=? WHERE id=?", (name, views, st, priv, srv.now(), pid))
        else:
            pid = c.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES(?,?,?,?,?)", (name, views, st, priv, srv.now())).lastrowid
        _log(c, u, "profile", f"{name}: {views} {st}")
        c.commit()
        h.send_json(_profile(c, pid))


def profile_update(h, u, pid):
    profile_save(h, u, int(pid))


def device_create(h, u):
    d = h.body()
    name = srv.txt(d, "name", 80) or "Skärm"
    pid = d.get("profile_id")
    with srv.db_lock:
        c = srv.db()
        if pid and not c.execute("SELECT 1 FROM disp_profiles WHERE id=?", (pid,)).fetchone():
            raise srv.ApiError(400, "Profilen finns inte")
        code = f"{secrets.randbelow(10**6):06d}"
        did = c.execute("INSERT INTO disp_devices(name,profile_id,pair_code,pair_expires,created_at) VALUES(?,?,?,?,?)",
                        (name, pid or None, code, time.time() + 900, srv.now())).lastrowid
        _log(c, u, "device-create", f"{did} {name}")
        c.commit()
    h.send_json({"id": did, "pair_code": code, "expires_min": 15})


def device_update(h, u, did):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM disp_devices WHERE id=?", (did,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Skärmen finns inte")
        if "profile_id" in d:
            c.execute("UPDATE disp_devices SET profile_id=? WHERE id=?", (d.get("profile_id") or None, did))
        if "name" in d:
            c.execute("UPDATE disp_devices SET name=? WHERE id=?", (srv.txt(d, "name", 80) or r["name"], did))
        if d.get("revoke"):
            c.execute("UPDATE disp_devices SET revoked=1, token_hash=NULL, pair_code=NULL WHERE id=?", (did,))
        if d.get("new_code"):
            code = f"{secrets.randbelow(10**6):06d}"
            c.execute("UPDATE disp_devices SET pair_code=?, pair_expires=?, revoked=0 WHERE id=?", (code, time.time() + 900, did))
        _log(c, u, "device-update", f"{did} {json.dumps(d, ensure_ascii=False)}")
        c.commit()
        r = dict(c.execute("SELECT * FROM disp_devices WHERE id=?", (did,)).fetchone())
    r.pop("token_hash", None)
    h.send_json(r)


ROUTES = [
    ("POST", r"/api/display/pair", pair, None),
    ("GET", r"/api/display/data", data, None),
    ("GET", r"/api/display/dold", hide_public, None),
    ("GET", r"/api/display/dolj", hide_get, HIDE_PERMS),
    ("POST", r"/api/display/dolj", hide_set, HIDE_PERMS),
    ("GET", r"/api/display/admin", admin_list, "display_admin"),
    ("POST", r"/api/display/profiles", profile_save, "display_admin"),
    ("PUT", r"/api/display/profiles/(\d+)", profile_update, "display_admin"),
    ("POST", r"/api/display/devices", device_create, "display_admin"),
    ("PUT", r"/api/display/devices/(\d+)", device_update, "display_admin"),
]
