"""
Temperaturskylt (digital signage): hämtar aktuella temperaturer från Celsiview och visar dem på en egen sida,
/skylt.html?k=<nyckel>, som kan stå öppen på en skärm utan inloggning.

Celsiviews API: https://api.celsiview.se/api/v2/locations. Application Key skickas i X-Application-Key. Om
API-nyckeln har Client Key skickas dessutom en slumpsträng (100+ tecken) i X-Request-Nonce och
sha256(Client Key + nonce) i X-Request-Key – ny nonce för varje anrop (enligt Celsiviews API-hjälp).
Nyckeln skapas i Celsiview för en tjänsteanvändare med rollen API (och INVENTORY för att läsa platser). Svaret innehåller per mätplats bl.a. name, last_value, last_unit,
last_value_time (unix-tid), min/max (larmgränser) och larmflaggor (f_min, f_max, f_lost).
Nycklarna sparas bara på servern och skickas aldrig tillbaka till webbläsaren.
"""
import hashlib
import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

srv = None
_cache = {"at": 0, "locations": [], "error": "", "ok_at": 0}
_lock = threading.Lock()
_last_view = {"at": 0}

DEFAULT_BASE = "https://api.celsiview.se/api/v2"


def _get(k, d=""):
    return srv.get_setting("sk_" + k, d)


def _set(**kv):
    with srv.db_lock:
        for k, v in kv.items():
            srv.db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             ("sk_" + k, "" if v is None else str(v)))
        srv.db().commit()


def init(server_module, conn):
    global srv
    srv = server_module
    if not conn.execute("SELECT 1 FROM settings WHERE key='sk_token'").fetchone():
        conn.execute("INSERT INTO settings(key,value) VALUES('sk_token',?)", (secrets.token_urlsafe(18),))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _shape(j):
    """Celsiviews svar -> lista med mätplatser."""
    out = []
    for l in (j.get("locations") if isinstance(j, dict) else j) or []:
        out.append({"id": str(l.get("zid") or l.get("id") or l.get("name")), "name": " ".join(str(l.get("name") or "").split()),
                    "value": _num(l.get("last_value")), "unit": l.get("last_unit") or l.get("unit") or "",
                    "time": int(l.get("last_value_time") or 0) or None, "min": _num(l.get("min")), "max": _num(l.get("max")),
                    # f_min/f_max: 0 = ok, 1 = utanför gränsen men larmfördröjningen har inte gått ut, 2 = larm, 3 = larm avstängt
                    "f_min": int(l.get("f_min") or 0), "f_max": int(l.get("f_max") or 0), "f_lost": bool(int(l.get("f_lost") or 0)), "f_lb": bool(int(l.get("f_lb") or 0)),   # lågt batteri på givaren
                    "group": l.get("group_zid") or ""})
    return out


DEMO = [("Kyl 1", 3.4, 0, 8), ("Kyl 2", 5.1, 0, 8), ("Frysrum", -21.6, -30, -18), ("Expedition", 4.3, 0, 10),
        ("Kvarnrum", 9.2, 0, 8), ("Chockkyl", 1.9, 0, 8)]


def fetch(force=False):
    """Hämtar från Celsiview (högst en gång per intervall om inte force)."""
    interval = max(30, int(_num(_get("interval", "60")) or 60))
    with _lock:
        if not force and time.time() - _cache["at"] < interval:
            return _cache
        _cache["at"] = time.time()
    if _get("demo") == "1":
        now = int(time.time())
        locs = [{"id": "demo%d" % i, "name": n, "value": v, "unit": "°C", "time": now - 300 * i, "min": a, "max": b,
                 "f_min": 0, "f_max": 2 if v > b else 0, "f_lost": False, "f_lb": n == "Kyl 2", "group": ""} for i, (n, v, a, b) in enumerate(DEMO)]
        locs[-1]["time"] = now - 6 * 3600
        with _lock:
            _cache.update(locations=locs, error="", ok_at=time.time())
        return _cache
    app, client = _get("app_key"), _get("client_key")
    if not app:
        with _lock:
            _cache.update(error="Celsiview-nyckel saknas – lägg in den under Användare → Temperaturskylt.")
        return _cache
    base = (_get("base") or DEFAULT_BASE).rstrip("/")
    headers = {"X-Application-Key": app, "Accept": "application/json", "User-Agent": "Lagersaldo-skylt"}
    if client:
        nonce = secrets.token_urlsafe(96)  # 128 tecken
        headers.update({"X-Request-Nonce": nonce, "X-Request-Key": hashlib.sha256((client + nonce).encode("utf-8")).hexdigest()})
    req = urllib.request.Request(base + "/locations", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            j = json.loads(r.read().decode("utf-8"))
        locs = _shape(j)
        with _lock:
            _cache.update(locations=locs, error="" if locs else "Celsiview svarade, men utan mätplatser.", ok_at=time.time())
    except urllib.error.HTTPError as e:
        msg = {401: "Celsiview nekade nycklarna (401)", 403: "Celsiview nekade åtkomst (403) – har tjänsteanvändaren rollen INVENTORY och åtkomst till platserna?"}.get(e.code, f"Celsiview svarade {e.code}")
        why = _reason(e, app, client)
        if why:
            msg += f" – Celsiview: {why}"
        _log(f"{msg} (Client Key {'skickad' if client else 'inte skickad'})")
        with _lock:
            _cache["error"] = msg
    except Exception as e:  # nätverk, ogiltigt svar
        msg = f"Kunde inte nå Celsiview: {e.__class__.__name__}"
        _log(f"{msg}: {str(e)[:200]}")
        with _lock:
            _cache["error"] = msg
    else:
        if _cache.get("_logged_err"):
            _log(f"Celsiview svarar igen – {len(locs)} mätplatser")
        _cache["_logged_err"] = ""
    return _cache


def _reason(e, app, client):
    """Celsiviews egen förklaring ur felsvaret (kort, utan nycklar)."""
    try:
        raw = e.read(2000).decode("utf-8", "replace")
    except Exception:
        return ""
    txt = raw
    try:
        j = json.loads(raw)
        if isinstance(j, dict):
            txt = j.get("message") or j.get("error") or j.get("status") or j.get("errors") or raw
    except ValueError:
        pass
    txt = " ".join(str(txt).split())
    for k in (app, client):
        if k:
            txt = txt.replace(k, "***")
    return txt[:200]


def _log(msg):
    """Skriver Celsiview-fel i appens logg – samma fel bara en gång tills det ändras."""
    if _cache.get("_logged_err") == msg:
        return
    _cache["_logged_err"] = msg
    try:
        sys.stderr.write(time.strftime("%Y-%m-%d %H:%M:%S") + " Temperaturskylt: " + msg + "\n")
    except Exception:
        pass


def _poller():
    while True:
        try:
            if time.time() - _last_view["at"] < 900:  # hämta bara när skylten är öppen någonstans
                fetch()
        except Exception:
            pass
        time.sleep(15)


def start_poller():
    threading.Thread(target=_poller, daemon=True).start()


def _view_settings():
    try:
        hidden = json.loads(_get("hidden") or "[]")
        order = json.loads(_get("order") or "[]")
    except ValueError:
        hidden, order = [], []
    return {"title": _get("title") or "Temperaturer", "stale_min": int(_num(_get("stale_min", "120")) or 120),
            "hidden": hidden, "order": order, "cols": int(_num(_get("cols", "0")) or 0)}


# ---------------------------------------------------------------------------- API
def data(h, u):
    """Öppen för skärmen – kräver skyltens nyckel i adressen (?k=…)."""
    if not secrets.compare_digest(str(h.query.get("k") or ""), _get("token")):
        raise srv.ApiError(403, "Fel eller gammal skyltlänk")
    _last_view["at"] = time.time()
    try:   # "Dölj skärmarna": bara loggan visas, inga värden skickas
        import display
        if display.hidden():
            h.send_json({"hidden": True})
            return
    except Exception:
        pass
    h.send_json(view())


def view():
    """Det skylten visar – samma urval och ordning används av vyn Temperaturer i skärmprofilerna."""
    _last_view["at"] = time.time()
    c = fetch()
    v = _view_settings()
    pos = {x: i for i, x in enumerate(v["order"])}
    locs = [l for l in c["locations"] if l["id"] not in v["hidden"]]
    locs.sort(key=lambda l: (pos.get(l["id"], 10 ** 6), l["name"].lower()))
    return {"title": v["title"], "stale_min": v["stale_min"], "cols": v["cols"], "locations": locs,
            "error": c["error"], "ok_at": int(c["ok_at"]) or None, "now": int(time.time()), "demo": _get("demo") == "1"}


def settings_get(h, u):
    c = fetch()
    v = _view_settings()
    h.send_json({**v, "base": _get("base") or DEFAULT_BASE, "has_app_key": bool(_get("app_key")), "has_client_key": bool(_get("client_key")),
                 "interval": int(_num(_get("interval", "60")) or 60), "token": _get("token"), "demo": _get("demo") == "1",
                 "locations": [{"id": l["id"], "name": l["name"], "value": l["value"], "unit": l["unit"]} for l in c["locations"]],
                 "error": c["error"], "ok_at": int(c["ok_at"]) or None})


def settings_put(h, u):
    d = h.body()
    kv = {}
    for k in ("app_key", "client_key"):  # tomt = behåll; "-" = ta bort
        v = str(d.get(k) or "").strip()
        if v == "-":
            kv[k] = ""
        elif v:
            kv[k] = v[:400]
    if "base" in d:
        b = str(d.get("base") or "").strip()
        if b and not b.startswith("https://"):
            raise srv.ApiError(400, "Adressen måste börja med https://")
        kv["base"] = b[:200]
    if "title" in d:
        kv["title"] = str(d.get("title") or "")[:80]
    for k, lo, hi in (("stale_min", 5, 10080), ("interval", 30, 3600), ("cols", 0, 8)):
        if k in d:
            n = _num(d.get(k))
            if n is None or not lo <= n <= hi:
                raise srv.ApiError(400, f"Ogiltigt värde för {k}")
            kv[k] = int(n)
    for k in ("hidden", "order"):
        if k in d:
            kv[k] = json.dumps([str(x) for x in (d.get(k) or [])][:500])
    if "demo" in d:
        kv["demo"] = "1" if d.get("demo") else ""
    if kv:
        _set(**kv)
    fetch(force=True)
    return settings_get(h, u)


def new_token(h, u):
    _set(token=secrets.token_urlsafe(18))
    return settings_get(h, u)


def fetch_now(h, u):
    fetch(force=True)
    return settings_get(h, u)


ROUTES = [
    ("GET", r"/api/skylt/data", data, None),
    ("GET", r"/api/skylt/settings", settings_get, "manage_users"),
    ("PUT", r"/api/skylt/settings", settings_put, "manage_users"),
    ("POST", r"/api/skylt/token", new_token, "manage_users"),
    ("POST", r"/api/skylt/fetch", fetch_now, "manage_users"),
]
