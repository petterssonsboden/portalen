"""Kampanjbeställning i Portalen (Mattias 2026-12-07) – motsvarar kundens beställningssida i gamla B2B-portalen.

En inloggad säljare (senare kunden själv) väljer kund, ser veckans kampanj för kundens prislista och fyller i antal per
leveransdag. En order sparas per leveransdag, precis som gamla portalen gör.

Regler:
 * Ordern sparas i Portalen. INGENTING skrivs till Fortnox – det kräver Mattias uttryckliga godkännande och kommer senare.
   I stället går ett mejl till orderkontoret (standard order@petterssonschark.se) som lägger in ordern.
 * Priset räknas alltid på servern: ordinarie pris ur kundens prislista × (1 − kampanjrabatt). Klienten kan inte skicka pris.
 * En kampanj går att beställa till från fredagen före kampanjveckan t.o.m. fredagen i veckan (window) – Mattias 2026-12-08.
   Uppföljningen (kampanj.camp_week) räknar fortfarande en fredagsleverans till nästa veckas kampanj.
   En kampanjvecka kan alltså beställas till fredagen före t.o.m. torsdagen.
 * Bara kundens leveransdagar går att välja: DELIVERY_DAYS=Mån, Tis, … i kundens anteckning i Fortnox. Saknas raden gäller mån–fre.
 * Alla belopp är exkl. moms och utan emballage.
 * Byggs för att kunna nås publikt senare: behörighet på varje rutt, all indata kontrolleras, dubbelklick ger inte dubbla ordrar.
"""
import json
import re
from datetime import date, timedelta

import kampanj

srv = None
PERMS = kampanj.PERMS
ADMIN = kampanj.ADMIN
DEFAULT_MAIL = "order@petterssonschark.se"
WD = ["Mån", "Tis", "Ons", "Tor", "Fre", "Lör", "Sön"]
WD_KEY = {"mån": 0, "man": 0, "mon": 0, "tis": 1, "tue": 1, "ons": 2, "wed": 2, "tor": 3, "tors": 3, "thu": 3, "fre": 4, "fri": 4, "lör": 5, "lor": 5, "sat": 5, "sön": 6, "son": 6, "sun": 6}
SCHEMA = """
CREATE TABLE IF NOT EXISTS camp_orders (
  id INTEGER PRIMARY KEY, token TEXT NOT NULL, customer_number TEXT NOT NULL, customer_name TEXT NOT NULL DEFAULT '', price_list TEXT NOT NULL DEFAULT '',
  camp_id INTEGER, week_monday TEXT NOT NULL, delivery_date TEXT NOT NULL, our_ref TEXT NOT NULL DEFAULT '', your_ref TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'sparad', total REAL NOT NULL DEFAULT 0, mail_at TEXT, mail_error TEXT NOT NULL DEFAULT '',
  created_at TEXT, created_by INTEGER, cancelled_at TEXT, cancelled_by INTEGER,
  UNIQUE(token, delivery_date)
);
CREATE TABLE IF NOT EXISTS camp_order_rows (
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES camp_orders(id), article_number TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '', qty REAL NOT NULL, list_price REAL, discount_pct REAL NOT NULL DEFAULT 0, price REAL
);
CREATE INDEX IF NOT EXISTS camp_orders_cust ON camp_orders(customer_number, week_monday);
-- order som rensats bort inför driftstart: hela ordern sparas här som JSON, så att ingenting går förlorat
CREATE TABLE IF NOT EXISTS camp_orders_removed (
  id INTEGER PRIMARY KEY, removed_at TEXT NOT NULL, removed_by TEXT NOT NULL DEFAULT '', order_id INTEGER, customer_number TEXT, created_at TEXT, data TEXT NOT NULL
);
"""
STATUS = {"sparad": "Sparad i Portalen", "makulerad": "Makulerad"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    if "is_packaging" not in {r[1] for r in c.execute("PRAGMA table_info(camp_order_rows)")}:   # emballageraden märks (additivt)
        c.execute("ALTER TABLE camp_order_rows ADD COLUMN is_packaging INTEGER NOT NULL DEFAULT 0")
    if "customer_number" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:
        c.execute("ALTER TABLE users ADD COLUMN customer_number TEXT")  # kundinloggning: kontot hör till en kund i Fortnox
    if "email" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:
        c.execute("ALTER TABLE users ADD COLUMN email TEXT")           # e-post per inloggning – för utskick till alla i butiken (Mattias 2026-12-07)
    if "mail_ok" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:
        c.execute("ALTER TABLE users ADD COLUMN mail_ok INTEGER NOT NULL DEFAULT 1")  # personen kan tacka nej till utskick
    c.commit()


# ====================================================================== kundinloggning
# Mattias 2026-12-07: kunden loggar in med sitt kundnummer från Fortnox (t.ex. 30016). Lösenordet sparas i Portalens databas
# (som hash, aldrig i klartext och aldrig i Fortnox). En butik kan ha flera inloggningar: den första heter kundnumret,
# nästa 30016-2, 30016-3 … med var sitt namn och lösenord, så att det syns vem som lade ordern.
# Ett kundkonto har inga behörigheter i Portalen. Servern släpper bara fram rutterna i CUSTOMER_OK och beställningssidan,
# och kunden ser bara sin egen kund, sin kampanjlista och sina egna ordrar.
_fail = {}  # user_id -> (antal, första tid)
STATIC_OK = ("/bestallning", "/kampanjorder", "/kampanjorder.html", "/kund", "/kund.html", "/foljesedel", "/foljesedel.html", "/favicon.ico", "/ps-ui.css")


def is_customer(u):
    """Kundnumret om användaren är en kundinloggning, annars None."""
    try:
        return (u["customer_number"] or None) if u is not None and "customer_number" in u.keys() else None
    except Exception:
        return None


def locked(uid):
    import time
    n, first = _fail.get(uid, (0, 0))
    return n >= 5 and time.time() - first < 900


def failed(uid):
    import time
    n, first = _fail.get(uid, (0, time.time()))
    if time.time() - first >= 900:
        n, first = 0, time.time()
    _fail[uid] = (n + 1, first)


def cleared(uid):
    _fail.pop(uid, None)


def static_blocked(h, path):
    """Sant när en inloggad kund försöker öppna en annan sida än sin egen. Bilder och logga under /brand/ släpps fram."""
    if path in STATIC_OK or path.startswith("/brand/") or "lager_session" not in str(h.headers.get("Cookie", "")):
        return False
    return bool(is_customer(h.current_user()))


def _own(u):
    return is_customer(u)


def _accounts(c, nr):
    return [{"id": r["id"], "username": r["username"], "name": r["display_name"], "active": bool(r["active"]), "must_change": bool(r["must_change"]), "last_seen": r["last_seen"] or "",
             "email": r["email"] or "", "mail_ok": bool(r["mail_ok"])}
            for r in c.execute("SELECT id, username, display_name, active, must_change, last_seen, email, mail_ok FROM users WHERE customer_number=? AND COALESCE(deleted,0)=0 ORDER BY id", (nr,))]


def _email(d):
    e = (srv.txt(d, "email", 120) or "").strip()
    if e and not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}", e):
        raise srv.ApiError(400, "E-postadressen ser inte rätt ut")
    return e


def _temp_pw():
    import secrets
    return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(12))


def accounts(h, u):
    """GET /api/kampanjorder/kundkonton[?kund=NR] – en kunds inloggningar, eller alla kunder som har inloggning. Bara säljledning/admin."""
    nr = str(h.query.get("kund") or "").strip()
    with srv.db_lock:
        c = srv.db()
        if nr:
            cust = _customer(c, nr)
            h.send_json({"customer": {"customer_number": cust["customer_number"], "name": cust["name"], "city": cust["city"], "active": cust["active"]}, "accounts": _accounts(c, nr)})
            return
        rows = c.execute("SELECT u.customer_number nr, COALESCE(f.name,'') name, COALESCE(f.city,'') city, COUNT(*) n, SUM(CASE WHEN u.active=1 THEN 1 ELSE 0 END) act, "
                         "SUM(CASE WHEN COALESCE(u.email,'')<>'' THEN 1 ELSE 0 END) mails, MAX(COALESCE(u.last_seen,'')) seen FROM users u LEFT JOIN fx_customers f ON f.customer_number=u.customer_number "
                         "WHERE COALESCE(u.customer_number,'')<>'' AND COALESCE(u.deleted,0)=0 GROUP BY u.customer_number ORDER BY name COLLATE NOCASE").fetchall()
    h.send_json({"customers": [{"customer_number": r["nr"], "name": r["name"], "city": r["city"], "accounts": r["n"], "active": r["act"] or 0, "emails": r["mails"] or 0, "last_seen": r["seen"] or ""} for r in rows]})


def account_create(h, u):
    """POST /api/kampanjorder/kundkonto {customer, name} – ny inloggning för kunden. Engångslösenordet visas en gång och måste bytas."""
    d = h.body()
    nr = str(d.get("customer") or "").strip()
    name = srv.txt(d, "name", 80) or ""
    email = _email(d)
    with srv.db_lock:
        c = srv.db()
        cust = _customer(c, nr)
        if not cust["active"]:
            raise srv.ApiError(400, "Kunden är inte aktiv i Fortnox")
        n = c.execute("SELECT COUNT(*) FROM users WHERE customer_number=?", (nr,)).fetchone()[0]
        if n >= 20:
            raise srv.ApiError(400, "Kunden har redan 20 inloggningar")
        username, i = nr, 1
        while c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            i += 1
            username = f"{nr}-{i}"
        pw = _temp_pw()
        c.execute("INSERT INTO users(username, display_name, role, pw_hash, must_change, active, created_at, customer_number, email) VALUES(?,?,?,?,1,1,?,?,?)",
                  (username, name or cust["name"], "user", srv.hash_pw(pw), srv.now(), nr, email))
        c.commit()
        acc = _accounts(c, nr)
    h.send_json({"username": username, "password": pw, "accounts": acc}, 201)


def account_update(h, u, uid):
    """PUT /api/kampanjorder/kundkonto/<id> {reset: true} | {active: false} – nytt engångslösenord eller stäng av/slå på."""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=? AND COALESCE(customer_number,'')<>''", (int(uid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Kundinloggningen finns inte")
        pw = None
        if d.get("reset"):
            pw = _temp_pw()
            c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (srv.hash_pw(pw), r["id"]))
            cleared(r["id"])
        if "active" in d:
            c.execute("UPDATE users SET active=? WHERE id=?", (1 if d.get("active") else 0, r["id"]))
        if "email" in d:
            c.execute("UPDATE users SET email=? WHERE id=?", (_email(d), r["id"]))
        if "name" in d and (srv.txt(d, "name", 80) or "").strip():
            c.execute("UPDATE users SET display_name=? WHERE id=?", (srv.txt(d, "name", 80).strip(), r["id"]))
        if pw or "active" in d:
            c.execute("DELETE FROM sessions WHERE user_id=?", (r["id"],))  # alla pågående inloggningar på kontot avslutas
        c.commit()
        acc = _accounts(c, r["customer_number"])
    h.send_json({"username": r["username"], "password": pw, "accounts": acc})


def my_contact(h, u):
    """PUT /api/kampanjorder/mina-uppgifter {email, mail_ok} – kunden anger sin egen e-post och om den vill ha utskick."""
    if not _own(u):
        raise srv.ApiError(403, "Gäller bara kundinloggningar")
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        if "email" in d:
            c.execute("UPDATE users SET email=? WHERE id=?", (_email(d), u["id"]))
        if "mail_ok" in d:
            c.execute("UPDATE users SET mail_ok=? WHERE id=?", (1 if d.get("mail_ok") else 0, u["id"]))
        c.commit()
        r = c.execute("SELECT email, mail_ok FROM users WHERE id=?", (u["id"],)).fetchone()
    h.send_json({"email": r["email"] or "", "mail_ok": bool(r["mail_ok"])})


def note_values(*sources):
    """NYCKEL=värde ur anteckningen på kund- eller artikelkortet. Anteckningarna har en nyckel per rad (Mattias 2026-12-07);
    kortet ligger sparat som JSON, så radbrytningar står som \\n. Returnerar {NYCKEL: värde} (första träffen gäller)."""
    out = {}
    for src in sources:
        if not src:
            continue
        import signage
        txt = signage.note_text(src)
        for m in re.finditer(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*([^\n\"]*)", txt):
            out.setdefault(m.group(1), m.group(2).strip().rstrip(",").strip())
    return out


def delivery_days(notes):
    """Kundens leveransdagar som veckodagsnummer (0 = måndag). Saknas DELIVERY_DAYS gäller måndag–fredag."""
    raw = (notes or {}).get("DELIVERY_DAYS")
    if not raw:
        return [0, 1, 2, 3, 4], False
    days = sorted({WD_KEY[t] for t in re.split(r"[,;/\s]+", raw.lower()) if t in WD_KEY})
    return (days, True) if days else ([0, 1, 2, 3, 4], False)


def _customer(c, nr):
    cols = {r[1] for r in c.execute("PRAGMA table_info(fx_customers)")}
    r = c.execute("SELECT customer_number, name, city, price_list, active, raw%s FROM fx_customers WHERE customer_number=?" % (", detail" if "detail" in cols else ", NULL"), (nr,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Kunden finns inte")
    notes = note_values(r[6], r[5])
    days, stated = delivery_days(notes)
    return {"customer_number": r[0], "name": r[1], "city": r[2] or "", "price_list": r[3] or "", "active": bool(r[4]),
            "delivery_days": days, "delivery_days_stated": stated, "terminal": notes.get("TERMINAL", ""), "packaging": notes.get("EMBALLAGE", "").strip()}


def packaging_article(c, cust):
    """Emballaget som ska stå först på kundens order (Mattias 2026-12-08): artikeln i EMBALLAGE= på kundkortet. Finns ingen (eller
    är artikeln inte aktiv) används standardemballaget: inställningen default_packaging_article, annars den aktiva artikel som heter
    brun papperspåse. Returnerar (artikelrad, källa) eller (None, "")."""
    def art(nr):
        return c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles WHERE article_number=? AND active=1", (nr,)).fetchone() if nr else None
    a = art(cust.get("packaging"))
    if a:
        return a, "kundkort"
    a = art(str(srv.get_setting("default_packaging_article", "")).strip())
    if a:
        return a, "standard"
    hits = [r for r in c.execute("SELECT article_number, description, unit, sales_price, active FROM fx_articles WHERE active=1")
            if "papperspåse" in (r["description"] or "").casefold()]
    hits.sort(key=lambda r: ("brun" not in (r["description"] or "").casefold(), len(r["description"] or "")))
    return (hits[0], "standard") if hits else (None, "")


def window(monday, days, today):
    """Leveransdagar som går att beställa till på en kampanj (Mattias 2026-12-08): från FREDAGEN FÖRE kampanjveckan till och med
    FREDAGEN I kampanjveckan – alla kundens leveransdagar däremellan, bara framåt i tiden. En fredag går alltså att beställa till
    på två kampanjer: som sista dag på veckans kampanj och som "fredagen före" på nästa veckas."""
    out = []
    for i in range(-3, 5):
        d = monday + timedelta(days=i)
        if d.weekday() in days and d > today:
            out.append(d)
    return out


def _flags(c):
    try:
        import signage
        return signage.article_flags(c)
    except Exception:
        return {}


def margin(rec_incl, net, vat_pct):
    """Butikens marginal i procent (Mattias 2026-12-08): rek. utpris är INKL. moms, så det räknas om till exkl. moms med artikelns
    momssats och jämförs med kampanjpriset exkl. moms. 99 kr inkl. 12 % moms och inköp 33,73 -> (88,39 − 33,73) / 88,39 = 61,8 %.
    Utan känd momssats eller utpris räknas ingen marginal (None) – momsen gissas aldrig."""
    if not rec_incl or net is None or vat_pct is None or rec_incl <= 0:
        return None
    ex = rec_incl / (1 + vat_pct / 100.0)
    return round((ex - net) / ex * 100, 1)


def vat_map(c):
    """Artikel -> momssats i procent. Tas ur Fortnox: artikelkortets fält VAT om det finns, annars momsen på artikelns senaste kundfakturarad."""
    import json
    out = {}
    try:
        for a, v in c.execute("SELECT r.article_number, r.vat FROM fx_cinvoice_rows r JOIN fx_cinvoices i ON i.doc=r.doc "
                              "WHERE r.vat IS NOT NULL AND r.article_number<>'' AND i.cancelled=0 ORDER BY i.invoice_date, r.id"):
            if 0 <= v <= 30:
                out[a] = float(v)
    except Exception:
        pass
    try:
        for a, det in c.execute("SELECT article_number, detail FROM fx_articles WHERE detail LIKE '%\"VAT\"%'"):
            try:
                v = json.loads(det).get("VAT")
                if v not in (None, ""):
                    out[a] = float(str(v).replace(",", "."))
            except (ValueError, TypeError, AttributeError):
                pass
    except Exception:
        pass
    return out


def _rows(c, cust, monday, flags=None):
    """Kampanjraderna för kundens prislista den veckan (bara publicerad kampanj), med pris räknat på servern."""
    r = kampanj._week_camp(c, cust["price_list"], monday) if cust["price_list"] else None
    if not r or r["status"] != "publicerad":
        return None, []
    d = kampanj._camp_dict(c, r, True)
    if flags is None:
        flags = _flags(c)
    if "\0vat" not in flags:   # momssatser hämtas en gång per fråga
        flags["\0vat"] = vat_map(c)
    vat = flags["\0vat"]
    out = []
    for x in d["rows"]:
        if not x["active"] or x["net"] is None:
            continue
        f = flags.get(x["article"]) or {}
        out.append({"article": x["article"], "name": x["name"], "unit": x["unit"], "price": x["price"], "discount_pct": x["discount_pct"], "net": x["net"],
                    "rec_price": x["rec_price"], "min_order": x["min_order"], "pack": f.get("pack") or x["per_back"], "vip": bool(f.get("vip")), "message": x["message"],
                    "vat": vat.get(x["article"]), "margin_pct": margin(x["rec_price"], x["net"], vat.get(x["article"]))})
    return r["id"], out


def _order_dict(c, o, rows=True):
    d = {k: o[k] for k in ("id", "customer_number", "customer_name", "price_list", "week_monday", "delivery_date", "our_ref", "your_ref", "message", "status", "total", "mail_at", "mail_error", "created_at")}
    d["status_sv"] = STATUS.get(o["status"], o["status"])
    if rows:
        d["rows"] = [dict(r) for r in c.execute("SELECT article_number, description, unit, qty, list_price, discount_pct, price, COALESCE(is_packaging,0) is_packaging FROM camp_order_rows WHERE order_id=? ORDER BY id", (o["id"],))]
        d["packaging_sum"] = round(sum(r["qty"] * (r["price"] or 0) for r in d["rows"] if r["is_packaging"]), 2)
    return d


def first_open(today):
    """Måndagen i den tidigaste kampanjvecka som fortfarande går att beställa till: veckan som morgondagen ligger i (öppen t.o.m. fredag)."""
    t = today + timedelta(days=1)
    return min(kampanj.camp_week(t), t - timedelta(days=t.weekday()))


def _monday(q, today, own=None):
    first = first_open(today)
    mon = kampanj._yw(q, first)
    if own:  # en kund ser aldrig veckor bakåt i tiden (Mattias 2026-12-07) och högst åtta veckor framåt
        mon = min(max(mon, first), first + timedelta(weeks=8))
    return mon


UPCOMING_WEEKS = 9  # innevarande kampanjvecka och åtta framåt – samma gräns som en kund får bläddra


def weeks(c, cust, today, flags=None, also=None):
    """Alla kommande kampanjer för kundens prislista, en tabell per kampanjvecka, så att hela beställningen kan fyllas i på en gång.
    Varje kampanj går att beställa till alla kundens leveransdagar från fredagen före till och med fredagen i veckan (se window).
    Bara publicerade kampanjer. `also` är en uttryckligen vald vecka som alltid tas med (så att personalen kan se lagda ordrar)."""
    flags = _flags(c) if flags is None else flags
    first, nr, out = first_open(today), cust["customer_number"], []
    mons = [first + timedelta(weeks=i) for i in range(UPCOMING_WEEKS)]
    if also and also not in mons:
        mons.append(also)
    for mon in sorted(mons):
        camp_id, rows = _rows(c, cust, mon, flags)
        days = window(mon, cust["delivery_days"], today)
        orders = [_order_dict(c, o) for o in c.execute("SELECT * FROM camp_orders WHERE customer_number=? AND week_monday=? ORDER BY delivery_date, id", (nr, mon.isoformat()))]
        if mon != also and not (rows and days) and not (orders and mon >= first):
            continue
        y, w, _ = mon.isocalendar()
        out.append({"key": "%d-%02d" % (y, w), "week": w, "year": y, "monday": mon.isoformat(), "from": (mon - timedelta(days=3)).isoformat(), "to": (mon + timedelta(days=4)).isoformat(),
                    "camp_id": camp_id, "rows": rows, "days": [{"date": d.isoformat(), "wd": WD[d.weekday()]} for d in days], "orders": orders,
                    "suggestions": suggestions(c, nr, rows, today) if rows else []})
    return out


def customers(h, u):
    """GET /api/kampanjorder/kunder?q= – aktiva kunder att beställa åt. Inga kontaktuppgifter lämnas ut."""
    words = (h.query.get("q") or "").lower().split()
    with srv.db_lock:
        rows = srv.db().execute("SELECT customer_number, name, city, price_list FROM fx_customers WHERE active=1 ORDER BY name COLLATE NOCASE").fetchall()
    out = [{"customer_number": r[0], "name": r[1], "city": r[2] or "", "price_list": r[3] or ""} for r in rows
           if all(w in f"{r[1]} {r[0]} {r[2] or ''}".lower() for w in words)]
    h.send_json({"customers": out[:40], "more": max(0, len(out) - 40)})


def basis(h, u):
    """GET /api/kampanjorder/underlag?kund=NR&vecka=2026-51 – kund, leveransdagar, kampanjrader och redan lagda ordrar."""
    today = date.today()
    own = _own(u)
    nr = own or str(h.query.get("kund") or "").strip()  # en kund ser alltid bara sin egen kund, vad adressen än säger
    with srv.db_lock:
        c = srv.db()
        cust = _customer(c, nr)
        mon = _monday(h.query.get("vecka"), today, own)
        flags = _flags(c)
        camp_id, rows = _rows(c, cust, mon, flags)
        explicit = bool((h.query.get("vecka") or "").strip())
        wks = weeks(c, cust, today, flags, mon if explicit else None)
        if not rows and wks and not explicit:  # ingen vecka vald och ingen kampanj just nu: närmaste vecka som har en
            firsts = [w["monday"] for w in wks if w["rows"]]
            if firsts:
                mon = date.fromisoformat(min(firsts))
                camp_id, rows = _rows(c, cust, mon, flags)
        days = window(mon, cust["delivery_days"], today)
        sugg = suggestions(c, nr, rows, today)
        orders = [_order_dict(c, o) for o in c.execute("SELECT * FROM camp_orders WHERE customer_number=? AND week_monday=? ORDER BY delivery_date, id", (nr, mon.isoformat()))]
        can_acc = not own and any(srv.can(u, p) for p in ADMIN)  # inloggningarna sköts på en egen sida som bara säljledning/admin når
        mine = c.execute("SELECT email, mail_ok FROM users WHERE id=?", (u["id"],)).fetchone() if own else None
        try:   # överskott som kunden får se – beställs via direktordern (overskott.py)
            import overskott, direktorder
            offers = overskott.for_customer(c, cust, direktorder.Pricer(c, cust["price_list"]), today, own=bool(own))
        except Exception:
            offers = []
    y, w, _ = mon.isocalendar()
    h.send_json({"customer": cust, "week": {"monday": mon.isoformat(), "year": y, "week": w, "key": "%d-%02d" % (y, w),
                                             "prev": "" if own and mon <= first_open(today) else "%d-%02d" % (mon - timedelta(days=7)).isocalendar()[:2], "next": "%d-%02d" % (mon + timedelta(days=7)).isocalendar()[:2]},
                 "camp_id": camp_id, "rows": rows, "days": [{"date": d.isoformat(), "wd": WD[d.weekday()]} for d in days],
                 "orders": orders, "mail_to": "" if own else srv.get_setting("ko_order_email", DEFAULT_MAIL), "today": today.isoformat(),
                 "customer_mode": bool(own), "can_accounts": can_acc, "can_remove": bool(not own and srv.can(u, "manage_users") and test_mode()), "weeks": wks, "me": u["display_name"] or u["username"], "suggestions": sugg, "offers": offers,
                 "my_contact": {"email": mine["email"] or "", "mail_ok": bool(mine["mail_ok"])} if mine else None})


def suggestions(c, nr, rows, today, limit=3):
    """Merförsäljning på beställningssidan (Mattias 2026-12-07: "vill du köpa en back enrisrökt falukorv också?").
    Förslagen räknas fram ur kundens egen orderhistorik i Fortnox – ingen AI gissar, och priset är alltid kampanjpriset på raden.
    Bara varor på veckans kampanj föreslås (det är dem som går att beställa här):
      1. varor kunden har köpt de senaste 180 dagarna – flest ordrar först ("ni brukar köpa"),
      2. därefter varor kunden inte har köpt på ett år ("nyhet för er"), viktiga varor (VIP) först.
    Föreslaget antal är en back (PACK_SIZE), annars minsta order, annars 1. Sidan visar bara förslag på det som inte redan ligger i ordern."""
    if not rows:
        return []
    arts = [r["article"] for r in rows]
    lo180, lo365 = (today - timedelta(days=180)).isoformat(), (today - timedelta(days=365)).isoformat()
    n180, n365 = {}, {}
    try:
        for a, d, n in c.execute("SELECT r.article_number, COALESCE(NULLIF(o.delivery_date,''), o.order_date) d, COUNT(DISTINCT o.doc) FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc "
                                 "WHERE o.customer_number=? AND o.cancelled=0 AND COALESCE(r.ordered,0)>0 AND r.article_number IN (%s) GROUP BY r.article_number, o.doc" % ",".join("?" * len(arts)), [nr] + arts):
            if d and d >= lo365:
                n365[a] = n365.get(a, 0) + 1
                if d >= lo180:
                    n180[a] = n180.get(a, 0) + 1
    except Exception:
        return []
    out = []
    for r in sorted((x for x in rows if n180.get(x["article"])), key=lambda x: -n180[x["article"]]):
        out.append((r, "usual", f"Ni har beställt den {n180[r['article']]} gång{'er' if n180[r['article']] != 1 else ''} det senaste halvåret"))
    for r in sorted((x for x in rows if not n365.get(x["article"])), key=lambda x: (not x["vip"], -(x["discount_pct"] or 0))):
        out.append((r, "new", "Nyhet för er – ni har inte beställt den det senaste året"))
    res = []
    for r, kind, why in out:
        crate = bool(r["pack"]) and (r["unit"] or "").strip().lower() not in ("kg", "kilo")
        qty = r["pack"] if crate else (r["min_order"] or 1)
        if r["min_order"] and qty < r["min_order"]:
            qty = r["min_order"]
        res.append({"article": r["article"], "name": r["name"], "unit": r["unit"], "qty": qty, "crate": crate, "net": r["net"], "kind": kind, "why": why})
    return res[:12]


def history(h, u):
    """GET /api/kampanjorder/historik?kund=NR&sida=1[&kampanj=1][&q=falukorv] – kundens orderhistorik ur Fortnox (Portalens kopia, bara läsning).
    Mattias 2026-12-07: kunden ska kunna se sin orderhistorik. En kundinloggning ser alltid bara sin egen kund.
    Lämnar bara ut det kunden redan har på sin order: nummer, datum, er referens, rader och läge – inga interna anteckningar.
    Varuvärdet följer systemets regel: exkl. moms och utan emballage/frakt (signage.doc_values)."""
    own = _own(u)
    nr = own or str(h.query.get("kund") or "").strip()
    try:
        page = max(1, int(h.query.get("sida") or 1))
    except ValueError:
        page = 1
    per = 25
    only_camp = str(h.query.get("kampanj") or "") == "1"
    with srv.db_lock:
        c = srv.db()
        cust = _customer(c, nr)
        ocols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
        rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
        marks = _korder(c)   # raden KORDER märker en kampanjorder (Mattias 2026-12-07)
        camp_docs = {r[0] for r in c.execute("SELECT DISTINCT r.doc FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.customer_number=? AND r.article_number IN (%s)"
                                             % ",".join("?" * len(marks)), [nr] + sorted(marks))} if marks else set()
        n_all = c.execute("SELECT COUNT(*) FROM fx_orders WHERE customer_number=?", (nr,)).fetchone()[0]
        # Sök på produkt (Mattias 2026-12-08): alla ord ska finnas i samma orderrad (artikelnummer eller benämning), eller i ordernumret
        words = [w for w in str(h.query.get("q") or "")[:60].casefold().split() if w][:6]
        allowed = set(camp_docs) if only_camp else None
        hit_rows, prod = set(), {}
        if words:
            qdocs = set()
            dq = "COALESCE(r.delivered,0)" if "delivered" in rcols else "0"
            pr = "r.price" if "price" in rcols else "NULL"
            for r in c.execute("SELECT r.id, r.doc, r.article_number a, r.description t, r.unit u, COALESCE(r.ordered,0) q, %s dq, %s price, o.cancelled x, "
                               "COALESCE(NULLIF(o.delivery_date,''), o.order_date) d FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.customer_number=? ORDER BY d, r.id" % (dq, pr), (nr,)):
                if r["a"] in marks:
                    continue
                txt = f"{r['a'] or ''} {r['t'] or ''}".casefold()
                if all(w in txt for w in words):
                    qdocs.add(r["doc"])
                    hit_rows.add(r["id"])
                    if not r["x"] and (not only_camp or r["doc"] in camp_docs):   # sammanställning per vara: makulerade order räknas inte
                        x = prod.setdefault(r["a"] or r["t"], {"article": r["a"] or "", "name": r["t"] or "", "unit": r["u"] or "", "docs": set(), "qty": 0.0, "last": "", "last_price": None, "first": r["d"] or ""})
                        x["docs"].add(r["doc"])
                        x["qty"] += r["dq"] or r["q"] or 0
                        if (r["d"] or "") >= x["last"]:
                            x["last"], x["last_price"], x["name"] = r["d"] or "", r["price"], r["t"] or x["name"]
            if len(words) == 1:
                qdocs |= {r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE customer_number=? AND doc=?", (nr, words[0]))}
            allowed = qdocs if allowed is None else allowed & qdocs
        total = n_all if allowed is None else len(allowed)
        flt = "" if allowed is None else (" AND doc IN (%s)" % ",".join("?" * len(allowed))) if allowed else " AND 0"
        fargs = sorted(allowed or ())
        yref = "json_extract(raw,'$.YourReference')" if "raw" in ocols else "''"
        sel = ("SELECT doc, order_date, delivery_date, cancelled, %s nc, %s rf, %s inv, %s oref, %s yref FROM fx_orders WHERE customer_number=?" + flt +
               " ORDER BY COALESCE(NULLIF(delivery_date,''), order_date) DESC, doc DESC LIMIT ? OFFSET ?") % (
            "not_completed" if "not_completed" in ocols else "1", "rows_fetched" if "rows_fetched" in ocols else "0",
            "COALESCE(invoice_ref,'')" if "invoice_ref" in ocols else "''", "COALESCE(our_ref,'')" if "our_ref" in ocols else "''", yref)
        try:
            rows = c.execute(sel, [nr] + fargs + [per, (page - 1) * per]).fetchall()
        except Exception:  # trasig JSON i någon order: hämta utan er referens
            rows = c.execute(sel.replace(yref, "''"), [nr] + fargs + [per, (page - 1) * per]).fetchall()
        docs = [r["doc"] for r in rows]
        try:
            import signage
            vals = signage.doc_values(c, docs)
        except Exception:
            vals = {}
        lines = {}
        if docs:
            price = "price" if "price" in rcols else "NULL"
            for r in c.execute("SELECT id, doc, article_number a, description t, unit, COALESCE(ordered,0) q, %s dq, %s price FROM fx_order_rows WHERE doc IN (%s) ORDER BY id"
                               % ("COALESCE(delivered,0)" if "delivered" in rcols else "0", price, ",".join("?" * len(docs))), docs):
                if r["a"] in marks:   # KORDER är vår egen märkning – visas som etiketten Kampanj, inte som en orderrad
                    continue
                ln = {"article": r["a"], "name": r["t"] or "", "unit": r["unit"] or "", "ordered": r["q"], "delivered": r["dq"], "price": r["price"]}
                if words:
                    ln["hit"] = r["id"] in hit_rows
                lines.setdefault(r["doc"], []).append(ln)
    out = []
    for r in rows:
        if r["cancelled"]:
            st = "Makulerad"
        elif r["inv"] not in ("", "0"):
            st = "Fakturerad"
        elif r["rf"] and not r["nc"]:
            st = "Klar för fakturering"
        else:
            st = "Produktionsplanerad"   # Mattias 2026-12-08 (hette "Under arbete")
        out.append({"doc": r["doc"], "order_date": r["order_date"] or "", "delivery_date": r["delivery_date"] or "", "status": st, "your_ref": r["yref"] or "",
                    "our_ref": r["oref"] or "", "campaign": r["doc"] in camp_docs,
                    "value": None if r["cancelled"] else round(vals.get(r["doc"]) or 0, 2), "rows": lines.get(r["doc"], [])})
    h.send_json({"customer": {"customer_number": cust["customer_number"], "name": cust["name"]}, "orders": out, "page": page, "pages": max(1, -(-total // per)), "total": total,
                 "all": n_all, "campaign_orders": len(camp_docs), "only_campaign": only_camp, "q": " ".join(words),
                 "products": [{"article": x["article"], "name": x["name"], "unit": x["unit"], "orders": len(x["docs"]), "qty": round(x["qty"], 2), "first": x["first"], "last": x["last"], "last_price": x["last_price"]}
                              for x in sorted(prod.values(), key=lambda x: (-len(x["docs"]), x["name"]))[:6]], "products_more": max(0, len(prod) - 6)})


def _f(v):
    try:
        return round(float(v), 2) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _korder(c):
    try:
        import insikter
        return set(insikter._mark_articles(c, "korder", "korder"))
    except Exception:
        return {"KORDER"}


SLIP_DEFAULTS = {"name": "Petterssons Charkuteri i Boden AB", "org": "556508-1428", "address": "Gjutvägen 2", "zip_city": "96138 Boden",
                 "phone": "0921-56086", "email": "info@petterssonschark.se", "order_email": "order@petterssonschark.se", "cert": "Certifierad IP LIVSMEDEL"}


def slip(h, u, doc):
    """GET /api/kampanjorder/foljesedel/<ordernr> – underlag till Portalens egen följesedel med pris (Mattias 2026-12-07).
    Uppställd som Fortnox-mallen "Följesedel med pris" (exempel: följesedel 15482): leverantör, mottagare, referenser, total vikt,
    leveransdatum, leveransform och raderna Produktnr · Produktbeskrivning · Enhet · Levererat · Pris.
    Allt hämtas ur Portalens kopia av ordern – inget anrop till Fortnox, så utskriften fungerar även när Fortnox är nere.
    En kund når bara sina egna order. Raden KORDER (vår egen kampanjmärkning) skrivs inte ut."""
    import kpi
    own = _own(u)
    doc = str(doc)
    with srv.db_lock:
        c = srv.db()
        ocols = {r[1] for r in c.execute("PRAGMA table_info(fx_orders)")}
        o = c.execute("SELECT doc, customer_number, customer_name, order_date, delivery_date, cancelled, %s nc, %s rf, %s oref, %s raw FROM fx_orders WHERE doc=?" % (
            "not_completed" if "not_completed" in ocols else "1", "rows_fetched" if "rows_fetched" in ocols else "0",
            "COALESCE(our_ref,'')" if "our_ref" in ocols else "''", "raw" if "raw" in ocols else "NULL"), (doc,)).fetchone()
        if not o or (own and o["customer_number"] != own):
            raise srv.ApiError(404, "Ordern finns inte")
        try:
            raw = json.loads(o["raw"] or "{}") or {}
        except ValueError:
            raw = {}
        marks = _korder(c)
        rcols = {r[1] for r in c.execute("PRAGMA table_info(fx_order_rows)")}
        rows = c.execute("SELECT article_number a, description t, unit, COALESCE(ordered,0) q, %s dq, %s price FROM fx_order_rows WHERE doc=? ORDER BY id"
                         % ("COALESCE(delivered,0)" if "delivered" in rcols else "0", "price" if "price" in rcols else "NULL"), (doc,)).fetchall()
        wts = kpi._weights(c)
        wod_code = str(raw.get("WayOfDelivery") or "").strip()
        try:
            w = c.execute("SELECT description FROM fx_wayofdelivery WHERE code=?", (wod_code,)).fetchone() if wod_code else None
        except Exception:
            w = None
        cust = c.execute("SELECT name, delivery_address, delivery_zip, delivery_city, address, zip, city FROM fx_customers WHERE customer_number=?", (o["customer_number"],)).fetchone()
        sup = {k: srv.get_setting("slip_" + k, v) for k, v in SLIP_DEFAULTS.items()}
    done = bool(o["rf"]) and not o["nc"]   # klar för fakturering: då är levererat antal det som faktiskt packats
    try:   # emballage, frakt m.m. enligt systemets regler – summeras för sig, aldrig i varuvärdet
        import insikter
        rules = insikter.get_rules()
        exc = insikter.excluder(rules)
        words = [x.lower() for x in rules.get("exclude_words", insikter.DEFAULT_RULES["exclude_words"]) if x]
    except Exception:
        exc, words = (lambda a: False), ["emballage"]
    out, msgs, kg, no_w, goods, pack, campaign = [], [], 0.0, 0, 0.0, 0.0, False
    for r in rows:
        if r["a"] in marks:
            campaign = True
            continue
        qty = r["dq"] if done else r["q"]
        unit = (r["unit"] or "").strip()
        price = r["price"]
        if not (r["q"] or r["dq"]) and not price:   # textrad på ordern (t.ex. "… har exp. din order idag!") – skrivs som meddelande
            if (r["t"] or "").strip():
                msgs.append((r["t"] or "").strip())
            continue
        emb = bool(r["a"]) and (exc(r["a"]) or any(x in (r["t"] or "").lower() for x in words) or unit.lower() == "emb")
        total = round((qty or 0) * (price or 0), 2)
        if emb:
            pack += total
        else:
            goods += total
            if unit.lower() in ("kg", "kilo"):
                kg += qty or 0
            elif r["a"] in wts:
                kg += (qty or 0) * wts[r["a"]]
            elif qty and (price or 0) > 0:
                no_w += 1
        # Bara det levererade antalet lämnas ut när ordern är klar – beställt antal skrivs aldrig på följesedeln (Mattias 2026-12-07: ibland överlevererar vi)
        out.append({"article": r["a"] or "", "name": r["t"] or "", "unit": unit, "qty": qty, "price": price, "total": total, "packaging": emb})
    g = lambda *ks: next((str(raw.get(k)).strip() for k in ks if raw.get(k) not in (None, "")), "")
    # Mottagare (Mattias 2026-12-07): bara leveransadressen – postadressen skrivs inte ut. Namnet är leveransadressens namn,
    # annars kundens namn. Saknar ordern leveransadress används kundkortets leveransadress; först om ingen sådan finns alls
    # används postadressen, så att följesedeln aldrig blir utan adress.
    name = g("DeliveryName") or g("CustomerName") or o["customer_name"] or (cust["name"] if cust else "")
    if g("DeliveryAddress1") or g("DeliveryZipCode") or g("DeliveryCity"):
        lines = [g("DeliveryAddress1"), g("DeliveryAddress2"), " ".join(x for x in (g("DeliveryZipCode"), g("DeliveryCity")) if x)]
    elif cust and (cust["delivery_address"] or cust["delivery_zip"] or cust["delivery_city"]):
        lines = [cust["delivery_address"] or "", " ".join(x for x in (cust["delivery_zip"] or "", cust["delivery_city"] or "") if x)]
    else:
        lines = [g("Address1"), g("Address2"), " ".join(x for x in (g("ZipCode"), g("City")) if x)] if (g("Address1") or g("City")) else (
            [cust["address"] or "", " ".join(x for x in (cust["zip"] or "", cust["city"] or "") if x)] if cust else [])
    recv = [name] + [x for x in lines if x and x.strip().lower() != name.strip().lower()]
    h.send_json({"doc": o["doc"], "cancelled": bool(o["cancelled"]), "done": done, "supplier": sup, "receiver": recv, "customer_number": o["customer_number"],
                 "order_date": o["order_date"] or "", "campaign": campaign, "messages": msgs, "goods": round(goods, 2), "packaging": round(pack, 2), "sum": round(goods + pack, 2),
                 "items": sum(1 for x in out if not x["packaging"]),
                 # Moms och summa inkl. moms tas rakt ur Fortnox-ordern (Mattias 2026-12-07: ibland säljer vi till privatperson) – inga momssatser räknas här
                 "fx_net": _f(raw.get("Net")), "fx_vat": _f(raw.get("TotalVAT")), "fx_total": _f(raw.get("Total")), "vat_included": raw.get("VATIncluded") in (True, 1, "true"),
                 "our_ref": o["oref"] or g("OurReference"), "your_ref": g("YourReference"), "delivery_date": o["delivery_date"] or "",
                 "terms": g("TermsOfDelivery"), "way": (w["description"] if w and w["description"] else wod_code),
                 "kg": round(kg, 2), "no_weight": no_w, "rows": out})


def _mail_text(orders):
    L = []
    for o in orders:
        L += [f"KAMPANJORDER från Portalen – nr P{o['id']}", f"Kund: {o['customer_number']} {o['customer_name']}", f"Prislista: {o['price_list']}",
              f"Leveransdag: {o['delivery_date']}", f"Vår referens: {o['our_ref']}", f"Er referens: {o['your_ref'] or '–'}", f"Meddelande: {o['message'] or '–'}", "",
              "Art.nr\tBenämning\tAntal\tEnhet\tPris (kampanj, exkl. moms)\tRabatt"]
        L += [f"{r['article_number']}\t{r['description']}\t{_n(r['qty'])}\t{r['unit']}\t{_n(r['price'], 2)}\t" + ("emballage" if r.get("is_packaging") else f"{_n(r['discount_pct'])} %") for r in o["rows"]]
        L += [f"KORDER\tKampanjmärkning\t1", "", f"Summa varor exkl. moms (utan emballage): {_n(o['total'], 2)} kr", "", "-" * 50, ""]
    L += ["Ordern är sparad i Portalen men INTE inlagd i Fortnox. Lägg in den i Fortnox med priserna ovan och raden KORDER.",
          "En order per leveransdag."]
    return "\n".join(L)


def _n(v, dec=None):
    if v is None:
        return ""
    s = (f"{v:.{dec}f}" if dec is not None else (f"{v:.3f}".rstrip("0").rstrip(".")))
    return s.replace(".", ",")


def _send(orders):
    """Mejl till orderkontoret. Misslyckas det ligger ordern kvar i Portalen och felet visas – ingenting tappas."""
    to = srv.get_setting("ko_order_email", DEFAULT_MAIL)
    try:
        import salj
        o0 = orders[0]
        err = salj.send_mail([("Order", to)], f"Kampanjorder {o0['customer_name']} – leverans {', '.join(o['delivery_date'] for o in orders)}", _mail_text(orders))
    except Exception as e:
        err = f"Kunde inte skicka: {e.__class__.__name__}"
    with srv.db_lock:   # mejlet ovan skickas utan databaslåset (granskningen F9)
        c = srv.db()
        for o in orders:
            c.execute("UPDATE camp_orders SET mail_at=?, mail_error=? WHERE id=?", (None if err else srv.now(), err or "", o["id"]))
            o["mail_at"], o["mail_error"] = (None if err else srv.now()), err or ""
        c.commit()
    return err


def create(h, u):
    """POST /api/kampanjorder {customer, week, token, your_ref, message, qty: {"2026-12-14": {"1007": 24}}} – en order per leveransdag."""
    d = h.body()
    if not isinstance(d, dict) or not isinstance(d.get("qty"), dict):
        raise srv.ApiError(400, "Ogiltig beställning")
    token = re.sub(r"[^A-Za-z0-9\-]", "", str(d.get("token") or ""))[:40]
    if len(token) < 8:
        raise srv.ApiError(400, "Beställningen saknar kontrollnyckel – ladda om sidan")
    your_ref, message = srv.txt(d, "your_ref", 50) or "", srv.txt(d, "message", 500) or ""
    today = date.today()
    with srv.db_lock:
        c = srv.db()
        done = c.execute("SELECT * FROM camp_orders WHERE token=? ORDER BY delivery_date", (token,)).fetchall()
        own = _own(u)
        if done and own and any(o["customer_number"] != own for o in done):   # en kund får aldrig se en annan kunds order (granskningen)
            raise srv.ApiError(400, "Ordern saknar kontrollnyckel – ladda om sidan")
        if done:  # samma beställning skickad två gånger (dubbelklick, dålig uppkoppling): svara med det som redan sparats
            h.send_json({"orders": [_order_dict(c, o) for o in done], "duplicate": True, "mail_to": srv.get_setting("ko_order_email", DEFAULT_MAIL)})
            return
        cust = _customer(c, own or str(d.get("customer") or "").strip())
        if not cust["active"]:
            raise srv.ApiError(400, "Kunden är inte aktiv i Fortnox")
        mon = _monday(d.get("week"), today, own)
        camp_id, rows = _rows(c, cust, mon)
        if not rows:
            raise srv.ApiError(400, "Det finns ingen aktiv kampanj för kundens prislista den veckan")
        ok_days = {x.isoformat() for x in window(mon, cust["delivery_days"], today)}
        by_art = {r["article"]: r for r in rows}
        plan = []
        for day in sorted(d["qty"]):
            arts = d["qty"][day]
            if not isinstance(arts, dict):
                raise srv.ApiError(400, "Ogiltig beställning")
            lines = []
            for art, q in arts.items():
                if q in (None, "", 0, "0"):
                    continue
                try:
                    q = float(str(q).replace(",", ".").replace(" ", ""))
                except ValueError:
                    raise srv.ApiError(400, f"Antal för {art} måste vara en siffra")
                if q != q or q <= 0 or q > 100000:
                    raise srv.ApiError(400, f"Antal för {art} måste vara större än 0")
                r = by_art.get(str(art))
                if not r:
                    raise srv.ApiError(400, f"Artikel {art} ligger inte på veckans kampanj för prislistan {cust['price_list']}")
                if r["min_order"] and q < r["min_order"]:
                    raise srv.ApiError(400, f"{r['name']}: minsta beställning är {_n(r['min_order'])} {r['unit']}")
                lines.append((r, q))
            if not lines:
                continue
            if day not in ok_days:
                raise srv.ApiError(400, f"{day} går inte att beställa till: dagen ligger utanför kampanjveckan, har passerat eller är inte en av kundens leveransdagar")
            plan.append((day, lines))
        if not plan:
            raise srv.ApiError(400, "Fyll i antal på minst en rad")
        our_ref = "B2B" if own else (u["display_name"] or u["username"] or "")[:50]  # som gamla portalen: B2B när kunden själv beställer
        if own and not your_ref:
            your_ref = (u["display_name"] or "")[:50]
        ids = []
        pk, _src = packaging_article(c, cust)   # kundens emballage läggs alltid först på ordern; det räknas aldrig in i ordervärdet
        if pk:
            import direktorder
            pk_price = direktorder.Pricer(c, cust["price_list"]).price(pk["article_number"], 1, pk["sales_price"])[0] or 0.0
        for day, lines in plan:
            total = round(sum(q * r["net"] for r, q in lines), 2)
            oid = c.execute("INSERT INTO camp_orders(token, customer_number, customer_name, price_list, camp_id, week_monday, delivery_date, our_ref, your_ref, message, status, total, created_at, created_by) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (token, cust["customer_number"], cust["name"], cust["price_list"], camp_id, mon.isoformat(), day, our_ref, your_ref, message,
                                                                "sparad", total, srv.now(), u["id"])).lastrowid
            if pk:   # antal = antal backar orderns varor fyller (antal / antal i back, uppåt), minst 1
                import math
                crates = sum(math.ceil(q / r["pack"]) for r, q in lines if r.get("pack") and not re.fullmatch(r"(?i)kg|kilo", r["unit"] or ""))
                c.execute("INSERT INTO camp_order_rows(order_id, article_number, description, unit, qty, list_price, discount_pct, price, is_packaging) VALUES(?,?,?,?,?,?,0,?,1)",
                          (oid, pk["article_number"], pk["description"] or "", pk["unit"] or "st", max(1, crates), pk_price, pk_price))
            for r, q in lines:
                c.execute("INSERT INTO camp_order_rows(order_id, article_number, description, unit, qty, list_price, discount_pct, price) VALUES(?,?,?,?,?,?,?,?)",
                          (oid, r["article"], r["name"], r["unit"], q, r["price"], r["discount_pct"], r["net"]))
            ids.append(oid)
        c.commit()
        orders = [_order_dict(c, c.execute("SELECT * FROM camp_orders WHERE id=?", (i,)).fetchone()) for i in ids]
    err = _send(orders)
    h.send_json({"orders": orders, "mail_error": err or "", "mail_to": srv.get_setting("ko_order_email", DEFAULT_MAIL)}, 201)


def listing(h, u):
    """GET /api/kampanjorder?vecka=2026-51 – alla kampanjordrar i Portalen för veckan (alla veckor om vecka saknas, senaste 200)."""
    wk = h.query.get("vecka")
    with srv.db_lock:
        c = srv.db()
        if wk:
            rows = c.execute("SELECT * FROM camp_orders WHERE week_monday=? ORDER BY delivery_date, id", (kampanj._yw(wk, date.today()).isoformat(),)).fetchall()
        else:
            rows = c.execute("SELECT * FROM camp_orders ORDER BY id DESC LIMIT 200").fetchall()
        h.send_json({"orders": [_order_dict(c, o) for o in rows]})


def cancel(h, u, oid):
    """DELETE /api/kampanjorder/<id> – makulerar ordern i Portalen (raderas aldrig). Den som lade ordern eller en säljledare."""
    with srv.db_lock:
        c = srv.db()
        o = c.execute("SELECT * FROM camp_orders WHERE id=?", (int(oid),)).fetchone()
        if not o:
            raise srv.ApiError(404, "Ordern finns inte")
        own = _own(u)
        if own and o["customer_number"] != own:
            raise srv.ApiError(404, "Ordern finns inte")
        if not own and o["created_by"] != u["id"] and not any(srv.can(u, p) for p in ADMIN):
            raise srv.ApiError(403, "Bara den som lade ordern eller en säljledare kan makulera den")
        if o["status"] == "makulerad":
            raise srv.ApiError(409, "Ordern är redan makulerad")
        c.execute("UPDATE camp_orders SET status='makulerad', cancelled_at=?, cancelled_by=? WHERE id=?", (srv.now(), u["id"], o["id"]))
        c.commit()
        od = _order_dict(c, c.execute("SELECT * FROM camp_orders WHERE id=?", (o["id"],)).fetchone())
        to = srv.get_setting("ko_order_email", DEFAULT_MAIL)
    try:  # mejlet skickas utanför databaslåset: en långsam e-postserver får inte frysa Portalen (granskningen F9)
        import salj
        err = salj.send_mail([("Order", to)], f"MAKULERAD kampanjorder P{od['id']} – {od['customer_name']}, leverans {od['delivery_date']}",
                             f"Kampanjorder P{od['id']} för {od['customer_number']} {od['customer_name']} med leveransdag {od['delivery_date']} är makulerad i Portalen av "
                             f"{u['display_name'] or u['username']}.\n\nÄr den redan inlagd i Fortnox ska den makuleras där också.")
    except Exception as e:
        err = f"Kunde inte skicka: {e.__class__.__name__}"
    h.send_json({"order": od, "mail_error": err or ""})


def resend(h, u, oid):
    """POST /api/kampanjorder/<id>/mejl – skickar ordermejlet igen (t.ex. när e-posten inte var uppsatt första gången)."""
    with srv.db_lock:
        c = srv.db()
        o = c.execute("SELECT * FROM camp_orders WHERE id=? AND status='sparad'", (int(oid),)).fetchone()
        if not o:
            raise srv.ApiError(404, "Ordern finns inte eller är makulerad")
        od = _order_dict(c, o)
    err = _send([od])
    h.send_json({"order": od, "mail_error": err or ""})


def _test_scope(c, before):
    q, args = "SELECT * FROM camp_orders", []
    if before:
        q, args = q + " WHERE COALESCE(created_at,'')<>'' AND created_at < ?", [before]
    return c.execute(q + " ORDER BY id", args).fetchall()


def _before(v):
    """'2026-12-15' eller '2026-12-15 08:00' -> jämförelsesträng mot created_at (order lagda FÖRE den tiden). Tomt = alla."""
    v = str(v or "").strip().replace("T", " ")
    if not v:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?", v):
        raise srv.ApiError(400, "Datumet ska skrivas ÅÅÅÅ-MM-DD (och ev. klockslag TT:MM)")
    return v


def test_mode():
    """Testläge (på tills ni går i drift): bara då får administratören ta bort kampanjorder ur Portalen. Inställningen ko_test_mode."""
    return srv.get_setting("ko_test_mode", "1") != "0"


def _archive_delete(c, o, who):
    import json
    od = _order_dict(c, o)
    c.execute("INSERT INTO camp_orders_removed(removed_at, removed_by, order_id, customer_number, created_at, data) VALUES(?,?,?,?,?,?)",
              (srv.now(), who, o["id"], o["customer_number"], o["created_at"], json.dumps({**od, "token": o["token"], "camp_id": o["camp_id"]}, ensure_ascii=False)))
    c.execute("DELETE FROM camp_order_rows WHERE order_id=?", (o["id"],))
    c.execute("DELETE FROM camp_orders WHERE id=?", (o["id"],))


def test_order_remove(h, u, oid):
    """POST /api/kampanjorder/<id>/tabort – ta bort EN testorder (Mattias 2026-12-08). Bara administratör och bara i testläge.
    Ordern sparas hel i arkivet först. Inget mejl skickas och ingenting ändras i Fortnox."""
    if not test_mode():
        raise srv.ApiError(403, "Testläget är avstängt – order kan inte tas bort, bara makuleras")
    who = u["display_name"] or u["username"]
    with srv.db_lock:
        c = srv.db()
        o = c.execute("SELECT * FROM camp_orders WHERE id=?", (int(oid),)).fetchone()
        if not o:
            raise srv.ApiError(404, "Ordern finns inte")
        _archive_delete(c, o, who)
        c.commit()
    print(f"Kampanjorder: testorder P{oid} borttagen av {who}")
    h.send_json({"removed": int(oid)})


def test_mode_set(h, u):
    """PUT /api/kampanjorder/testlage {on: true|false} – slå av testläget när ni går i drift (då går order inte längre att ta bort)."""
    on = bool(h.body().get("on"))
    with srv.db_lock:
        c = srv.db()
        c.execute("INSERT INTO settings(key, value) VALUES('ko_test_mode', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if on else "0",))
        c.commit()
    print(f"Kampanjorder: testläge {'på' if on else 'av'} ({u['display_name'] or u['username']})")
    h.send_json({"test_mode": on})


def test_orders(h, u):
    """GET /api/kampanjorder/testorder[?fore=ÅÅÅÅ-MM-DD] – vad en rensning inför driftstart skulle ta bort (inget ändras)."""
    with srv.db_lock:
        c = srv.db()
        rows = _test_scope(c, _before(h.query.get("fore")))
        per = {}
        for o in rows:
            x = per.setdefault(o["customer_number"], {"customer_number": o["customer_number"], "name": o["customer_name"], "orders": 0, "value": 0.0})
            x["orders"] += 1
            x["value"] += o["total"] or 0
        removed = c.execute("SELECT COUNT(*) FROM camp_orders_removed").fetchone()[0]
        before = _before(h.query.get("fore"))
        try:   # direktorder (direktorder.py) rensas i samma veva
            direct = c.execute("SELECT COUNT(*) FROM do_orders" + (" WHERE COALESCE(created_at,'')<>'' AND created_at < ?" if before else ""), (before,) if before else ()).fetchone()[0]
        except Exception:
            direct = 0
    h.send_json({"orders": len(rows), "first": min((o["created_at"] or "" for o in rows), default=""), "last": max((o["created_at"] or "" for o in rows), default=""),
                 "saved": sum(1 for o in rows if o["status"] == "sparad"), "cancelled": sum(1 for o in rows if o["status"] == "makulerad"),
                 "customers": sorted(({**x, "value": round(x["value"], 2)} for x in per.values()), key=lambda x: -x["orders"]), "removed_before": removed,
                 "direct_orders": direct, "test_mode": test_mode()})


def test_orders_clear(h, u):
    """POST /api/kampanjorder/testorder/rensa {confirm: "RENSA", fore: ""} – tar bort Portalens kampanjorder inför driftstart
    (Mattias 2026-12-08). Bara administratör, och bara med ordet RENSA. Varje order sparas först hel i camp_orders_removed.
    Rör bara Portalens egna tabeller – ingenting i Fortnox, inga kampanjer, inga kundinloggningar. Inget mejl skickas."""
    d = h.body()
    if not test_mode():
        raise srv.ApiError(403, "Testläget är avstängt – order kan inte tas bort")
    if str(d.get("confirm") or "").strip() != "RENSA":
        raise srv.ApiError(400, "Skriv RENSA för att bekräfta")
    before = _before(d.get("fore"))
    who = u["display_name"] or u["username"]
    with srv.db_lock:
        c = srv.db()
        rows = _test_scope(c, before)
        for o in rows:
            _archive_delete(c, o, who)
        nd = 0
        try:
            import direktorder
            for o in c.execute("SELECT * FROM do_orders" + (" WHERE COALESCE(created_at,'')<>'' AND created_at < ?" if before else ""), (before,) if before else ()).fetchall():
                direktorder.archive_delete(c, o, who)
                nd += 1
        except ImportError:
            pass
        c.commit()
        left = c.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0]
    print(f"Kampanjorder: {len(rows)} kampanjorder och {nd} direktorder rensade inför driftstart av {who} (kvar: {left})")
    h.send_json({"removed": len(rows), "removed_direct": nd, "left": left})


ROUTES = [("GET", r"/api/kampanjorder/kunder", customers, PERMS),
          ("GET", r"/api/kampanjorder/testorder", test_orders, ("manage_users",)),
          ("POST", r"/api/kampanjorder/testorder/rensa", test_orders_clear, ("manage_users",)),
          ("PUT", r"/api/kampanjorder/testlage", test_mode_set, ("manage_users",)),
          ("POST", r"/api/kampanjorder/(\d+)/tabort", test_order_remove, ("manage_users",)),
          ("GET", r"/api/kampanjorder/underlag", basis, PERMS),
          ("GET", r"/api/kampanjorder/historik", history, PERMS),
          ("GET", r"/api/kampanjorder/foljesedel/([A-Za-z0-9_\-]{1,30})", slip, PERMS),
          ("GET", r"/api/kampanjorder", listing, PERMS),
          ("POST", r"/api/kampanjorder", create, PERMS),
          ("POST", r"/api/kampanjorder/(\d+)/mejl", resend, PERMS),
          ("DELETE", r"/api/kampanjorder/(\d+)", cancel, PERMS),
          ("GET", r"/api/kampanjorder/kundkonton", accounts, ADMIN),
          ("POST", r"/api/kampanjorder/kundkonto", account_create, ADMIN),
          ("PUT", r"/api/kampanjorder/kundkonto/(\d+)", account_update, ADMIN),
          ("PUT", r"/api/kampanjorder/mina-uppgifter", my_contact, PERMS)]
CUSTOMER_OK = (basis, create, cancel, history, my_contact, slip)  # det enda en kundinloggning når, utöver /api/me, lösenordsbyte och utloggning
