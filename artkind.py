"""Lösvikt eller paketerat per artikel (Mattias 2026-12-09: "bygga en lista som lägger till en kategori i Fortnox i artikeln under
anteckningar, men nu lägger vi bara till i databasen, så får vi uppdatera Fortnox när vi är i drift").

Ordning när Portalen avgör om en artikel är lösvikt:
  1. Valet i listan (tabellen art_kind) – sätts i Fortnox → Lösvikt/paketerat.
  2. TYP=LÖSVIKT eller TYP=PAKETERAT i artikelns anteckning i Fortnox (när det har förts över).
  3. Regeln ur benämningen och enheten (kampanj.rule_bulk).
Listan visar vilken anteckning som ska läggas in i Fortnox (TYP=LÖSVIKT / TYP=PAKETERAT). Inget skrivs till Fortnox härifrån.
"""
import re
import time
from collections import defaultdict
from datetime import date, timedelta

srv = None
PERM = ("manage_users", "manage_stock", "calls_admin")
KINDS = {"lv": "Lösvikt", "kp": "Paketerat"}
NOTE = {"lv": "TYP=LÖSVIKT", "kp": "TYP=PAKETERAT"}
TYP_RE = re.compile(r"(?<![A-Za-z0-9_])TYP\s*=\s*(LÖSVIKT|LOSVIKT|PAKETERAT|PAKETERAD|KP|LV)(?![A-Za-zÅÄÖåäö0-9_])", re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS art_kind (
  article_number TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                 -- lv = lösvikt, kp = paketerat
  updated_at TEXT, updated_by TEXT
);
"""
_cache = {"at": 0, "key": None, "map": {}}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _fortnox_tags(c):
    """{artikel: 'lv'|'kp'} ur TYP=… i artikelkortet."""
    out = {}
    try:
        import signage
        has_detail = "detail" in {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
        for nr, raw, det in c.execute("SELECT article_number, raw, %s FROM fx_articles" % ("detail" if has_detail else "NULL")):
            for src in (det, raw):
                if not src:
                    continue
                m = TYP_RE.search(signage.note_text(src))
                if m:
                    out[nr] = "lv" if m.group(1).upper() in ("LÖSVIKT", "LOSVIKT", "LV") else "kp"
                    break
    except Exception:
        pass
    return out


def kinds(c):
    """{artikel: ('lv'|'kp', källa)} för artiklar som är satta i listan eller märkta i Fortnox. Cachas en kort stund."""
    try:
        key = c.execute("SELECT COUNT(*), MAX(updated_at) FROM art_kind").fetchone()[:]
    except Exception:
        key = None
    if _cache["key"] == key and time.time() - _cache["at"] < 120:
        return _cache["map"]
    m = {a: (k, "Fortnox") for a, k in _fortnox_tags(c).items()}
    try:
        for a, k in c.execute("SELECT article_number, kind FROM art_kind"):
            m[a] = (k, "listan")
    except Exception:
        pass
    _cache.update(at=time.time(), key=key, map=m)
    return m


def is_bulk(c, art, desc, unit, km=None):
    km = kinds(c) if km is None else km
    if art in km:
        return km[art][0] == "lv"
    import kampanj
    return kampanj.rule_bulk(desc, unit)


def build(c, today=None):
    today = today or date.today()
    import kampanj
    lo = (today - timedelta(days=365)).isoformat()
    kr = defaultdict(float)
    try:
        import salesq
        for d, cn, a, q, v, doc in salesq.lines(c, "fakturerat"):
            if d and d[:10] >= lo:
                kr[a] += v
    except Exception:
        pass
    tags = _fortnox_tags(c)
    own = {r[0]: dict(r) for r in c.execute("SELECT article_number, kind, updated_at, updated_by FROM art_kind")}
    rows = []
    for nr, d, u, act in c.execute("SELECT article_number, description, unit, active FROM fx_articles"):
        if not act and nr not in own:
            continue
        if kr.get(nr, 0) <= 0 and nr not in own and nr not in tags:
            continue
        rule = "lv" if kampanj.rule_bulk(d, u) else "kp"
        o = own.get(nr)
        cur = o["kind"] if o else tags.get(nr) or rule
        rows.append({"article": nr, "description": d or "", "unit": u or "", "sales_kr": round(kr.get(nr, 0)), "rule": rule, "fortnox": tags.get(nr),
                     "own": o["kind"] if o else None, "by": (o or {}).get("updated_by"), "at": (o or {}).get("updated_at"), "kind": cur,
                     "note": NOTE[cur], "note_missing": tags.get(nr) != cur})
    rows.sort(key=lambda x: (-x["sales_kr"], x["article"]))
    return {"rows": rows, "kinds": KINDS, "since": lo,
            "lv": sum(1 for x in rows if x["kind"] == "lv"), "kp": sum(1 for x in rows if x["kind"] == "kp"),
            "own": sum(1 for x in rows if x["own"]), "note_missing": sum(1 for x in rows if x["own"] and x["note_missing"])}


def api_get(h, u):
    with srv.db_lock:
        h.send_json(build(srv.db()))


def api_put(h, u):
    """Body: {"items": [{"article": "1081", "kind": "lv"|"kp"|null}]} – null tar bort valet (regeln/Fortnox gäller igen)."""
    d = h.body() or {}
    items = d.get("items") or []
    if not isinstance(items, list) or not items or len(items) > 500:
        raise srv.ApiError(400, "Inget att spara")
    who = (u["display_name"] or u["username"]) if u else ""
    with srv.db_lock:
        c = srv.db()
        for it in items:
            art = str(it.get("article") or "").strip()
            if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
                raise srv.ApiError(400, f"Artikeln {art or '(tom)'} finns inte i Fortnox-registret")
            k = it.get("kind")
            if k in (None, ""):
                c.execute("DELETE FROM art_kind WHERE article_number=?", (art,))
                continue
            if k not in KINDS:
                raise srv.ApiError(400, "Välj lösvikt eller paketerat")
            c.execute("INSERT INTO art_kind(article_number, kind, updated_at, updated_by) VALUES(?,?,?,?) "
                      "ON CONFLICT(article_number) DO UPDATE SET kind=excluded.kind, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                      (art, k, srv.now(), who))
        c.commit()
    _cache["key"] = None
    h.send_json({"ok": True})


ROUTES = [("GET", r"/api/artikeltyp", api_get, PERM),
          ("PUT", r"/api/artikeltyp", api_put, PERM)]
