"""CRM – digital kundfördelning mellan säljare och kundklassificering (Petterssons 4.0, Fas 1).

Affärsregler (se PLATTFORM.md §4):
- Kundansvar (ansvarig säljare) skiljs från vem som registrerade ordern (Vår referens i Fortnox) och kanal.
- Varje ändring av kundansvar sparas i historiken (från/till-datum, vem som ändrade).
- Klassificering föreslås automatiskt från kundnamn/postnummer; manuell ändring vinner alltid.
"""
import csv
import io
import json
import re
import unicodedata
from datetime import date

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_sellers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  user_id INTEGER,
  refs TEXT NOT NULL DEFAULT '',        -- Fortnox "Vår referens" som betyder den här säljaren, kommaseparerat
  district TEXT NOT NULL DEFAULT '',
  team TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS crm_assign (
  customer_number TEXT PRIMARY KEY,
  primary_id INTEGER REFERENCES crm_sellers(id),
  secondary_id INTEGER REFERENCES crm_sellers(id),
  substitute_id INTEGER REFERENCES crm_sellers(id),
  substitute_until TEXT,
  district TEXT NOT NULL DEFAULT '',
  team TEXT NOT NULL DEFAULT '',
  since TEXT,
  updated_at TEXT,
  updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS crm_assign_hist (
  id INTEGER PRIMARY KEY,
  customer_number TEXT NOT NULL,
  role TEXT NOT NULL,                   -- primary / secondary / substitute
  seller_id INTEGER,
  from_date TEXT NOT NULL,
  to_date TEXT,
  changed_by INTEGER,
  changed_at TEXT,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_crm_hist_c ON crm_assign_hist(customer_number);
CREATE TABLE IF NOT EXISTS crm_class (
  customer_number TEXT PRIMARY KEY,
  chain TEXT NOT NULL DEFAULT '',
  store_type TEXT NOT NULL DEFAULT '',
  segment TEXT NOT NULL DEFAULT '',
  county TEXT NOT NULL DEFAULT '',
  strategic INTEGER NOT NULL DEFAULT 0,
  manual TEXT NOT NULL DEFAULT '',      -- kommaseparerade fält som satts manuellt (vinner över auto)
  updated_at TEXT,
  updated_by INTEGER
);
"""

ROLES = {"primary": "primary_id", "secondary": "secondary_id", "substitute": "substitute_id"}
ROLE_SV = {"primary": "ansvarig", "secondary": "sekundär", "substitute": "ersättare"}

STORE_TYPES = ["ICA Nära", "ICA Supermarket", "ICA Kvantum", "ICA Maxi", "Coop", "Stora Coop", "Willys", "Hemköp",
               "Handlar'n", "Tempo", "Fristående livsmedelsbutik", "Grossist", "Restaurang", "Storkök",
               "Exportkund", "Övrig kund"]
SEGMENTS = ["Storkund", "Tillväxtkund", "Strategisk kund", "Lönsam kund", "Hög merförsäljningspotential",
            "Risk för tapp", "Inaktiv kund", "Potentiell ny kund"]
COUNTIES = ["Norrbotten", "Västerbotten", "Västernorrland", "Jämtland", "Gävleborg", "Övriga Sverige", "Finland", "Övrigt utland"]


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    conn.commit()


def _today():
    return date.today().isoformat()


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\b(ab|hb|kb|aktiebolag|i|the)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


# ---------------------------------------------------------------- klassificering (förslag)
# Mattias 2026-12-04: kundnamn som börjar med BK/PK/LK är kommunernas enheter (alla tre i Norrbotten).
MUNICIPAL_PREFIX = {"BK": "Bodens kommun", "PK": "Piteå kommun", "LK": "Luleå kommun"}
_MUNI_RE = re.compile(r"^\s*(BK|PK|LK)(?=[\s\-_.:/,0-9]|$)")  # versaler + avgränsare: "LKAB" räknas inte


def municipality(name):
    """'Bodens kommun' m.fl. om kundnamnet börjar med BK/PK/LK, annars ""."""
    m = _MUNI_RE.match(name or "")
    return MUNICIPAL_PREFIX[m.group(1)] if m else ""


def suggest_type(name):
    """Butikstyp/kedja från kundnamnet. Returnerar (kedja, butikstyp) eller ("", "")."""
    muni = municipality(name)
    if muni:  # kommunen är "kedjan"; butikstypen bara om namnet säger det (t.ex. skola → Storkök)
        rest = suggest_type(_MUNI_RE.sub("", name, count=1))
        return muni, rest[1]
    n = " " + (name or "").lower().replace("’", "'") + " "
    rules = [("ica maxi", "ICA", "ICA Maxi"), ("ica kvantum", "ICA", "ICA Kvantum"), ("ica supermarket", "ICA", "ICA Supermarket"),
             ("ica nära", "ICA", "ICA Nära"), ("ica nara", "ICA", "ICA Nära"), ("stora coop", "Coop", "Stora Coop"),
             ("coop", "Coop", "Coop"), ("konsum", "Coop", "Coop"), ("willys", "Axfood", "Willys"), ("hemköp", "Axfood", "Hemköp"),
             ("handlar'n", "Axfood", "Handlar'n"), ("handlarn", "Axfood", "Handlar'n"), ("tempo", "Axfood", "Tempo"),
             ("menigo", "Grossist", "Grossist"), ("martin & servera", "Grossist", "Grossist"), ("martin och servera", "Grossist", "Grossist"),
             ("svensk cater", "Grossist", "Grossist"), ("grossist", "", "Grossist"), ("dagab", "Axfood", "Grossist"),
             ("restaurang", "", "Restaurang"), ("krog", "", "Restaurang"), ("pizzeria", "", "Restaurang"), ("hotell", "", "Restaurang"),
             ("hotel", "", "Restaurang"), ("bistro", "", "Restaurang"), ("café", "", "Restaurang"), ("cafe ", "", "Restaurang"),
             ("storkök", "", "Storkök"), ("kommun", "", "Storkök"), ("förskola", "", "Storkök"), ("skola", "", "Storkök"),
             ("region ", "", "Storkök"), ("sjukhus", "", "Storkök"), ("lanthandel", "", "Fristående livsmedelsbutik"),
             (" livs", "", "Fristående livsmedelsbutik"), ("ica ", "ICA", "")]
    for key, chain, typ in rules:
        if key in n:
            return chain, typ
    return "", ""


def county_from_zip(zipc, country=""):
    """Ungefärligt län från postnummer (de vanligaste i norra Sverige). Manuell ändring vinner."""
    if country and country.upper() in ("FI", "FINLAND"):
        return "Finland"
    z = re.sub(r"\D", "", zipc or "")
    if len(z) < 3:
        return ""
    p3 = int(z[:3])
    if 933 <= p3 <= 933 or 938 <= p3 <= 939:   # Arvidsjaur, Arjeplog
        return "Norrbotten"
    if 940 <= p3 <= 989:
        return "Norrbotten"
    if 900 <= p3 <= 939:
        return "Västerbotten"
    if 850 <= p3 <= 899:
        return "Västernorrland" if not (840 <= p3 <= 849) else "Jämtland"
    if 830 <= p3 <= 849:
        return "Västernorrland" if p3 == 841 else "Jämtland"
    if 800 <= p3 <= 829:
        return "Gävleborg"
    return "Övriga Sverige"


def _customers(c):
    """Alla kunder: Fortnox-kundregistret + kunder som bara finns på ordrar."""
    out = {}
    for r in c.execute("SELECT customer_number, name, org_number, address, zip, city, phone, email, active, price_list, detail FROM fx_customers"):
        d = {}
        try:
            d = json.loads(r["detail"] or "{}") if r["detail"] else {}
        except ValueError:
            d = {}
        out[r["customer_number"]] = {"customer_number": r["customer_number"], "name": r["name"], "org": r["org_number"] or "",
                                     "address": r["address"] or "", "zip": r["zip"] or "", "city": r["city"] or "",
                                     "phone": r["phone"] or "", "email": r["email"] or "", "active": bool(r["active"]),
                                     "price_list": r["price_list"] or "", "country": d.get("CountryCode") or d.get("Country") or "",
                                     "our_ref_fx": d.get("OurReference") or ""}
    for cn, name in c.execute("SELECT customer_number, MAX(customer_name) FROM fx_orders WHERE customer_number<>'' GROUP BY customer_number"):
        if cn not in out:
            out[cn] = {"customer_number": cn, "name": name or cn, "org": "", "address": "", "zip": "", "city": "", "phone": "",
                       "email": "", "active": True, "price_list": "", "country": "", "our_ref_fx": "", "only_orders": True}
    return out


def sellers(c):
    return [dict(r) for r in c.execute("SELECT * FROM crm_sellers ORDER BY active DESC, lower(name)")]


def ref_map(c):
    """Fortnox Vår referens (normaliserad) -> säljarens namn, via säljarregistrets alias."""
    m = {}
    for r in c.execute("SELECT name, refs FROM crm_sellers"):
        m[_norm(r["name"])] = r["name"]
        for a in (r["refs"] or "").split(","):
            if a.strip():
                m[_norm(a)] = r["name"]
    return m


def seller_of_ref(c, ref, _m=None):
    m = _m if _m is not None else ref_map(c)
    return m.get(_norm(ref), (ref or "").strip())


SYSTEM_REFS_DEFAULT = "B2B, Mattias, Mattias Vestberg, John Mattias Vestberg, Matte, Mattias Westberg"  # ordersystem + personer som aldrig ska räknas som ansvarig säljare


def system_refs():
    """Vår referens som aldrig räknas som säljare: ordersystem (B2B-portalen) och personer som inte är säljare (Mattias).
    Ändras i inställningen crm_system_refs (kommaseparerad)."""
    try:
        raw = srv.get_setting("crm_system_refs", SYSTEM_REFS_DEFAULT)
    except Exception:
        raw = SYSTEM_REFS_DEFAULT
    return {_norm(x) for x in (raw or "").split(",") if x.strip()}


def is_system_ref(ref, sys_refs=None):
    return bool(ref) and _norm(ref) in (sys_refs if sys_refs is not None else system_refs())


def seller_for_order(ref, cn, rmap, own, sys_refs=None):
    """Säljare för en order: systemreferens (B2B) räknas till kundens ansvariga säljare."""
    ref = (ref or "").strip()
    if is_system_ref(ref, sys_refs):
        return own.get(cn) or "(B2B – ingen ansvarig säljare)"
    return rmap.get(_norm(ref), ref) if ref else ""


def owners(c):
    """Kundnummer -> ansvarig säljares namn (bara kunder med digitalt kundansvar). Ersättare gäller inte här –
    försäljningen tillhör ansvarig säljares portfölj."""
    return {r[0]: r[1] for r in c.execute("SELECT a.customer_number, s.name FROM crm_assign a JOIN crm_sellers s ON s.id=a.primary_id")}


def _ref_owner_guess(c):
    """Förslag på ansvarig säljare (Mattias 2026-12-04): den som har flest **korder** hos kunden – Vår referens på ordrar
    med artikeln Korder, senaste året väger tre gånger mer än äldre. Kunder utan korder får den Vår referens som står på
    flest av kundens ordrar. Systemreferenser (B2B) och personer som inte är säljare räknas aldrig. Bara ett förslag –
    den digitala kundfördelningen (crm_assign) gäller alltid före."""
    from collections import defaultdict
    from datetime import timedelta
    lo = (date.today() - timedelta(days=365)).isoformat()
    sysr = system_refs()
    try:
        import insikter
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        marks = set()
    kdocs = set()
    if marks:
        q = "SELECT DISTINCT doc FROM fx_order_rows WHERE article_number IN (%s)" % ",".join("?" * len(marks))
        kdocs = {r[0] for r in c.execute(q, tuple(marks))}
    kcnt = defaultdict(lambda: defaultdict(int))
    cnt = defaultdict(lambda: defaultdict(int))
    for doc, cn, ref, d in c.execute("SELECT doc, customer_number, TRIM(our_ref), COALESCE(NULLIF(order_date,''), delivery_date) FROM fx_orders "
                                     "WHERE cancelled=0 AND our_ref IS NOT NULL AND TRIM(our_ref)<>''"):
        if is_system_ref(ref, sysr):
            continue
        w = 3 if (d or "") >= lo else 1
        (kcnt if doc in kdocs else cnt)[cn][ref] += w
    m = ref_map(c)
    out = {}
    for cn in set(kcnt) | set(cnt):
        refs = kcnt.get(cn) or cnt.get(cn)
        out[cn] = seller_of_ref(c, max(refs.items(), key=lambda kv: kv[1])[0], m)
    return out


def guess_basis(c):
    """Kundnummer -> 'korder' eller 'ordrar' (vad förslaget bygger på) – för att kunna visa det i vyerna."""
    try:
        import insikter
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        marks = set()
    if not marks:
        return {}
    q = ("SELECT DISTINCT o.customer_number FROM fx_order_rows r JOIN fx_orders o ON o.doc=r.doc WHERE o.cancelled=0 AND r.article_number IN (%s)"
         % ",".join("?" * len(marks)))
    return {r[0]: "korder" for r in c.execute(q, tuple(marks))}


def _class_rows(c):
    return {r["customer_number"]: dict(r) for r in c.execute("SELECT * FROM crm_class")}


def classify(cu, row):
    """Slutlig klassificering: manuella fält vinner, annars förslag."""
    chain, typ = suggest_type(cu["name"])
    county = county_from_zip(cu.get("zip"), cu.get("country"))
    if not county and municipality(cu["name"]):
        county = "Norrbotten"  # Boden, Piteå och Luleå ligger i Norrbotten
    man = set((row or {}).get("manual", "").split(",")) - {""}
    r = row or {}
    return {"chain": r.get("chain") if "chain" in man else chain, "store_type": r.get("store_type") if "store_type" in man else typ,
            "county": r.get("county") if "county" in man else county, "segment": r.get("segment", "") or "",
            "strategic": bool(r.get("strategic")), "manual": sorted(man)}


# ---------------------------------------------------------------- API
def list_customers(h, u):
    with srv.db_lock:
        c = srv.db()
        cus = _customers(c)
        sl = {s["id"]: s for s in sellers(c)}
        asg = {r["customer_number"]: dict(r) for r in c.execute("SELECT * FROM crm_assign")}
        cls = _class_rows(c)
        guess = _ref_owner_guess(c)
        try:
            import insikter
            a = insikter.analyse(c)
            cv, last = a["cust_val"], a["cust_last"]
        except Exception:
            cv, last = {}, {}
    out = []
    today = _today()
    for cn, cu in cus.items():
        ag = asg.get(cn, {})
        k = classify(cu, cls.get(cn))
        v = cv.get(cn) or {}
        sub = ag.get("substitute_id")
        sub_on = bool(sub) and (not ag.get("substitute_until") or ag["substitute_until"] >= today)
        out.append({**{x: cu[x] for x in ("customer_number", "name", "org", "zip", "city", "price_list", "active")},
                    "only_orders": bool(cu.get("only_orders")),
                    "primary": sl[ag["primary_id"]]["name"] if ag.get("primary_id") in sl else "",
                    "primary_id": ag.get("primary_id"),
                    "secondary": sl[ag["secondary_id"]]["name"] if ag.get("secondary_id") in sl else "",
                    "substitute": sl[sub]["name"] if sub in sl and sub_on else "", "substitute_until": ag.get("substitute_until") if sub_on else None,
                    "district": ag.get("district") or "", "team": ag.get("team") or "", "since": ag.get("since"),
                    "suggest": guess.get(cn, ""), **k,
                    "year": round(v.get("year", 0)), "recent": round(v.get("recent", 0)), "prev": round(v.get("prev", 0)), "ly": round(v.get("ly", 0)),
                    "last": last[cn].isoformat() if cn in last else None})
    out.sort(key=lambda x: (-x["year"], x["name"].lower()))
    # portföljer
    port = {}
    for x in out:
        p = port.setdefault(x["primary"] or "(saknar säljare)", {"seller": x["primary"] or "(saknar säljare)", "customers": 0, "active": 0, "year": 0,
                                                                  "recent": 0, "prev": 0})
        p["customers"] += 1; p["year"] += x["year"]; p["recent"] += x["recent"]; p["prev"] += x["prev"]
        p["active"] += 1 if x["last"] and x["year"] > 0 else 0
    h.send_json({"customers": out, "sellers": list(sl.values()), "portfolios": sorted(port.values(), key=lambda p: -p["year"]),
                 "store_types": STORE_TYPES, "segments": SEGMENTS, "counties": COUNTIES,
                 "can_edit": srv.can(u, "crm_assign")})


def _seller_payload(d):
    name = srv.txt(d, "name", 80)
    if not name:
        raise srv.ApiError(400, "Ange säljarens namn")
    refs = ",".join(a.strip()[:60] for a in str(d.get("refs") or "").split(",") if a.strip())[:500]
    uid = d.get("user_id")
    return {"name": name, "refs": refs, "district": srv.txt(d, "district", 80) or "", "team": srv.txt(d, "team", 80) or "",
            "active": 0 if d.get("active") is False else 1, "user_id": int(uid) if str(uid or "").isdigit() else None}


def create_seller(h, u):
    p = _seller_payload(h.body())
    with srv.db_lock:
        c = srv.db()
        if c.execute("SELECT 1 FROM crm_sellers WHERE lower(name)=lower(?)", (p["name"],)).fetchone():
            raise srv.ApiError(400, "Det finns redan en säljare med det namnet")
        cur = c.execute("INSERT INTO crm_sellers(name,refs,district,team,active,user_id,created_at) VALUES(?,?,?,?,?,?,?)",
                        (p["name"], p["refs"], p["district"], p["team"], p["active"], p["user_id"], srv.now()))
        c.commit()
        h.send_json(dict(c.execute("SELECT * FROM crm_sellers WHERE id=?", (cur.lastrowid,)).fetchone()))


def update_seller(h, u, sid):
    p = _seller_payload(h.body())
    with srv.db_lock:
        c = srv.db()
        if c.execute("SELECT 1 FROM crm_sellers WHERE lower(name)=lower(?) AND id<>?", (p["name"], sid)).fetchone():
            raise srv.ApiError(400, "Det finns redan en säljare med det namnet")
        c.execute("UPDATE crm_sellers SET name=?, refs=?, district=?, team=?, active=?, user_id=? WHERE id=?",
                  (p["name"], p["refs"], p["district"], p["team"], p["active"], p["user_id"], sid))
        c.commit()
        h.send_json(dict(c.execute("SELECT * FROM crm_sellers WHERE id=?", (sid,)).fetchone()))


def sellers_from_refs(h, u):
    """Skapar säljare av de Vår referens som förekommer på ordrar (som inte redan är kopplade till en säljare)."""
    with srv.db_lock:
        c = srv.db()
        m = ref_map(c)
        refs = [r[0] for r in c.execute("SELECT TRIM(our_ref), COUNT(*) n FROM fx_orders WHERE our_ref IS NOT NULL AND TRIM(our_ref)<>'' "
                                         "GROUP BY TRIM(our_ref) ORDER BY n DESC")]
        made = []
        sysr = system_refs()
        for ref in refs:
            if _norm(ref) in m or is_system_ref(ref, sysr):
                continue
            c.execute("INSERT INTO crm_sellers(name,refs,created_at) VALUES(?,?,?)", (ref[:80], ref[:60], srv.now()))
            m[_norm(ref)] = ref
            made.append(ref)
        c.commit()
    h.send_json({"created": made})


def _set_role(c, u, cn, role, sid, until=None, note=""):
    """Sätter en roll för kunden och för historik. Returnerar True om något ändrades."""
    col = ROLES[role]
    row = c.execute(f"SELECT {col} FROM crm_assign WHERE customer_number=?", (cn,)).fetchone()
    old = row[0] if row else None
    today = _today()
    if old == sid and role != "substitute":
        return False
    if not row:
        c.execute("INSERT INTO crm_assign(customer_number, since) VALUES(?,?)", (cn, today if role == "primary" and sid else None))
    c.execute("UPDATE crm_assign_hist SET to_date=? WHERE customer_number=? AND role=? AND to_date IS NULL", (today, cn, role))
    if sid:
        c.execute("INSERT INTO crm_assign_hist(customer_number,role,seller_id,from_date,changed_by,changed_at,note) VALUES(?,?,?,?,?,?,?)",
                  (cn, role, sid, today, u["id"], srv.now(), note))
    sets = {col: sid, "updated_at": srv.now(), "updated_by": u["id"]}
    if role == "primary":
        sets["since"] = today if sid else None
    if role == "substitute":
        sets["substitute_until"] = until if sid else None
    c.execute(f"UPDATE crm_assign SET {', '.join(k + '=?' for k in sets)} WHERE customer_number=?", (*sets.values(), cn))
    return True


def assign(h, u):
    """Tilldela/flytta flera kunder. preview=true visar ändringarna utan att spara."""
    d = h.body()
    cns = [str(x) for x in (d.get("customers") or []) if str(x).strip()][:5000]
    role = d.get("role") or "primary"
    if role not in ROLES and role not in ("district", "team"):
        raise srv.ApiError(400, "Okänd roll")
    if not cns:
        raise srv.ApiError(400, "Välj minst en kund")
    sid = d.get("seller_id")
    sid = int(sid) if str(sid or "").isdigit() else None
    until = str(d.get("until") or "")[:10] or None
    with srv.db_lock:
        c = srv.db()
        sl = {s["id"]: s["name"] for s in sellers(c)}
        if sid and sid not in sl:
            raise srv.ApiError(400, "Säljaren finns inte")
        names = _customers(c)
        changes = []
        for cn in cns:
            row = c.execute("SELECT * FROM crm_assign WHERE customer_number=?", (cn,)).fetchone()
            if role in ROLES:
                old = row[ROLES[role]] if row else None
                if old == sid and role != "substitute":
                    continue
                changes.append({"customer_number": cn, "customer": (names.get(cn) or {}).get("name", cn),
                                "from": sl.get(old, "") if old else "", "to": sl.get(sid, "") if sid else ""})
            else:
                old = (row[role] if row else "") or ""
                new = srv.txt(d, "value", 80) or ""
                if old == new:
                    continue
                changes.append({"customer_number": cn, "customer": (names.get(cn) or {}).get("name", cn), "from": old, "to": new})
        if d.get("preview"):
            h.send_json({"preview": True, "role": role, "changes": changes})
            return
        for ch in changes:
            if role in ROLES:
                _set_role(c, u, ch["customer_number"], role, sid, until, srv.txt(d, "note", 200) or "")
            else:
                if not c.execute("SELECT 1 FROM crm_assign WHERE customer_number=?", (ch["customer_number"],)).fetchone():
                    c.execute("INSERT INTO crm_assign(customer_number) VALUES(?)", (ch["customer_number"],))
                c.execute(f"UPDATE crm_assign SET {role}=?, updated_at=?, updated_by=? WHERE customer_number=?",
                          (ch["to"], srv.now(), u["id"], ch["customer_number"]))
        c.commit()
    h.send_json({"ok": True, "changed": len(changes)})


def set_class(h, u):
    d = h.body()
    cns = [str(x) for x in (d.get("customers") or []) if str(x).strip()][:5000]
    if not cns:
        raise srv.ApiError(400, "Välj minst en kund")
    fields = {k: srv.txt(d, k, 80) or "" for k in ("chain", "store_type", "segment", "county") if k in d}
    if "strategic" in d:
        fields["strategic"] = 1 if d.get("strategic") else 0
    reset = bool(d.get("reset"))  # återgå till automatiskt förslag
    with srv.db_lock:
        c = srv.db()
        for cn in cns:
            row = c.execute("SELECT manual FROM crm_class WHERE customer_number=?", (cn,)).fetchone()
            man = set((row[0] if row else "").split(",")) - {""}
            if reset:
                man = set()
            man |= {k for k in fields if k in ("chain", "store_type", "county")}
            if not row:
                c.execute("INSERT INTO crm_class(customer_number) VALUES(?)", (cn,))
            sets = {**fields, "manual": ",".join(sorted(man)), "updated_at": srv.now(), "updated_by": u["id"]}
            c.execute(f"UPDATE crm_class SET {', '.join(k + '=?' for k in sets)} WHERE customer_number=?", (*sets.values(), cn))
        c.commit()
    h.send_json({"ok": True, "changed": len(cns)})


def history(h, u, cn):
    with srv.db_lock:
        c = srv.db()
        rows = [dict(r) for r in c.execute(
            "SELECT h.role, h.from_date, h.to_date, h.changed_at, h.note, s.name AS seller, us.username AS changed_by "
            "FROM crm_assign_hist h LEFT JOIN crm_sellers s ON s.id=h.seller_id LEFT JOIN users us ON us.id=h.changed_by "
            "WHERE h.customer_number=? ORDER BY h.from_date DESC, h.id DESC", (str(cn),))]
    for r in rows:
        r["role_sv"] = ROLE_SV.get(r["role"], r["role"])
    h.send_json({"history": rows})


# ---------------------------------------------------------------- import / export
HEAD = {"kundnr": "cn", "kundnummer": "cn", "customer_number": "cn", "kund nr": "cn", "nr": "cn",
        "kund": "name", "kundnamn": "name", "namn": "name", "butik": "name",
        "orgnr": "org", "organisationsnummer": "org", "org nr": "org", "org.nr": "org",
        "ort": "city", "stad": "city", "adress": "address", "postnr": "zip", "postnummer": "zip",
        "saljare": "seller", "säljare": "seller", "ansvarig": "seller", "ansvarig saljare": "seller", "ansvarig säljare": "seller",
        "sekundar": "secondary", "sekundär": "secondary", "sekundar saljare": "secondary", "sekundär säljare": "secondary",
        "distrikt": "district", "omrade": "district", "område": "district", "team": "team",
        "butikstyp": "store_type", "kedja": "chain"}


def _parse_csv(text, rows=None):
    if rows is None:
        text = text.lstrip("﻿")
        sample = text[:2000]
        delim = ";" if sample.count(";") >= sample.count(",") else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    rows = [r for r in rows if any(x.strip() for x in r)]
    if not rows:
        return [], []
    head = [HEAD.get(_norm(x).replace("  ", " "), HEAD.get(x.strip().lower(), "")) for x in rows[0]]
    if not any(head):
        raise srv.ApiError(400, "Hittar inga kända kolumner. Första raden ska vara rubriker, t.ex. Kundnr;Kund;Säljare")
    out = []
    for i, r in enumerate(rows[1:], 2):
        d = {head[j]: (r[j] or "").strip() for j in range(min(len(r), len(head))) if head[j]}
        if any(d.values()):
            d["line"] = i
            out.append(d)
    return head, out


def import_csv(h, u):
    """Steg 1 (apply saknas): tolka filen och föreslå matchning. Steg 2 (apply=[...]): spara godkända rader."""
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        cus = _customers(c)
        sl = sellers(c)
        smap = ref_map(c)
        if d.get("apply") is not None:
            n, made = 0, []
            for a in d.get("apply") or []:
                cn = str(a.get("customer_number") or "")
                if cn not in cus:
                    continue
                for role, key in (("primary", "seller"), ("secondary", "secondary")):
                    nm = (a.get(key) or "").strip()
                    if not nm:
                        continue
                    who = smap.get(_norm(nm))
                    if not who:
                        c.execute("INSERT INTO crm_sellers(name,refs,created_at) VALUES(?,?,?)", (nm[:80], "", srv.now()))
                        smap[_norm(nm)] = who = nm[:80]
                        made.append(who)
                    sid = c.execute("SELECT id FROM crm_sellers WHERE name=?", (who,)).fetchone()[0]
                    if _set_role(c, u, cn, role, sid, note="import"):
                        n += 1
                for k in ("district", "team"):
                    if a.get(k):
                        if not c.execute("SELECT 1 FROM crm_assign WHERE customer_number=?", (cn,)).fetchone():
                            c.execute("INSERT INTO crm_assign(customer_number) VALUES(?)", (cn,))
                        c.execute(f"UPDATE crm_assign SET {k}=? WHERE customer_number=?", (str(a[k])[:80], cn))
            c.commit()
            h.send_json({"ok": True, "changed": n, "new_sellers": made})
            return
    if d.get("xlsx_b64"):
        import base64
        import xlsxio
        try:
            xr = xlsxio.read_xlsx(base64.b64decode(d["xlsx_b64"]))
        except Exception:
            raise srv.ApiError(400, "Kunde inte läsa Excel-filen. Spara som .xlsx eller CSV och försök igen.")
        head, rows = _parse_csv("", [[str(x) for x in r] for r in xr])
    else:
        head, rows = _parse_csv(str(d.get("csv") or ""))
    by_org = {}
    by_name = {}
    for cn, cu in cus.items():
        if cu["org"]:
            by_org.setdefault(re.sub(r"\D", "", cu["org"]), []).append(cn)
        by_name.setdefault(_norm(cu["name"]), []).append(cn)
    res = []
    for r in rows:
        m, how, cands = None, "none", []
        if r.get("cn") and r["cn"] in cus:
            m, how = r["cn"], "kundnr"
        elif r.get("org") and len(by_org.get(re.sub(r"\D", "", r["org"]), [])) == 1:
            m, how = by_org[re.sub(r"\D", "", r["org"])][0], "orgnr"
        elif r.get("name"):
            nn = _norm(r["name"])
            exact = by_name.get(nn, [])
            if len(exact) == 1 and (not r.get("city") or _norm(cus[exact[0]]["city"]) in ("", _norm(r["city"]))):
                m, how = exact[0], "namn"
            else:
                # osäker matchning: liknande namn (alla ord finns), helst samma ort – måste godkännas manuellt
                words = set(nn.split())
                for cn, cu in cus.items():
                    cw = set(_norm(cu["name"]).split())
                    if words and (words <= cw or cw <= words) and len(words & cw) >= 1:
                        score = len(words & cw) + (2 if r.get("city") and _norm(r["city"]) == _norm(cu["city"]) else 0)
                        cands.append((score, cn))
                cands = [cn for s, cn in sorted(cands, reverse=True)[:5]]
                how = "osäker" if cands else "none"
        seller_known = not r.get("seller") or _norm(r["seller"]) in smap
        res.append({"line": r["line"], "input": {k: v for k, v in r.items() if k != "line"}, "match": m, "how": how,
                    "match_name": cus[m]["name"] if m else "", "match_city": cus[m]["city"] if m else "",
                    "candidates": [{"customer_number": cn, "name": cus[cn]["name"], "city": cus[cn]["city"]} for cn in cands],
                    "seller": r.get("seller", ""), "secondary": r.get("secondary", ""), "new_seller": not seller_known,
                    "district": r.get("district", ""), "team": r.get("team", "")})
    dup = {}
    for x in res:
        if x["match"]:
            dup.setdefault(x["match"], []).append(x["line"])
    for x in res:
        x["duplicate"] = bool(x["match"]) and len(dup[x["match"]]) > 1
    h.send_json({"rows": res, "sellers": [s["name"] for s in sl]})


def export_csv(h, u):
    xlsx = (getattr(h, "query", {}) or {}).get("format") == "xlsx"
    with srv.db_lock:
        c = srv.db()
        cus = _customers(c)
        sl = {s["id"]: s["name"] for s in sellers(c)}
        asg = {r["customer_number"]: dict(r) for r in c.execute("SELECT * FROM crm_assign")}
        cls = _class_rows(c)
    rows = []
    w = type("W", (), {"writerow": staticmethod(rows.append)})
    w.writerow(["Kundnr", "Kund", "Orgnr", "Ort", "Län", "Kedja", "Butikstyp", "Segment", "Säljare", "Sekundär säljare", "Ersättare",
                "Ersättare till", "Distrikt", "Team", "Ansvar sedan", "Prislista"])
    for cn, cu in sorted(cus.items(), key=lambda kv: kv[1]["name"].lower()):
        a = asg.get(cn, {})
        k = classify(cu, cls.get(cn))
        w.writerow([cn, cu["name"], cu["org"], cu["city"], k["county"], k["chain"], k["store_type"], k["segment"],
                    sl.get(a.get("primary_id"), ""), sl.get(a.get("secondary_id"), ""), sl.get(a.get("substitute_id"), ""),
                    a.get("substitute_until") or "", a.get("district") or "", a.get("team") or "", a.get("since") or "", cu["price_list"]])
    if xlsx:
        import xlsxio
        h.send_bytes(xlsxio.write_xlsx([("Kundfördelning", rows)]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     f"kundfordelning-{_today()}.xlsx")
        return
    buf = io.StringIO()
    cw = csv.writer(buf, delimiter=";")
    for r in rows:
        cw.writerow(r)
    h.send_bytes(("﻿" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8", f"kundfordelning-{_today()}.csv")


EDIT = "crm_assign"
ROUTES = [
    ("GET", r"/api/crm/kunder", list_customers, "sale"),
    ("GET", r"/api/crm/historik/([^/]+)", history, "sale"),
    ("GET", r"/api/crm/export", export_csv, "sale"),
    ("POST", r"/api/crm/saljare", create_seller, EDIT),
    ("PUT", r"/api/crm/saljare/(\d+)", update_seller, EDIT),
    ("POST", r"/api/crm/saljare/fran-referens", sellers_from_refs, EDIT),
    ("POST", r"/api/crm/fordela", assign, EDIT),
    ("POST", r"/api/crm/klass", set_class, EDIT),
    ("POST", r"/api/crm/import", import_csv, EDIT),
]
