"""Digital ringlista och defektering (Sälj → Ringlista).

Ersätter Excel-ringlistan. Kundprofiler (rl_profiles) beskriver hur, när och av vem en kund kontaktas inför sina
leveranser. En kund kan ha flera profiler (avdelningar, kontaktpersoner, ringdagar) – de slås aldrig ihop automatiskt.

Roller (separerade):
- Kundansvarig säljare: från kundfördelningen (crm). Kampanjer, relationer, sortiment.
- Ordinarie/tillfällig defekteringsansvarig: på profilen (användare) – eller gemensam kö (NULL).
- Faktisk person som genomförde kontakten: rl_contacts.user_id. Registrerare av ordern: Fortnox "Vår referens".

Leveransberäkningen (nästa leverans, orderstopp, säkerhetsmarginal) görs i delivery.py med verifierbar kod.
Inga ordrar skapas i Fortnox härifrån. Inga ringtider ändras automatiskt – förslag godkänns av en människa.
"""
import base64
import difflib
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import delivery

srv = None
WD = delivery.WD
METHODS = {"phone": "Telefon", "sms": "SMS (vi skickar)", "email_out": "E-post (vi skickar)", "customer_email": "Kunden mejlar order",
           "b2b": "Kunden lägger i B2B/webb", "self": "Kunden ringer själv"}
MODES = {"every": "Kontakta inför varje leverans", "deviation": "Bara vid avvikelse (beställer själv)", "self": "Beställer själv – kontrollera bara"}
FREQ = {"weekly": "Varje vecka", "odd": "Ojämna veckor", "even": "Jämna veckor", "biweekly": "Varannan vecka (paritet okänd)"}
OUTCOMES = {"order": "Order mottagen", "no_order": "Ingen order denna gång", "no_answer": "Inget svar", "callback": "Ring tillbaka",
            "already_ordered": "Redan beställt", "done": "Färdig (inget samtal behövs)", "email_sent": "E-post skickad", "sms_sent": "SMS skickat",
            "other_day": "Vill bli kontaktad annan dag", "followup": "Uppföljning krävs"}
FINAL = {"order", "no_order", "already_ordered", "done"}
CALLED = {"order", "no_order", "no_answer", "callback", "other_day", "followup"}
TASK_KINDS = {"campaign": "Vill diskutera kampanj", "test_product": "Vill testa ny produkt", "prices": "Frågor om priser",
              "removed": "Har tagit bort en produkt", "visit": "Vill boka kundbesök", "assortment": "Efterfrågar nytt sortiment",
              "feedback": "Synpunkter på produkter", "other": "Övrigt"}
CLAIM_MIN = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS rl_profiles (
  id INTEGER PRIMARY KEY, customer_number TEXT, customer_name TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
  internal INTEGER NOT NULL DEFAULT 0, form_id INTEGER, terminal TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
  delivery_days TEXT NOT NULL DEFAULT '[]', out_days TEXT NOT NULL DEFAULT '[]', lead_days INTEGER, stop_overrides TEXT NOT NULL DEFAULT '{}',
  ring_days TEXT NOT NULL DEFAULT '[]', call_time TEXT NOT NULL DEFAULT '', alt_times TEXT NOT NULL DEFAULT '', avoid TEXT NOT NULL DEFAULT '',
  phones TEXT NOT NULL DEFAULT '[]', emails TEXT NOT NULL DEFAULT '[]', contacts TEXT NOT NULL DEFAULT '[]',
  method TEXT NOT NULL DEFAULT 'phone', method_fallback TEXT NOT NULL DEFAULT '', contact_mode TEXT NOT NULL DEFAULT 'every',
  frequency TEXT NOT NULL DEFAULT 'weekly', recurring TEXT NOT NULL DEFAULT '', instructions TEXT NOT NULL DEFAULT '',
  owner_user_id INTEGER, temp_owner_user_id INTEGER, temp_until TEXT, paused_until TEXT, pause_note TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1, color TEXT NOT NULL DEFAULT '', review TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL DEFAULT '{}',
  source_batch INTEGER, sort INTEGER NOT NULL DEFAULT 0, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS rl_prof_c ON rl_profiles(customer_number);
CREATE TABLE IF NOT EXISTS rl_audit (id INTEGER PRIMARY KEY, profile_id INTEGER, at TEXT, username TEXT, field TEXT, old TEXT, new TEXT);
CREATE TABLE IF NOT EXISTS rl_state (
  profile_id INTEGER NOT NULL, dkey TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', callback_at TEXT, attempts INTEGER NOT NULL DEFAULT 0,
  assignee_user_id INTEGER, claimed_by INTEGER, claimed_at TEXT, outcome TEXT, done_by INTEGER, done_at TEXT, missed INTEGER NOT NULL DEFAULT 0,
  deadline TEXT, PRIMARY KEY(profile_id, dkey));
CREATE TABLE IF NOT EXISTS rl_contacts (
  id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL, customer_number TEXT, dkey TEXT, at TEXT NOT NULL, weekday INTEGER, hhmm TEXT,
  user_id INTEGER, outcome TEXT NOT NULL, method TEXT, answered INTEGER, available INTEGER, callback_at TEXT, order_value REAL,
  duration_s INTEGER, contact_person TEXT, pitched INTEGER NOT NULL DEFAULT 0, note TEXT);
CREATE INDEX IF NOT EXISTS rl_cont_p ON rl_contacts(profile_id, at);
CREATE TABLE IF NOT EXISTS rl_tasks (
  id INTEGER PRIMARY KEY, direction TEXT NOT NULL, customer_number TEXT, profile_id INTEGER, kind TEXT NOT NULL DEFAULT 'other', text TEXT NOT NULL,
  from_user_id INTEGER, to_seller TEXT, to_user_id INTEGER, status TEXT NOT NULL DEFAULT 'open', until TEXT, created_at TEXT, done_at TEXT, done_by INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS rl_import (id INTEGER PRIMARY KEY, created_at TEXT, username TEXT, filename TEXT, rows TEXT NOT NULL, terminals TEXT, status TEXT NOT NULL DEFAULT 'preview', committed_at TEXT);
CREATE TABLE IF NOT EXISTS rl_namemap (norm TEXT PRIMARY KEY, customer_number TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rl_ai (profile_id INTEGER NOT NULL, day TEXT NOT NULL, data TEXT NOT NULL, at TEXT, PRIMARY KEY(profile_id, day));
CREATE TABLE IF NOT EXISTS rl_daylog (day TEXT PRIMARY KEY, planned INTEGER, done INTEGER, ordered_before INTEGER, missed INTEGER);
"""


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


# ================================================================== hjälp
def _j(s, d=None):
    try:
        return json.loads(s) if s not in (None, "") else (d if d is not None else [])
    except ValueError:
        return d if d is not None else []


def _perms(u):
    return srv.perms_of(u)


def _admin(u, perm="calls_admin"):
    ps = _perms(u)
    if not ({perm, "manage_users"} & ps):
        raise srv.ApiError(403, srv.perm_denied((perm,)))


def _users(c):
    return {r["id"]: (r["display_name"] or r["username"]) for r in c.execute("SELECT id, username, display_name FROM users")}


def _norm(s):
    s = str(s or "").upper().replace("Å", "A").replace("Ä", "A").replace("Ö", "O").replace("É", "E").replace("`", "'")
    s = re.sub(r"\b(RING|AVEN|LV|KP|DELI|AB|HB|I)\b", " ", s)
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _hhmm(h, m=0):
    return f"{int(h):02d}:{int(m):02d}" if 5 <= int(h) <= 18 and 0 <= int(m) < 60 else None


# ================================================================== Excel-tolkning
DAYS = {"MÅNDAG": 1, "TISDAG": 2, "ONSDAG": 3, "TORSDAG": 4, "FREDAG": 5}
COLORS = {"FF00B0F0": "blå", "FFFFFF00": "gul", "FFFFC000": "orange", "FFFF0000": "röd", "FF92D050": "grön"}
# Färgernas betydelse enligt Mattias (beslut d-rl-colors 2026-12-04). lasting=True gäller kunden varaktigt,
# False = dagsmarkering i Excel vid importtillfället (sparas bara som upplysning, blir ingen ringstatus).
COLOR_MEANING = {
    "blå": ("other_caller", "Annan person ringer", True),
    "gul": ("no_answer_xl", "Svarade inte (markering i Excel)", False),
    "orange": ("tomorrow_xl", "Ring imorgon (markering i Excel)", False),
    "röd text": ("pallet_list", "Pallista – intern order", True),
}


def color_info(color):
    """Färgkoden på profilen ('blå', 'gul röd text' …) → lista med betydelser. Okända färger visas som okända."""
    out, rest = [], f" {color or ''} "
    for k in sorted(COLOR_MEANING, key=len, reverse=True):
        if f" {k} " in rest:
            code, text, lasting = COLOR_MEANING[k]
            out.append({"color": k, "code": code, "text": text, "lasting": lasting})
            rest = rest.replace(f" {k} ", " ", 1)
    out += [{"color": x, "code": "unknown", "text": f"Färg {x} – betydelse okänd", "lasting": False} for x in rest.split()
            if x not in ("text",)]
    return out
PHONE = re.compile(r"(?<!\d)(0\d{1,3}\s*-?\s*\d[\d ]{3,9}\d|07\d[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}|07\d{8})")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _dist(v):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    lo = s.lower()
    if not lo:
        return ""
    if lo.startswith("mejeri"):
        n = re.search(r"\d", lo)
        return f"Mejeri {n.group(0)}" if n else "Mejeri (1 eller 2?)"
    if lo.startswith("egen dist"):
        n = re.search(r"\d", lo)
        return "Egen distribution" + (f" {n.group(0)}" if n else "")
    if "hämtar" in lo:
        return "Hämtar själv"
    if lo == "coop":
        return "Coop"
    return s


def parse_times(texts):
    """Ringtider ur fri text och tal: föredragen tid, fönster och tider att undvika (allt med ursprungstext)."""
    pref, after, before, avoid, notes = None, None, None, [], []
    for col, t in texts:
        s = str(t).strip()
        if not s:
            continue
        if re.fullmatch(r"\d{1,2}([.,]\d{1,2})?", s):  # talceller: 10.3 → 10:30, 9.4 → 09:40, 11 → 11:00
            h, _, m = s.replace(",", ".").partition(".")
            m = (m + "0")[:2] if m else "00"
            v = _hhmm(h, m)
            if v and not pref:
                pref = v
                notes.append(f"{col}: {s} → {v}")
            continue
        if re.fullmatch(r"\d{3,4}", s):  # 1030 → 10:30
            v = _hhmm(s[:-2], s[-2:])
            if v and not pref:
                pref = v
                notes.append(f"{col}: {s} → {v}")
            continue
        U = s.upper()
        tm = lambda x: _hhmm(*(re.split(r"[.,:]", x) + ["0"])[:2]) if re.fullmatch(r"\d{1,2}([.,:]\d{2})?", x) else None
        for m in re.finditer(r"(MELLAN|INGA SAMTAL MELLAN|FIKAR ALLTID|LUNCH(?: MELLAN)?|ALLTID LUNCH)\s*(\d{1,2}(?:[.,:]\d{2})?)\s*-\s*(\d{1,2}(?:[.,:]\d{2})?)", U):
            a, b = tm(m.group(2)), tm(m.group(3))
            if a and b:
                if m.group(1).startswith("MELLAN") and "INGA" not in m.group(1):
                    after, before = after or a, before or b
                else:
                    avoid.append(f"{a}–{b}")
                notes.append(f"{col}: {s}")
        m = re.search(r"(EFTER|INNAN|FÖRE|VID|KL(?:OCKAN)?\.?|RING(?: ALLTID)?|ALLTID)\s*(?:KL(?:OCKAN)?\.?\s*)?(\d{1,2}(?:[.,:]\s?\d{2})?)(?!\s*-)", U)
        if m and not re.search(r"\d{4,}", m.group(2)):
            v = tm(m.group(2).replace(" ", ""))
            if v:
                if m.group(1) == "EFTER":
                    after = after or v
                elif m.group(1) in ("INNAN", "FÖRE"):
                    before = before or v
                elif not pref:
                    pref = v
                notes.append(f"{col}: {s}")
        if re.search(r"EFTER LUNCH", U):
            after = after or "13:00"
            notes.append(f"{col}: {s}")
    if not pref and after:
        pref = after
    return {"call_time": pref or "", "after": after or "", "before": before or "", "avoid": avoid, "notes": notes}


STOPW = (r"ring|mail|mejl|tryck|kolla|lev|lägg|order|alltid|efter|innan|lunch|fikar|själv|deli|\bkp\b|\blv\b|chark|sms|semester|uppehåll|b2b|webb|priser|"
         r"varje|vecka|avgång|avg\b|till|från|köper|handlar|ny |nya|kampanj|stående|dubbel|förhand|jakten|öppet|lösvikt|packad|extra|saker|butik|chef|ansvarig|systemet|dist|annars|eller|även|bara|direkt|mobil|hem")
LEAD_PAT = re.compile(r"intresserad|vill ha|följ upp|nya kylar|kampanj|besök|skicka förslag|breddar|efterfrågar|köper svensk", re.I)
STANDING_PAT = re.compile(r"lägg in|stående|varje vecka|dubbel|dubbla ordrar|förhandsorder|\b\d{3,4}\b.*\b(kg|st)\b", re.I)
PAUSE_PAT = re.compile(r"uppehåll|semester till|handlar ej|köper inte|har inte handlat|handlar från", re.I)
STALE_PAT = re.compile(r"\b\d{1,2}/\d{1,2}\b|ny charkansvarig|ska sluta|vikarie|slut ons", re.I)


def parse_row(i, row, legend):
    cell = lambda k: row[k] if k < len(row) else {"v": "", "fill": None, "font": None, "strike": False}
    val = lambda k: str(cell(k)["v"] or "").replace("\xa0", " ").strip()
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    raw = {letters[k]: val(k) for k in range(min(26, len(row))) if val(k)}
    name = re.sub(r"\s+", " ", val(0))
    free = [(letters[k], val(k)) for k in (5, 7, 8, 9, 10) if val(k)]
    extra = [(letters[k], val(k)) for k in range(17, 26) if val(k) and letters[k] not in legend.get("_cols_used_rows", {}).get(i, ())]
    texts = [x for _, x in free]
    allt = " | ".join([val(4)] + texts)
    review = []
    # telefon
    phones = []
    for src, s in [("E", val(4))] + free:
        for m in PHONE.finditer(s):
            num = re.sub(r"[^\d]", "", m.group(0))
            lab = re.sub(PHONE, "", s).strip(" :/-,") if src != "E" else "Växel/ordinarie"
            phones.append({"number": num, "raw": s, "label": lab[:60], "src": src})
    seen = set()
    phones = [p for p in phones if not (p["number"] in seen or seen.add(p["number"]))]
    if val(4) and not phones:
        review.append(f"Telefon kunde inte tolkas: \"{val(4)}\"")
    emails = sorted({m.group(0).strip(".") for _, s in free + [("E", val(4))] for m in EMAIL.finditer(s)})
    # kontaktpersoner: "Namn: nummer" eller korta namnceller
    contacts = []
    for src, s in free:
        for m in re.finditer(r"([A-ZÅÄÖa-zåäö]{3,}(?:\s?/\s?[A-ZÅÄÖa-zåäö]{3,})*)\s*:?\s*(07\d[\d\s-]{7,}|0\d{2,3}\s*-?\s*\d[\d\s]{4,})", s):
            contacts.append({"name": m.group(1).title(), "phone": re.sub(r"[^\d]", "", m.group(2)), "src": src})
        if not re.search(r"\d", s) and len(s.split()) <= 4 and not re.search(STOPW, s, re.I) and re.search(r"[A-ZÅÄÖ]", s):
            contacts.append({"name": s.title(), "phone": "", "src": src})
    contacts = [x for x in contacts if not re.fullmatch(r"(?i)(mån|tis|ons|tor|fre|kp|lv|deli)", x["name"].strip()) and not re.search(STOPW, x["name"], re.I)]
    # avdelning
    U = (name + " " + allt).upper()
    deps = [d for d, p in (("LV", r"\bLV\b|LÖSVIKT"), ("KP", r"\bKP\b"), ("Deli", r"DELI"), ("Chark", r"CHARK"), ("Kött", r"KÖTT")) if re.search(p, U)]
    label = "/".join(deps[:2])
    # kontaktmetod
    method, fallback = "phone", ""
    if re.search(r"MAILAR|MEJLAR|MAILA IN|KOLLA MAIL", U):
        method, fallback = "customer_email", ("phone" if re.search(r"RING ANNARS|ANNARS RING|RING OM", U) else "")
    elif re.search(r"MAILA ", U):
        method = "email_out"
    if re.search(r"SMSA", U):
        method, fallback = "sms", "phone"
    if re.search(r"B2B|WEBBEN|LÄGGER IN SJÄLV|LÄGGA IN I WEBBEN", U):
        method, fallback = "b2b", "phone"
    if re.search(r"RINGER (SJÄLV|UPP)|RINGER UPP SJÄLV|RINGER SJÄLVA", U):
        method, fallback = "self", "phone"
    mode = "deviation" if method in ("customer_email", "b2b", "self") else "every"
    # frekvens
    freq = "weekly"
    if re.search(r"OJÄMN", U):
        freq = "odd"
    elif re.search(r"JÄMNA VECKOR", U):
        freq = "even"
    elif re.search(r"VARANN?AN", U):
        freq = "biweekly"
        review.append("Varannan vecka – ange jämna eller ojämna veckor")
    # leveransdagar (L–P), överstrykning = gäller inte
    ddays, dnotes = [], []
    for k in range(11, 16):
        c = cell(k)
        v = str(c["v"] or "").replace("\xa0", "").strip().upper()
        if not v:
            continue
        if c.get("strike"):
            dnotes.append(f"{WD[k - 11]}: överstruket ({v})")
            continue
        if v == "LEV":
            ddays.append(k - 10)
        else:
            dnotes.append(f"{WD[k - 11]}: {v}")
    times = parse_times(free + [("E", val(4))])
    standing = [s for _, s in free if STANDING_PAT.search(s)]
    pause = [s for _, s in free if PAUSE_PAT.search(s)]
    stale = [s for _, s in free if STALE_PAT.search(s)]
    leads = [s for _, s in free if LEAD_PAT.search(s)]
    internal = bool(re.search(r"NÄR ALLA", U)) or (cell(0).get("font") == "FFFF0000" and not phones)
    if pause:
        review.append("Möjligt uppehåll: " + "; ".join(pause))
    if stale:
        review.append("Kan vara inaktuellt: " + "; ".join(stale))
    if extra:
        review.append("Kolumner utan rubrik längre till höger (kan höra till en annan rad): " + "; ".join(f"{c}: {s}" for c, s in extra))
    if dnotes:
        review.append("Leveransdagar: " + "; ".join(dnotes))
    if val(2):
        review.append(f"Kolumn C: {val(2)}")
    term = val(6).upper()
    if term and term not in legend and not re.fullmatch(r"[A-ZÅÄÖ]{1,4}", term):
        review.append(f"Terminalkolumnen innehåller text: \"{val(6)}\"")
        term = ""
    fill = cell(0).get("fill")
    color = COLORS.get(fill or "", "")
    if cell(0).get("font") == "FFFF0000":
        color = (color + " " if color else "") + "röd text"
        if not internal:
            review.append("Röd text i Excel betyder pallista/intern order, men raden har telefonnummer – kontrollera om den ska vara intern uppgift")
    ring = DAYS.get(val(3).upper())
    if val(3) and not ring:
        review.append(f"Ringdag kunde inte tolkas: \"{val(3)}\"")
    instr = " | ".join(f"{s}" for _, s in free)
    return {"row": i + 1, "name": name, "label": label, "internal": internal, "distribution": _dist(val(1)), "ring_days": [ring] if ring else [],
            "terminal": term, "phones": phones, "emails": emails, "contacts": contacts, "method": method, "method_fallback": fallback,
            "contact_mode": mode, "frequency": freq, "delivery_days": ddays, "call_time": times["call_time"],
            "alt_times": (f"efter {times['after']}" if times["after"] else "") + (f" före {times['before']}" if times["before"] else ""),
            "avoid": ", ".join(times["avoid"]), "time_notes": times["notes"], "recurring": " | ".join(standing), "instructions": instr,
            "leads": leads, "color": color, "colors": color_info(color), "review": review, "raw": raw, "empty": not (val(4) or free or ddays or val(3))}


def parse_workbook(data):
    import xlsxio
    rows = xlsxio.read_xlsx_rich(data)
    if not rows:
        raise srv.ApiError(400, "Filen innehåller inga rader")
    head = [str(c["v"] or "").strip().upper() for c in rows[0]]
    if not head or "KONTAKT" not in head[0]:
        raise srv.ApiError(400, "Känner inte igen filen – första kolumnen ska heta KONTAKT (som i Aktuell Ringlista.xlsx)")
    legend, used = {}, {}
    for i, r in enumerate(rows[1:], 1):  # teckenförklaring i R/S (t.ex. TL = TERMINAL LULEÅ)
        a = str(r[17]["v"] if len(r) > 17 else "").strip().upper()
        b = str(r[18]["v"] if len(r) > 18 else "").strip()
        if a and b and re.match(r"TERMINAL|HÄMTAR", b, re.I):
            legend[a] = b.title()
            used[i] = ("R", "S")
    legend["_cols_used_rows"] = used
    out, sig = [], {}
    for i, r in enumerate(rows[1:], 1):
        if not r or not str(r[0]["v"] or "").strip():
            if r and any(str(c["v"] or "").strip() for c in r[:16]):
                out.append({"row": i + 1, "name": "", "skip": True, "review": ["Rad utan kundnamn"], "raw": {}})
            continue
        p = parse_row(i, r, legend)
        key = json.dumps(p["raw"], sort_keys=True)
        k2 = (_norm(p["name"]), tuple(p["ring_days"]), p["raw"].get("E", ""))
        if k2 in sig and key not in sig:
            p["review"].append(f"Liknar rad {sig[k2]} (samma kund, ringdag och telefon) – möjlig dubblett")
        sig.setdefault(k2, p["row"])
        if key in sig:
            p["duplicate_of"] = sig[key]
            p["review"].append(f"Exakt dubblett av rad {sig[key]}")
        else:
            sig[key] = p["row"]
        p["skip"] = bool(p.get("duplicate_of")) or p["empty"]
        if p["empty"]:
            p["review"].append("Bara kundnamn – inga kontaktuppgifter")
        out.append(p)
    legend.pop("_cols_used_rows", None)
    return out, legend


# ================================================================== kundmatchning
def _customers(c):
    return [dict(r) for r in c.execute("SELECT customer_number, name, city, phone, active FROM fx_customers")]


def match(c, name, phones=(), custs=None, nmap=None):
    custs = custs if custs is not None else _customers(c)
    n = _norm(name)
    if nmap is None:
        nmap = {r[0]: r[1] for r in c.execute("SELECT norm, customer_number FROM rl_namemap")}
    if n in nmap:
        cu = next((x for x in custs if x["customer_number"] == nmap[n]), None)
        if cu:
            return {"status": "mapped", "customer_number": cu["customer_number"], "candidates": [{**cu, "score": 1.0}]}
    pd = {re.sub(r"\D", "", p["number"])[-7:] for p in phones if p.get("number")}
    sc = []
    nt = set(n.split())
    for cu in custs:
        cn = _norm(cu["name"])
        if not cn:
            continue
        r = difflib.SequenceMatcher(None, n, cn).ratio()
        ct = set(cn.split())
        if ct and nt:
            r = max(r, len(nt & ct) / len(nt | ct) * .95 + (.04 if ct <= nt or nt <= ct else 0))
        if pd and cu.get("phone") and re.sub(r"\D", "", cu["phone"])[-7:] in pd:
            r = min(1.0, r + .2)
        if not cu["active"]:
            r -= .05
        sc.append((r, cu))
    sc.sort(key=lambda x: -x[0])
    cand = [{**cu, "score": round(r, 2)} for r, cu in sc[:5] if r > .35]
    if cand and cand[0]["score"] >= .9 and (len(cand) < 2 or cand[0]["score"] - cand[1]["score"] >= .05):
        return {"status": "auto", "customer_number": cand[0]["customer_number"], "candidates": cand}
    return {"status": "uncertain" if cand else "none", "customer_number": None, "candidates": cand}


# ================================================================== import
def import_preview(h, u):
    _admin(u, "calls_import")
    d = h.body()
    try:
        data = base64.b64decode(d.get("xlsx_b64") or "")
    except Exception:
        raise srv.ApiError(400, "Ogiltig fil")
    rows, legend = parse_workbook(data)
    with srv.db_lock:
        c = srv.db()
        custs = _customers(c)
        nmap = {r[0]: r[1] for r in c.execute("SELECT norm, customer_number FROM rl_namemap")}
        for p in rows:
            if p.get("name") and not p.get("internal"):
                p["match"] = match(c, p["name"], p.get("phones", []), custs, nmap)
            else:
                p["match"] = {"status": "internal" if p.get("internal") else "none", "customer_number": None, "candidates": []}
        prev = c.execute("SELECT COUNT(*) FROM rl_profiles WHERE active=1 AND source_batch IS NOT NULL").fetchone()[0]
        have = {(r[0], r[1]) for r in c.execute("SELECT customer_name, sort FROM rl_profiles WHERE active=1 AND source_batch IS NOT NULL")}
        already = sum(1 for p in rows if not p.get("skip") and p.get("name") and (p["name"], p["row"]) in have)
        bid = c.execute("INSERT INTO rl_import(created_at, username, filename, rows, terminals) VALUES(?,?,?,?,?)",
                        (srv.now(), u["username"], srv.txt(d, "filename", 200), json.dumps(rows, ensure_ascii=False), json.dumps(legend, ensure_ascii=False))).lastrowid
        c.commit()
    st = Counter(p["match"]["status"] for p in rows if not p.get("skip"))
    h.send_json({"batch": bid, "rows": rows, "terminals": legend, "distributions": sorted({p.get("distribution") for p in rows if p.get("distribution")}),
                 "summary": {"rows": len(rows), "import": sum(1 for p in rows if not p.get("skip")), "skip": sum(1 for p in rows if p.get("skip")),
                             "auto": st["auto"] + st["mapped"], "uncertain": st["uncertain"], "none": st["none"], "internal": st["internal"],
                             "review": sum(1 for p in rows if p.get("review")), "leads": sum(len(p.get("leads", [])) for p in rows),
                             "colors": dict(Counter(ci["text"] for p in rows if not p.get("skip") for ci in p.get("colors", [])))},
                 "previous_profiles": prev, "already": already, "fortnox_customers": len(custs)})


def import_commit(h, u, bid):
    _admin(u, "calls_import")
    d = h.body()
    dec = d.get("rows") or {}
    with srv.db_lock:
        c = srv.db()
        b = c.execute("SELECT * FROM rl_import WHERE id=?", (bid,)).fetchone()
        if not b:
            raise srv.ApiError(404, "Importen finns inte")
        if b["status"] == "committed":
            raise srv.ApiError(400, "Den här importen är redan genomförd")
        rows = _j(b["rows"])
        legend = _j(b["terminals"], {})
        for code, name in legend.items():
            c.execute("INSERT INTO dl_terminals(code, name) VALUES(?,?) ON CONFLICT(code) DO NOTHING", (code, name))
        fids = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM dl_forms")}
        for dist in sorted({p.get("distribution") for p in rows if p.get("distribution")}):
            if dist not in fids:  # leveransform skapas utan tider – Mattias fyller i stopptider och ledtider (gissas inte)
                fids[dist] = c.execute("INSERT INTO dl_forms(name, notes, created_at, updated_at) VALUES(?,?,?,?)",
                                       (dist, "Skapad från Excel-ringlistan – fyll i utleveransdagar, ledtid och stopptider.", srv.now(), srv.now())).lastrowid
        if not d.get("replace_previous") and not d.get("add_anyway"):
            have = {(r[0], r[1]) for r in c.execute("SELECT customer_name, sort FROM rl_profiles WHERE active=1 AND source_batch IS NOT NULL")}
            dup = sum(1 for p in rows if not p.get("skip") and p.get("name") and (p["name"], p["row"]) in have)
            if dup:
                raise srv.ApiError(409, f"{dup} av raderna finns redan i ringlistan från en tidigare import. Välj 'Ersätt tidigare import' – annars blir varje kund dubbel.")
        if d.get("replace_previous"):  # tidigare importerade profiler avaktiveras (raderas inte)
            c.execute("UPDATE rl_profiles SET active=0, updated_at=? WHERE active=1 AND source_batch IS NOT NULL", (srv.now(),))
        sellers = {}
        try:
            import crm
            sellers = crm.owners(c)
        except Exception:
            pass
        n = tasks = 0
        for i, p in enumerate(rows):
            x = dec.get(str(i), {})
            skip = x.get("skip", p.get("skip"))
            if skip or not p.get("name"):
                continue
            cn = x.get("customer_number") if "customer_number" in x else (p.get("match") or {}).get("customer_number")
            if cn and x.get("remember"):
                c.execute("INSERT INTO rl_namemap(norm, customer_number) VALUES(?,?) ON CONFLICT(norm) DO UPDATE SET customer_number=excluded.customer_number", (_norm(p["name"]), cn))
            review = list(p.get("review", []))
            if not cn and not p.get("internal"):
                review.append("Inte kopplad till Fortnox-kund")
            if p.get("time_notes"):
                review.append("Ringtid tolkad från: " + "; ".join(p["time_notes"]))
            pid = c.execute("""INSERT INTO rl_profiles(customer_number, customer_name, label, internal, form_id, terminal, delivery_days, ring_days, call_time,
                alt_times, avoid, phones, emails, contacts, method, method_fallback, contact_mode, frequency, recurring, instructions, color, review, source,
                source_batch, sort, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (cn, p["name"], p.get("label", ""), 1 if p.get("internal") else 0, fids.get(p.get("distribution")), p.get("terminal", ""),
                             json.dumps(p.get("delivery_days", [])), json.dumps(p.get("ring_days", [])), p.get("call_time", ""), p.get("alt_times", ""),
                             p.get("avoid", ""), json.dumps(p.get("phones", []), ensure_ascii=False), json.dumps(p.get("emails", [])),
                             json.dumps(p.get("contacts", []), ensure_ascii=False), p.get("method", "phone"), p.get("method_fallback", ""),
                             p.get("contact_mode", "every"), p.get("frequency", "weekly"), p.get("recurring", ""), p.get("instructions", ""), p.get("color", ""),
                             json.dumps(review, ensure_ascii=False), json.dumps({"row": p["row"], "cells": p.get("raw", {})}, ensure_ascii=False), bid, p["row"],
                             srv.now(), srv.now())).lastrowid
            n += 1
            for lead in p.get("leads", []):  # säljmöjligheter i anteckningarna → uppgift till kundansvarig (kan stängas)
                tasks += 1
                c.execute("INSERT INTO rl_tasks(direction, customer_number, profile_id, kind, text, from_user_id, to_seller, status, created_at, source) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          ("to_seller", cn, pid, "other", f"Från Excel-ringlistan: {lead}", u["id"], sellers.get(cn, ""), "open", srv.now(), "import"))
        c.execute("UPDATE rl_import SET status='committed', committed_at=? WHERE id=?", (srv.now(), bid))
        c.commit()
    h.send_json({"ok": True, "profiles": n, "tasks": tasks})


def import_list(h, u):
    _admin(u, "calls_import")
    with srv.db_lock:
        c = srv.db()
        out = []
        for b in c.execute("SELECT id, created_at, username, filename, status, committed_at FROM rl_import WHERE status IN ('committed','undone') ORDER BY id DESC"):
            n = c.execute("SELECT COUNT(*) FROM rl_profiles WHERE source_batch=? AND active=1", (b["id"],)).fetchone()[0]
            used = c.execute("SELECT COUNT(DISTINCT p.id) FROM rl_profiles p WHERE p.source_batch=? AND (EXISTS(SELECT 1 FROM rl_contacts x WHERE x.profile_id=p.id) "
                             "OR EXISTS(SELECT 1 FROM rl_state s WHERE s.profile_id=p.id AND (s.status!='open' OR s.attempts>0 OR s.outcome IS NOT NULL)))", (b["id"],)).fetchone()[0]
            out.append({**dict(b), "active": n, "used": used})
    h.send_json({"imports": out})


def import_undo(h, u, bid):
    """Ångrar en import: profilerna avaktiveras (raderas inte) och importens öppna uppföljningar stängs.
    Profiler som redan har kontakter eller registreringar lämnas kvar och räknas upp."""
    _admin(u, "calls_import")
    with srv.db_lock:
        c = srv.db()
        b = c.execute("SELECT * FROM rl_import WHERE id=?", (bid,)).fetchone()
        if not b or b["status"] != "committed":
            raise srv.ApiError(400, "Importen kan inte ångras (finns inte eller är redan ångrad)")
        ids = [r[0] for r in c.execute("SELECT id FROM rl_profiles WHERE source_batch=? AND active=1", (bid,))]
        kept, off = [], 0
        for pid in ids:
            used = c.execute("SELECT 1 FROM rl_contacts WHERE profile_id=? LIMIT 1", (pid,)).fetchone() or c.execute(
                "SELECT 1 FROM rl_state WHERE profile_id=? AND (status!='open' OR attempts>0 OR outcome IS NOT NULL) LIMIT 1", (pid,)).fetchone()
            if used:
                kept.append(pid)
                continue
            c.execute("UPDATE rl_profiles SET active=0, updated_at=? WHERE id=?", (srv.now(), pid))
            c.execute("INSERT INTO rl_audit(profile_id, at, username, field, old, new) VALUES(?,?,?,?,?,?)", (pid, srv.now(), u["username"], "active", "1", f"0 (import {bid} ångrad)"))
            off += 1
        tasks = c.execute("UPDATE rl_tasks SET status='cancelled' WHERE source='import' AND status='open' AND profile_id IN (SELECT id FROM rl_profiles WHERE source_batch=? AND active=0)", (bid,)).rowcount
        c.execute("UPDATE rl_import SET status=? WHERE id=?", ("undone" if not kept else "committed", bid))
        c.commit()
    h.send_json({"ok": True, "deactivated": off, "kept": len(kept), "tasks_closed": tasks})


# ================================================================== profiler
PFIELDS = {"customer_number": "text", "customer_name": "text", "label": "text", "form_id": "int", "terminal": "text", "address": "text",
           "delivery_days": "days", "out_days": "days", "lead_days": "int", "stop_overrides": "json", "ring_days": "days", "call_time": "time",
           "alt_times": "text", "avoid": "text", "phones": "json", "emails": "json", "contacts": "json", "method": "method",
           "method_fallback": "text", "contact_mode": "mode", "frequency": "freq", "recurring": "text", "instructions": "text",
           "owner_user_id": "int", "temp_owner_user_id": "int", "temp_until": "date", "paused_until": "date", "pause_note": "text",
           "active": "bool", "review": "json", "color": "text", "internal": "bool"}
PLABEL = {"customer_number": "Fortnox-kund", "label": "Avdelning", "form_id": "Leveransform", "terminal": "Terminal", "delivery_days": "Leveransdagar",
          "ring_days": "Ringdagar", "call_time": "Ringtid", "method": "Kontaktmetod", "contact_mode": "Kontaktbehov", "owner_user_id": "Defekteringsansvarig",
          "temp_owner_user_id": "Tillfällig defekteringsansvarig", "paused_until": "Pausad till", "active": "Aktiv", "instructions": "Instruktioner",
          "phones": "Telefon", "contacts": "Kontaktpersoner", "frequency": "Frekvens", "recurring": "Återkommande beställning"}


def _clean(field, v):
    t = PFIELDS[field]
    if t == "int":
        return int(v) if str(v).lstrip("-").isdigit() else None
    if t == "days":
        return json.dumps(sorted({int(x) for x in (v or []) if str(x).isdigit() and 1 <= int(x) <= 5}))
    if t == "json":
        return json.dumps(v if isinstance(v, (list, dict)) else _j(v), ensure_ascii=False)
    if t == "time":
        s = str(v or "").strip().replace(".", ":")
        if not s:
            return ""
        if re.fullmatch(r"\d{1,2}", s):
            s += ":00"
        if not re.fullmatch(r"\d{1,2}:\d{2}", s):
            raise srv.ApiError(400, f"Ogiltig tid: {v}")
        h_, m_ = s.split(":")
        return f"{int(h_):02d}:{m_}"
    if t == "date":
        s = str(v or "").strip()
        if not s:
            return None
        date.fromisoformat(s)
        return s
    if t == "bool":
        return 1 if v in (1, True, "1", "true") else 0
    if t == "method":
        if v not in METHODS:
            raise srv.ApiError(400, "Ogiltig kontaktmetod")
        return v
    if t == "mode":
        if v not in MODES:
            raise srv.ApiError(400, "Ogiltigt kontaktbehov")
        return v
    if t == "freq":
        if v not in FREQ:
            raise srv.ApiError(400, "Ogiltig frekvens")
        return v
    return str(v or "")[:4000]


def _update(c, u, pid, changes):
    old = c.execute("SELECT * FROM rl_profiles WHERE id=?", (pid,)).fetchone()
    if not old:
        raise srv.ApiError(404, "Profilen finns inte")
    sets, vals = [], []
    for f, v in changes.items():
        if f not in PFIELDS:
            continue
        nv = _clean(f, v)
        if str(old[f] if old[f] is not None else "") == str(nv if nv is not None else ""):
            continue
        sets.append(f"{f}=?")
        vals.append(nv)
        c.execute("INSERT INTO rl_audit(profile_id, at, username, field, old, new) VALUES(?,?,?,?,?,?)",
                  (pid, srv.now(), u["username"], f, str(old[f] if old[f] is not None else "")[:2000], str(nv if nv is not None else "")[:2000]))
    if sets:
        c.execute(f"UPDATE rl_profiles SET {', '.join(sets)}, updated_at=? WHERE id=?", vals + [srv.now(), pid])
    return len(sets)


def _profile_out(r, users, owners, fnames):
    p = dict(r)
    for k in ("delivery_days", "out_days", "ring_days", "phones", "emails", "contacts", "review"):
        p[k] = _j(p[k])
    p["stop_overrides"] = _j(p["stop_overrides"], {})
    p["source"] = _j(p["source"], {})
    p["owner"] = users.get(p["owner_user_id"]) if p["owner_user_id"] else ""
    p["temp_owner"] = users.get(p["temp_owner_user_id"]) if p["temp_owner_user_id"] else ""
    p["account_manager"] = owners.get(p["customer_number"], "") if p["customer_number"] else ""
    p["form"] = fnames.get(p["form_id"], "")
    p["colors"] = color_info(p.get("color"))
    return p


def _ctxdata(c):
    users = _users(c)
    try:
        import crm
        owners = crm.owners(c)
    except Exception:
        owners = {}
    fnames = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM dl_forms")}
    return users, owners, fnames


def list_profiles(h, u):
    q = h.query
    with srv.db_lock:
        c = srv.db()
        users, owners, fnames = _ctxdata(c)
        rows = [_profile_out(r, users, owners, fnames) for r in c.execute(
            "SELECT * FROM rl_profiles WHERE active=?" + " ORDER BY sort, lower(customer_name)", (0 if q.get("inactive") else 1,))]
        ctx = delivery.Ctx(c)
    for p in rows:
        p["plan"] = delivery.plan(ctx, p)
    h.send_json({"profiles": rows, "users": [{"id": k, "name": v} for k, v in sorted(users.items(), key=lambda x: x[1].lower())],
                 "forms": [{"id": k, "name": v} for k, v in fnames.items()], "methods": METHODS, "modes": MODES, "freq": FREQ, "weekdays": WD[:5]})


def get_profile(h, u, pid):
    with srv.db_lock:
        c = srv.db()
        users, owners, fnames = _ctxdata(c)
        r = c.execute("SELECT * FROM rl_profiles WHERE id=?", (pid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Profilen finns inte")
        p = _profile_out(r, users, owners, fnames)
        p["audit"] = [dict(x) for x in c.execute("SELECT * FROM rl_audit WHERE profile_id=? ORDER BY id DESC LIMIT 100", (pid,))]
        p["contacts_log"] = [{**dict(x), "user": users.get(x["user_id"], ""), "outcome_sv": OUTCOMES.get(x["outcome"], x["outcome"])}
                             for x in c.execute("SELECT * FROM rl_contacts WHERE customer_number=? OR profile_id=? ORDER BY id DESC LIMIT 60", (p["customer_number"] or "-", pid))]
        p["tasks"] = [dict(x) for x in c.execute("SELECT * FROM rl_tasks WHERE (customer_number=? OR profile_id=?) ORDER BY id DESC LIMIT 40", (p["customer_number"] or "-", pid))]
        p["siblings"] = [{"id": x["id"], "label": x["label"], "ring_days": _j(x["ring_days"])} for x in c.execute(
            "SELECT id, label, ring_days FROM rl_profiles WHERE active=1 AND customer_number=? AND id<>?", (p["customer_number"] or "-", pid))]
        ctx = delivery.Ctx(c)
        p["plan"] = delivery.plan(ctx, p)
        p["orders"] = order_info(c, p["customer_number"], p["plan"]) if p["customer_number"] else None
    h.send_json(p)


def create_profile(h, u):
    _admin(u, "calls_profiles")
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        name = srv.txt(d, "customer_name", 200)
        cn = srv.txt(d, "customer_number", 40) or None
        if cn and not name:
            r = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (cn,)).fetchone()
            name = r[0] if r else cn
        if not name:
            raise srv.ApiError(400, "Välj kund")
        pid = c.execute("INSERT INTO rl_profiles(customer_number, customer_name, created_at, updated_at) VALUES(?,?,?,?)", (cn, name, srv.now(), srv.now())).lastrowid
        c.execute("INSERT INTO rl_audit(profile_id, at, username, field, old, new) VALUES(?,?,?,?,?,?)", (pid, srv.now(), u["username"], "skapad", "", name))
        _update(c, u, pid, {k: v for k, v in d.items() if k in PFIELDS and k not in ("customer_number", "customer_name")})
        c.commit()
    h.send_json({"ok": True, "id": pid})


def update_profile(h, u, pid):
    _admin(u, "calls_profiles")
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        n = _update(c, u, pid, d)
        c.commit()
    h.send_json({"ok": True, "changed": n})


def copy_profile(h, u, pid):
    _admin(u, "calls_profiles")
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM rl_profiles WHERE id=?", (pid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Profilen finns inte")
        cols = [k for k in r.keys() if k not in ("id", "created_at", "updated_at", "source_batch")]
        nid = c.execute(f"INSERT INTO rl_profiles({', '.join(cols)}, created_at, updated_at) VALUES({', '.join('?' * len(cols))},?,?)",
                        [r[k] for k in cols] + [srv.now(), srv.now()]).lastrowid
        c.execute("INSERT INTO rl_audit(profile_id, at, username, field, old, new) VALUES(?,?,?,?,?,?)", (nid, srv.now(), u["username"], "kopierad från", "", str(pid)))
        c.commit()
    h.send_json({"ok": True, "id": nid})


def bulk(h, u):
    _admin(u, "calls_profiles")
    d = h.body()
    ids = [int(x) for x in d.get("ids") or [] if str(x).isdigit()]
    ch = {k: v for k, v in (d.get("set") or {}).items() if k in PFIELDS}
    if not ids or not ch:
        raise srv.ApiError(400, "Välj kunder och vad som ska ändras")
    with srv.db_lock:
        c = srv.db()
        n = sum(_update(c, u, i, ch) for i in ids)
        c.commit()
    h.send_json({"ok": True, "changed": n})


def customer_search(h, u):
    q = (h.query.get("q") or "").strip()
    with srv.db_lock:
        rows = [dict(r) for r in srv.db().execute(
            "SELECT customer_number, name, city, phone, email, active FROM fx_customers WHERE name LIKE ? OR customer_number=? ORDER BY active DESC, name LIMIT 25",
            (f"%{q}%", q))] if q else []
    h.send_json({"customers": rows})


# ================================================================== Fortnox: ordrar och mönster
SPECIAL_RE = re.compile(r"l[öo]svikt|\bLV\b", re.I)
PHONE_RE = re.compile(r"\+?\d[\d\s\-–/]{6,}\d")


def is_special(p):
    """Rad för ett särskilt ärende (lösvikt, LV eller ett artikelnummer på raden) – bockas aldrig av automatiskt
    när kunden har en vanlig rad samma dag (Mattias 2026-12-04)."""
    txt = " ".join(str(p.get(k) or "") for k in ("label", "instructions", "recurring"))
    if SPECIAL_RE.search(txt):
        return True
    for m in re.finditer(r"(?<![\d:.-])\d{4,6}(?![\d:.-])", PHONE_RE.sub(" ", txt)):
        v = m.group(0)
        if len(v) == 4 and 500 <= int(v) <= 2100 and int(v[2:]) in (0, 15, 30, 45):
            continue  # ser ut som ett klockslag (1200, 0930) – inte ett artikelnummer
        return True
    return False


def _korder_docs(c, docs):
    if not docs:
        return set()
    try:
        import insikter
        marks = insikter._mark_articles(c, "korder", "korder")
    except Exception:
        marks = set()
    if not marks:
        return set()
    q = "SELECT DISTINCT doc FROM fx_order_rows WHERE doc IN (%s) AND article_number IN (%s)" % (",".join("?" * len(docs)), ",".join("?" * len(marks)))
    return {r[0] for r in c.execute(q, (*docs, *marks))}


def order_info(c, cn, plan):
    """Ordrar för kundens aktuella leverans + normalt beställningsmönster.
    Automatisk avbockning (Mattias 2026-12-04): bara en order från B2B (Vår referens = B2B) UTAN artikeln Korder räknas
    som att kunden har beställt själv. Ordrar med Korder eller registrerade av en person visas, men bockas av manuellt.
    Fortnox leveransdag = avgångsdag från fabriken, så ordern matchas mot planens avgång (inte kundens leveransdag).
    Saknas avgång i planen (stopptider inte ifyllda) räknas ordrar registrerade idag med leveransdag idag eller senare."""
    today = date.today()
    rows = [dict(r) for r in c.execute("SELECT doc, order_date, delivery_date, cancelled, total, our_ref, not_completed FROM fx_orders "
                                       "WHERE customer_number=? AND order_date >= ? ORDER BY order_date DESC", (cn, (today - timedelta(days=180)).isoformat()))]
    try:   # ordervärde exkl. moms och utan emballage – samma regel i hela systemet (Mattias 2026-12-07)
        import signage
        dv = signage.doc_values(c, [r["doc"] for r in rows])
        for r in rows:
            r["total"] = round(dv.get(r["doc"], r["total"] or 0), 2)
    except Exception:
        pass
    # Leveransdag i Fortnox = dagen ordern lämnar fabriken (avgång), inte dagen kunden får varorna (Mattias 2026-12-04)
    dd = (plan.get("departure") or "")[:10]  # bara avgången går att jämföra med Fortnox leveransdag
    ok_days = {dd} if dd else set()
    if dd and plan.get("form"):
        f = c.execute("SELECT fx_match FROM dl_forms WHERE name=?", (plan["form"],)).fetchone()
        base = date.fromisoformat(dd)
        ok_days = {delivery.shift_workdays(base, k).isoformat() if k else dd for k in delivery.fx_offsets(dict(f) if f else None)}
    for_delivery, uncertain, cancelled = [], [], []
    for r in rows:
        if r["cancelled"]:
            if r["delivery_date"] in ok_days:
                cancelled.append(r)
            continue
        if r["delivery_date"] in ok_days:
            for_delivery.append(r)
        elif not dd and r["order_date"] == today.isoformat() and today.isoformat() <= (r["delivery_date"] or "") <= (today + timedelta(days=7)).isoformat():
            for_delivery.append(r)
        elif not r["delivery_date"] and r["order_date"] >= (today - timedelta(days=3)).isoformat():
            uncertain.append(r)
    kd = _korder_docs(c, [r["doc"] for r in for_delivery])
    for r in for_delivery:
        r["korder"] = r["doc"] in kd
        r["b2b"] = (r["our_ref"] or "").strip().lower() == "b2b"
        r["auto"] = r["b2b"] and not r["korder"]
    act = [r for r in rows if not r["cancelled"]]
    dates = sorted({r["order_date"] for r in act})
    gaps = [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(dates, dates[1:]) if b > a]
    interval = sorted(gaps)[len(gaps) // 2] if gaps else None
    vals = sorted(r["total"] or 0 for r in act[:20])
    last = act[0] if act else None
    since = (today - date.fromisoformat(last["order_date"])).days if last else None
    auto = any(r["auto"] for r in for_delivery)
    status = "ordered" if auto else "registered" if for_delivery else "uncertain" if uncertain else "none"
    return {"status": status, "status_sv": {"ordered": "B2B-order finns för leveransen – bockas av automatiskt",
                                            "registered": "Order finns (korder eller registrerad av person) – bocka av själv när du kontrollerat",
                                            "uncertain": "Ny order utan leveransdatum – kontrollera", "none": "Ingen order mottagen"}[status],
            "for_delivery": for_delivery, "uncertain": uncertain, "cancelled": cancelled, "matched_on": "avgång " + dd if dd else "registrerad idag",
            "last": last, "days_since": since, "interval": interval, "median_value": vals[len(vals) // 2] if vals else None,
            "orders_180": len(act), "overdue": bool(interval and since and since > interval * 1.5), "delivery_date": dd}


_offer_cache = {"t": 0, "by": {}}


def offers(c):
    """Högst tre konkreta förslag per kund från säljanalysen (samma underlag som arbetslistan Idag)."""
    if time.time() - _offer_cache["t"] > 600:
        try:
            import worklist
            items = worklist.build(c)["items"]
            _offer_cache["by"] = {x["customer_number"]: {"offer": x["offer"][:3], "signals": [s["why"] for s in x["signals"]][:3]} for x in items}
        except Exception as e:
            print("Ringlista: förslag kunde inte beräknas:", e)
            _offer_cache["by"] = {}
        _offer_cache["t"] = time.time()
    try:  # lönsamhetssignal utan belopp (beslut d-profit-access) – bara nivån följer med, aldrig kostnad eller marginal
        import profit
        sigs, texts = profit.seller_signals(c), profit.SIGNAL_TEXT
    except Exception as e:
        print("Ringlista: lönsamhetssignal kunde inte beräknas:", e)
        sigs, texts = {}, {}
    order = {"green": 0, "yellow": 1, None: 2, "red": 3}
    for x in _offer_cache["by"].values():
        for o in x["offer"]:
            o["sig"] = sigs.get(o.get("article"))
            o["sig_sv"] = texts.get(o["sig"], "")
        x["offer"].sort(key=lambda o: order.get(o.get("sig"), 2))  # lönsamma förslag först
    return _offer_cache["by"]


# ================================================================== dagens lista
def _week_ok(p, d):
    wk = d.isocalendar()[1]
    return {"weekly": True, "biweekly": True, "odd": wk % 2 == 1, "even": wk % 2 == 0}.get(p["frequency"], True)


def _owner_today(p, d):
    if p.get("temp_owner_user_id") and (not p.get("temp_until") or p["temp_until"] >= d.isoformat()):
        return p["temp_owner_user_id"], True
    return p.get("owner_user_id"), False


def _parse_dt(s):
    try:
        return datetime.fromisoformat(str(s).replace("T", " ")[:16])
    except Exception:
        return None


WDN = ["", "måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
_carry_cache = {}


CARRY_MAX_DAYS = 5  # arbetsdagar en onådd kund som mest följer med (Mattias 2026-12-04: "max en vecka")


def _carried(c, u, day, depth=0):
    """Kunder som inte nåddes föregående arbetsdag (inte ringda, inget svar, återuppringning som inte blev av) följer med
    till nästa arbetsdag (Mattias 2026-12-04: "inte rings eller svarar på torsdag → flyttas till fredag").
    Nås kunden inte då heller följer den med dag för dag – som mest CARRY_MAX_DAYS arbetsdagar, och den släpps vid kundens
    nästa ordinarie ringdag (då står den ändå på listan). Mattias 2026-12-04: "max en vecka".
    Inte: klara, beställda, väntande, interna eller de som fått en återuppringning en senare dag."""
    pd = day - timedelta(days=1)
    for _ in range(10):
        if pd.isoweekday() <= 5 and delivery.is_workday(pd):
            break
        pd -= timedelta(days=1)
    tb = int(time.time() // 300)
    key = (pd.isoformat(), day.isoformat(), depth, tb)
    if key in _carry_cache:
        return _carry_cache[key], pd
    y_items, _ = build_day(c, u, day=pd, now=datetime.combine(pd, datetime.min.time()).replace(hour=23, minute=59),
                           carry=depth + 1 < CARRY_MAX_DAYS, _depth=depth + 1)
    out = {}
    for x in y_items:
        if x["internal"] or x["bucket"] in ("done", "ordered", "waiting"):
            continue
        cb = _parse_dt((x.get("state") or {}).get("callback_at"))
        if cb is not None and cb.date() > pd:
            continue  # återuppringning bokad en annan dag – den dagen gäller
        out[x["id"]] = x
    for k in [k for k in _carry_cache if k[3] != tb]:
        del _carry_cache[k]
    _carry_cache[key] = out
    return out, pd


def build_day(c, u=None, day=None, now=None, carry=True, _depth=0):
    ctx = delivery.Ctx(c, now)
    now = ctx.now
    day = day or ctx.today
    users, owners, fnames = _ctxdata(c)
    profs = [_profile_out(r, users, owners, fnames) for r in c.execute("SELECT * FROM rl_profiles WHERE active=1")]
    states = {}
    for r in c.execute("SELECT * FROM rl_state WHERE dkey >= ?", ((day - timedelta(days=14)).isoformat(),)):
        states[(r["profile_id"], r["dkey"])] = dict(r)
    claims_exp = (now - timedelta(minutes=CLAIM_MIN)).isoformat(sep=" ")
    instr = defaultdict(list)
    for r in c.execute("SELECT * FROM rl_tasks WHERE direction='to_defekt' AND status='open'"):
        if not r["until"] or r["until"] >= day.isoformat():
            instr[r["customer_number"] or f"p{r['profile_id']}"].append({"id": r["id"], "text": r["text"], "from": users.get(r["from_user_id"], "")})
    offs = offers(c)
    carried, carried_day = _carried(c, u, day, _depth) if carry else ({}, None)
    items = []
    for p in profs:
        if p["paused_until"] and p["paused_until"] >= day.isoformat():
            continue
        pl = delivery.plan(ctx, p) if not p["internal"] else {"status": "unknown", "missing": [], "warnings": [], "stops": []}
        dkey = pl.get("delivery_date") or f"R{day.isoformat()}"
        st = states.get((p["id"], dkey), {})
        dl = _parse_dt(pl.get("deadline"))
        ring_today = day.isoweekday() in p["ring_days"] and _week_ok(p, day)
        due_today = dl is not None and dl.date() == day and p["contact_mode"] == "every"
        cb = _parse_dt(st.get("callback_at"))
        cb_today = cb is not None and cb.date() == day
        carried_today = (p["id"] in carried and not ring_today
                         and (p.get("created_at") or "")[:10] <= carried_day.isoformat())  # bara kunder som fanns i appen den dagen
        if not (ring_today or due_today or cb_today or carried_today):
            continue
        if ring_today and dl and dl.date() < day:  # leveransen ringdagen gällde har redan passerat orderstopp
            pl.setdefault("warnings", []).append("Orderstoppet för nästa leverans har redan passerat")
        reasons, score = [], 40
        if carried_today:
            y = carried[p["id"]]
            why = "inget svar" if (y.get("state") or {}).get("outcome") == "no_answer" or y["bucket"] == "callback" else "inte ringd"
            c_from = y.get("carried") or WDN[carried_day.isoweekday()]  # ursprungliga ringdagen om kunden följt med flera dagar
            reasons.append(f"Från {c_from} – {why}")
            score += 15
        oi = order_info(c, p["customer_number"], pl) if p["customer_number"] else {"status": "none", "status_sv": "Ingen Fortnox-kund kopplad", "for_delivery": [], "uncertain": [], "overdue": False}
        rem = pl.get("remaining_min")
        cbm = int((_parse_dt(pl["contact_by"]) - now).total_seconds() // 60) if pl.get("contact_by") else None
        if cbm is not None:
            if cbm <= 0:
                score += 45
                reasons.append(f"Ring senast {pl['contact_by'][11:16]} har passerat – orderstopp {pl['deadline'][11:16]}")
            elif cbm <= 120:
                score += round(35 * (1 - cbm / 120))
                reasons.append(f"{cbm} min kvar till ring-senast ({pl['contact_by'][11:16]})")
        if p["call_time"]:
            ct = datetime.combine(day, datetime.strptime(p["call_time"], "%H:%M").time())
            diff = (ct - now).total_seconds() / 60
            if -15 <= diff <= 15:
                score += 25
                reasons.append(f"Önskad ringtid nu ({p['call_time']})")
            elif diff > 15:
                score -= min(30, 10 + diff / 10)
                reasons.append(f"Önskad ringtid {p['call_time']}")
            else:
                score += 10
                reasons.append(f"Önskad ringtid {p['call_time']} har passerat")
        if cb and cb <= now:
            score += 30
            reasons.append(f"Återuppringning {cb:%H:%M}")
        if st.get("attempts"):
            score -= 5 * st["attempts"]
            reasons.append(f"{st['attempts']} försök utan svar")
        if p["contact_mode"] != "every" or p["method"] in ("customer_email", "b2b", "self"):
            if cbm is None or cbm > 90:
                score -= 25
                reasons.append("Beställer normalt själv")
        if oi.get("overdue"):
            score += 8
            reasons.append(f"Har inte beställt på {oi['days_since']} dagar (brukar {oi['interval']})")
        key = p["customer_number"] or f"p{p['id']}"
        if instr.get(key):
            score += 5
            reasons.append("Instruktion från kundansvarig")
        # fack
        status = st.get("status", "open")
        if status == "done":
            bucket = "done"
        elif oi["status"] == "ordered" and status != "waiting":
            bucket = "ordered"
        elif pl.get("status") in ("urgent", "passed") or (cbm is not None and cbm <= 0):
            bucket = "risk"
        elif cb and cb > now:
            bucket = "callback"
        elif status == "waiting" or (p["method"] in ("customer_email", "b2b", "self") and (cbm is None or cbm > 60)):
            bucket = "waiting"
        elif p["method"] == "sms":
            bucket = "sms"
        elif p["method"] == "email_out":
            bucket = "email"
        elif p["call_time"] and datetime.combine(day, datetime.strptime(p["call_time"], "%H:%M").time()) > now + timedelta(minutes=30):
            bucket = "later"
        else:
            bucket = "now"
        if p["internal"]:
            bucket = "internal"
        own, temp = _owner_today(p, day)
        ass = st.get("assignee_user_id") or own
        claimed = st.get("claimed_by") if st.get("claimed_at") and st["claimed_at"] >= claims_exp else None
        items.append({"id": p["id"], "dkey": dkey, "customer_number": p["customer_number"], "customer": p["customer_name"], "label": p["label"],
                      "row": (p.get("source") or {}).get("row"), "_special": is_special(p), "carried": c_from if carried_today else "",
                      "internal": bool(p["internal"]), "phones": p["phones"], "emails": p["emails"], "contacts": p["contacts"], "method": p["method"],
                      "method_sv": METHODS.get(p["method"]), "method_fallback": p["method_fallback"], "call_time": p["call_time"], "alt_times": p["alt_times"],
                      "avoid": p["avoid"], "instructions": p["instructions"], "recurring": p["recurring"], "form": p["form"], "terminal": p["terminal"],
                      "account_manager": p["account_manager"], "owner": users.get(ass, "") if ass else "", "owner_id": ass, "temp_owner": temp,
                      "plan": pl, "orders": oi, "state": {**st, "status": status}, "bucket": bucket, "score": max(0, min(100, round(score))),
                      "reasons": reasons, "claimed_by": claimed, "claimed_name": users.get(claimed, "") if claimed else "",
                      "seller_instructions": instr.get(key, []), "offers": offs.get(p["customer_number"], {}) if p["customer_number"] else {},
                      "review": p["review"], "color": p["color"], "colors": [ci for ci in color_info(p["color"]) if ci["lasting"]]})
    order = {"risk": 0, "now": 1, "callback": 2, "later": 3, "sms": 4, "email": 5, "waiting": 6, "ordered": 7, "internal": 8, "done": 9}
    items.sort(key=lambda x: (order[x["bucket"]], -x["score"], x["call_time"] or "99"))
    # interna uppgifter (t.ex. Norrmejerier "när alla mejeriet är klar") – visa hur många av distributionens kunder som återstår
    for it in items:
        if it["internal"]:
            same = [x for x in items if not x["internal"] and x["form"] and x["form"] == it["form"] and x["bucket"] not in ("done",)]
            it["reasons"] = [f"{len(same)} kunder i {it['form'] or 'samma distribution'} återstår" if same else "Alla kunder klara – dags nu"]
            if not same and it["bucket"] != "done":
                it["bucket"] = "now"
    # samma kund flera gånger samma dag = olika ärenden (t.ex. delidisk, packad chark, lägga in order) – visa vad som skiljer dem
    cnt = Counter((x["customer"] or "").lower() for x in items)
    for it in items:
        if cnt[(it["customer"] or "").lower()] > 1 and not it["label"]:
            note = re.sub(r"\s+", " ", (it.get("instructions") or it.get("recurring") or "")).strip()
            it["hint"] = (note[:48] + "…" if len(note) > 48 else note) or (f"Excel-rad {it['row']}" if it.get("row") else "")
    # Två rader för samma kund samma dag: en B2B-order bockar bara av den vanliga raden – inte raden för lösvikt/LV/artikelnummer
    # (kundens övriga rader räknas även om de inte står på dagens lista – t.ex. redan avbockade)
    normal_cn = {p["customer_number"] for p in profs if p["customer_number"] and not p["internal"] and not is_special(p)}
    for x in items:
        if x["customer_number"] in normal_cn and not x["internal"]:
            if x["_special"] and x["bucket"] == "ordered":
                x["bucket"] = "risk" if x["plan"].get("status") in ("urgent", "passed") else "now"
                x["reasons"].insert(0, "Särskild rad (lösvikt/LV/artikel) – B2B-ordern bockar inte av den, kontrollera själv")
    for it in items:
        it.pop("_special", None)
    return items, ctx


def countdown(items, ctx):
    """Orderstopp idag per leveransform: tid kvar, berörda, klara, återstår, risk (även arbetsbelastning)."""
    groups = {}
    for it in items:
        pl = it["plan"]
        if not pl.get("deadline") or pl["deadline"][:10] != ctx.today.isoformat():
            continue
        k = (it["form"] or "–", pl["deadline"][11:16], it["terminal"] if False else "")
        g = groups.setdefault(k, {"form": k[0], "time": k[1], "deadline": pl["deadline"], "customers": 0, "done": 0, "ordered": 0, "callbacks": 0, "remaining": 0})
        g["customers"] += 1
        if it["bucket"] == "done":
            g["done"] += 1
        elif it["bucket"] == "ordered":
            g["ordered"] += 1
        else:
            g["remaining"] += 1
            if it["bucket"] == "callback":
                g["callbacks"] += 1
    out = []
    for g in groups.values():
        dl = _parse_dt(g["deadline"])
        rem = int((dl - ctx.now).total_seconds() // 60)
        need = g["remaining"] * 4  # beräknad tidsåtgång: 4 min per återstående kund (uppskattning)
        g["remaining_min"] = rem
        g["work_min"] = need
        g["status"] = "closed" if rem < 0 else ("red" if (rem <= ctx.urgent and g["remaining"]) or need > rem else "yellow" if rem <= ctx.warn and g["remaining"] else "green")
        g["progress"] = round((g["done"] + g["ordered"]) / g["customers"] * 100) if g["customers"] else 100
        out.append(g)
    out.sort(key=lambda g: g["deadline"])
    return out


def today_view(h, u):
    scope = h.query.get("scope", "mine")
    with srv.db_lock:
        c = srv.db()
        items, ctx = build_day(c, u)
        ps = _perms(u)
        _daylog(c, items, ctx)
        c.commit()
        last_sync = srv.get_setting("fx_last_sync", "")
    try:   # öppna reklamationer och avvikelser märks på kunden (etapp 6) – ordningen i listan ändras inte
        import arenden
        with srv.db_lock:
            oc = arenden.open_by_customer(srv.db())
        for x in items:
            cs = oc.get(x.get("customer_number")) or []
            x["cases"] = [{"id": y["id"], "text": f"{y['kind_sv']}: {y['reason_sv']}", "owner": y["owner"], "follow_up": y["follow_up"], "overdue": y["overdue"]} for y in cs]
    except Exception:
        pass
    if scope == "mine":
        mine = [x for x in items if x["owner_id"] in (None, u["id"])]
    else:
        mine = items
    with srv.db_lock:
        n_prof = srv.db().execute("SELECT COUNT(*) FROM rl_profiles WHERE active=1").fetchone()[0]
    h.send_json({"items": mine, "all_count": len(items), "profiles": n_prof, "weekday": ctx.today.isoweekday(), "countdown": countdown(items, ctx), "now": ctx.now.isoformat(sep=" "),
                 "me": u["id"], "admin": bool({"calls_admin", "manage_users"} & ps), "last_sync": last_sync, "outcomes": OUTCOMES,
                 "task_kinds": TASK_KINDS, "margin": ctx.margin,
                 "counts": dict(Counter(x["bucket"] for x in items)),
                 "users": [{"id": k, "name": v} for k, v in sorted(_users(srv.db()).items(), key=lambda x: x[1].lower())]})


def _daylog(c, items, ctx):
    real = [x for x in items if not x["internal"]]
    planned = len(real)
    done = sum(1 for x in real if x["bucket"] in ("done", "ordered"))
    ob = sum(1 for x in real if x["bucket"] == "ordered")
    missed = 0
    for x in real:  # orderstopp passerat utan att kunden är klar → markeras som missat (för statistiken)
        if x["plan"].get("status") == "passed" and x["bucket"] not in ("done", "ordered"):
            missed += 1
            c.execute("INSERT INTO rl_state(profile_id, dkey, missed, deadline) VALUES(?,?,1,?) ON CONFLICT(profile_id, dkey) DO UPDATE SET missed=1, deadline=excluded.deadline",
                      (x["id"], x["dkey"], x["plan"].get("deadline")))
    c.execute("INSERT INTO rl_daylog(day, planned, done, ordered_before, missed) VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
              "planned=MAX(planned, excluded.planned), done=excluded.done, ordered_before=excluded.ordered_before, missed=excluded.missed",
              (ctx.today.isoformat(), planned, done, ob, missed))


def _state(c, pid, dkey):
    c.execute("INSERT INTO rl_state(profile_id, dkey) VALUES(?,?) ON CONFLICT(profile_id, dkey) DO NOTHING", (pid, dkey))
    return dict(c.execute("SELECT * FROM rl_state WHERE profile_id=? AND dkey=?", (pid, dkey)).fetchone())


def claim(h, u, pid):
    d = h.body()
    act = d.get("action", "claim")
    dkey = srv.txt(d, "dkey", 20)
    if not dkey:
        raise srv.ApiError(400, "dkey saknas")
    with srv.db_lock:
        c = srv.db()
        st = _state(c, pid, dkey)
        exp = (datetime.now() - timedelta(minutes=CLAIM_MIN)).isoformat(sep=" ")[:19]
        if act == "claim":
            if st["claimed_by"] and st["claimed_by"] != u["id"] and (st["claimed_at"] or "") >= exp:
                raise srv.ApiError(409, f"Hanteras redan av {_users(c).get(st['claimed_by'], 'en kollega')}")
            c.execute("UPDATE rl_state SET claimed_by=?, claimed_at=? WHERE profile_id=? AND dkey=?", (u["id"], srv.now(), pid, dkey))
        elif act == "release":
            c.execute("UPDATE rl_state SET claimed_by=NULL, claimed_at=NULL WHERE profile_id=? AND dkey=? AND (claimed_by=? OR ?)",
                      (pid, dkey, u["id"], 1 if {"calls_admin", "manage_users"} & _perms(u) else 0))
        elif act in ("handover", "assign"):
            to = int(d.get("to_user") or 0) or None
            c.execute("UPDATE rl_state SET assignee_user_id=?, claimed_by=NULL, claimed_at=NULL WHERE profile_id=? AND dkey=?", (to, pid, dkey))
            if to and to != u["id"]:
                try:
                    import notify
                    un = c.execute("SELECT username FROM users WHERE id=?", (to,)).fetchone()
                    nm = c.execute("SELECT customer_name FROM rl_profiles WHERE id=?", (pid,)).fetchone()
                    notify.notify("sales", f"Ringlista: {nm[0] if nm else 'kund'} har lämnats över till dig", d.get("note") or "", "normal", perm=None,
                                  owner=un[0] if un else None, link="/#calls", dedup_key=f"rl:handover:{pid}:{dkey}:{to}", c=c)
                except Exception as e:
                    print("Notis kunde inte skapas:", e)
        elif act != "open":
            raise srv.ApiError(400, "Okänd åtgärd")
        c.commit()
        if act in ("claim", "open"):  # säljaren öppnade kunden i dagens lista → säljaraktivitet (en rad per kund och dag)
            import saljaktivitet
            cn = c.execute("SELECT customer_number FROM rl_profiles WHERE id=?", (pid,)).fetchone()
            saljaktivitet.log_open(c, u, pid, cn[0] if cn else "")
    h.send_json({"ok": True})


def take_next(h, u):
    with srv.db_lock:
        c = srv.db()
        items, ctx = build_day(c, u)
        cand = [x for x in items if x["bucket"] in ("risk", "now") and not x["internal"] and (not x["claimed_by"] or x["claimed_by"] == u["id"])
                and x["owner_id"] in (None, u["id"])]
        if not cand:
            return h.send_json({"item": None, "message": "Ingen kund att ta just nu"})
        x = cand[0]
        _state(c, x["id"], x["dkey"])
        c.execute("UPDATE rl_state SET claimed_by=?, claimed_at=? WHERE profile_id=? AND dkey=?", (u["id"], srv.now(), x["id"], x["dkey"]))
        c.commit()
        import saljaktivitet
        saljaktivitet.log_open(c, u, x["id"], x.get("customer_number") or "")
    h.send_json({"item": x})


def _callback_at(v, day_now, p_ring_days):
    now = day_now
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or str(v).isdigit():
        return now + timedelta(minutes=int(v))
    if v == "lunch":
        t = now.replace(hour=13, minute=0)
        return t if t > now else now + timedelta(minutes=30)
    if v == "next":
        d = now.date() + timedelta(days=1)
        for _ in range(14):
            if d.isoweekday() in (p_ring_days or [1, 2, 3, 4, 5]) and delivery.is_workday(d):
                break
            d += timedelta(days=1)
        return datetime.combine(d, now.time().replace(hour=9, minute=0))
    dt = _parse_dt(v)
    if not dt:
        raise srv.ApiError(400, "Ogiltig tid för återuppringning")
    return dt


def register(h, u, pid):
    """Registrera kontaktresultat. Skapar uppföljning till kundansvarig vid behov. Ingen order skickas till Fortnox."""
    d = h.body()
    out = d.get("outcome")
    if out not in OUTCOMES:
        raise srv.ApiError(400, "Välj resultat")
    dkey = srv.txt(d, "dkey", 20)
    now = datetime.now().replace(second=0, microsecond=0)
    warn = []
    with srv.db_lock:
        c = srv.db()
        p = c.execute("SELECT * FROM rl_profiles WHERE id=?", (pid,)).fetchone()
        if not p:
            raise srv.ApiError(404, "Profilen finns inte")
        st = _state(c, pid, dkey)
        cb = None
        if out in ("callback", "other_day", "no_answer") or d.get("callback"):
            cb = _callback_at(d.get("callback") if d.get("callback") not in (None, "") else (30 if out == "no_answer" else None), now, _j(p["ring_days"]))
            if out in ("callback", "other_day") and not cb:
                raise srv.ApiError(400, "Välj när kunden ska kontaktas igen")
        if cb:
            ctx = delivery.Ctx(c, now)
            prof = _profile_out(p, {}, {}, {})
            pl = delivery.plan(ctx, prof)
            if pl.get("deadline") and cb > _parse_dt(pl["deadline"]):
                warn.append(f"Återuppringningen {cb:%H:%M} ligger efter orderstoppet ({pl['deadline'][11:16]}).")
        answered = 0 if out == "no_answer" else (1 if out in CALLED else None)
        c.execute("INSERT INTO rl_contacts(profile_id, customer_number, dkey, at, weekday, hhmm, user_id, outcome, method, answered, available, callback_at, "
                  "order_value, duration_s, contact_person, pitched, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, p["customer_number"], dkey, now.isoformat(sep=" "), now.isoweekday(), now.strftime("%H:%M"), u["id"], out,
                   srv.txt(d, "method", 20) or ("phone" if out in CALLED else out.replace("_sent", "")), answered,
                   1 if out in ("order", "no_order") else (0 if out in ("callback", "other_day") else None),
                   cb.isoformat(sep=" ") if cb else None, float(d["order_value"]) if str(d.get("order_value") or "").replace(".", "", 1).isdigit() else None,
                   int(d["duration_s"]) if str(d.get("duration_s") or "").isdigit() and 0 < int(d["duration_s"]) < 3600 else None,
                   srv.txt(d, "contact_person", 120), 1 if d.get("pitched") else 0, srv.txt(d, "note", 2000)))
        if out in FINAL:
            c.execute("UPDATE rl_state SET status='done', outcome=?, done_by=?, done_at=?, claimed_by=NULL, claimed_at=NULL, callback_at=NULL WHERE profile_id=? AND dkey=?",
                      (out, u["id"], srv.now(), pid, dkey))
        elif out in ("email_sent", "sms_sent"):
            c.execute("UPDATE rl_state SET status='waiting', outcome=?, claimed_by=NULL, claimed_at=NULL WHERE profile_id=? AND dkey=?", (out, pid, dkey))
        else:
            c.execute("UPDATE rl_state SET status='open', outcome=?, callback_at=?, attempts=attempts+?, claimed_by=NULL, claimed_at=NULL WHERE profile_id=? AND dkey=?",
                      (out, cb.isoformat(sep=" ") if cb else None, 1 if out == "no_answer" else 0, pid, dkey))
        task = d.get("task")
        if task and (task.get("text") or "").strip():
            _make_task(c, u, "to_seller", p["customer_number"], pid, task.get("kind") or "other", task["text"])
        c.commit()
    h.send_json({"ok": True, "warnings": warn})


def _make_task(c, u, direction, cn, pid, kind, text, until=None):
    seller = ""
    to_user = None
    try:
        import crm
        seller = crm.owners(c).get(cn, "") if cn else ""
        r = c.execute("SELECT user_id FROM crm_sellers WHERE name=?", (seller,)).fetchone() if seller else None
        to_user = r[0] if r and r[0] else None
    except Exception:
        pass
    tid = c.execute("INSERT INTO rl_tasks(direction, customer_number, profile_id, kind, text, from_user_id, to_seller, to_user_id, status, until, created_at, source) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (direction, cn, pid, kind if kind in TASK_KINDS else "other", text[:2000], u["id"],
                                                        seller if direction == "to_seller" else "", to_user if direction == "to_seller" else None, "open", until, srv.now(), "ringlista")).lastrowid
    if direction == "to_seller":
        try:
            import notify
            un = c.execute("SELECT username FROM users WHERE id=?", (to_user,)).fetchone() if to_user else None
            nm = c.execute("SELECT customer_name FROM rl_profiles WHERE id=?", (pid,)).fetchone() if pid else None
            notify.notify("sales", f"Uppföljning: {nm[0] if nm else cn} – {TASK_KINDS.get(kind, 'Övrigt').lower()}", text[:300], "normal",
                          perm=None if un else "calls_admin", owner=un[0] if un else None, link="/ringlista#uppfoljning", dedup_key=f"rl:task:{tid}", c=c)
        except Exception as e:
            print("Notis kunde inte skapas:", e)
    return tid


def tasks_list(h, u):
    with srv.db_lock:
        c = srv.db()
        users = _users(c)
        names = {r["customer_number"]: r["customer_name"] for r in c.execute("SELECT customer_number, customer_name FROM rl_profiles WHERE customer_number IS NOT NULL")}
        rows = [{**dict(r), "from": users.get(r["from_user_id"], ""), "customer": names.get(r["customer_number"], r["customer_number"] or ""),
                 "kind_sv": TASK_KINDS.get(r["kind"], r["kind"])} for r in c.execute("SELECT * FROM rl_tasks ORDER BY status='open' DESC, id DESC LIMIT 400")]
    h.send_json({"tasks": rows, "kinds": TASK_KINDS})


def task_add(h, u):
    d = h.body()
    direction = d.get("direction") if d.get("direction") in ("to_seller", "to_defekt") else "to_seller"
    if not (d.get("text") or "").strip():
        raise srv.ApiError(400, "Skriv vad det gäller")
    with srv.db_lock:
        c = srv.db()
        tid = _make_task(c, u, direction, srv.txt(d, "customer_number", 40) or None, int(d["profile_id"]) if str(d.get("profile_id") or "").isdigit() else None,
                         d.get("kind") or "other", srv.txt(d, "text", 2000), srv.txt(d, "until", 10) or None)
        c.commit()
    h.send_json({"ok": True, "id": tid})


def task_done(h, u, tid):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        st = "done" if d.get("status", "done") == "done" else "open"
        c.execute("UPDATE rl_tasks SET status=?, done_at=?, done_by=? WHERE id=?", (st, srv.now() if st == "done" else None, u["id"] if st == "done" else None, tid))
        if st == "done":
            try:
                import notify
                notify.resolve(f"rl:task:{tid}", "uppgiften är klar", c=c)
            except Exception:
                pass
        c.commit()
    h.send_json({"ok": True})


# ================================================================== analys och förslag (godkänns av människa)
def suggestions(h, u):
    with srv.db_lock:
        c = srv.db()
        users, owners, fnames = _ctxdata(c)
        profs = {r["id"]: _profile_out(r, users, owners, fnames) for r in c.execute("SELECT * FROM rl_profiles WHERE active=1")}
        cons = [dict(r) for r in c.execute("SELECT * FROM rl_contacts WHERE at >= ?", ((date.today() - timedelta(days=120)).isoformat(),))]
        ctx = delivery.Ctx(c)
        out = []
        byp = defaultdict(list)
        for x in cons:
            byp[x["profile_id"]].append(x)
        for pid, xs in byp.items():
            p = profs.get(pid)
            if not p:
                continue
            calls = [x for x in xs if x["answered"] is not None]
            # bästa ringtid (halvtimmar)
            if len(calls) >= 6:
                b = defaultdict(lambda: [0, 0])
                for x in calls:
                    hh, mm = x["hhmm"].split(":")
                    k = f"{hh}:{'00' if int(mm) < 30 else '30'}"
                    b[k][0] += 1
                    b[k][1] += x["answered"] or 0
                best = max(((k, v[1] / v[0], v[0]) for k, v in b.items() if v[0] >= 3), key=lambda t: t[1], default=None)
                cur = p["call_time"][:3] + ("00" if p["call_time"] and int(p["call_time"][3:]) < 30 else "30") if p["call_time"] else None
                cr = b[cur][1] / b[cur][0] if cur in b and b[cur][0] else None
                if best and cr is not None and best[1] - cr >= .25 and best[0] != cur:
                    conf = "hög" if len(calls) >= 15 else "medel" if len(calls) >= 10 else "låg"
                    out.append({"kind": "time", "profile_id": pid, "customer": p["customer_name"], "title": f"Flytta ringtiden från {p['call_time']} till ca {best[0]}",
                                "basis": f"{len(calls)} samtal senaste 120 dagarna. Svar {round(cr * 100)} % kl {cur}, {round(best[1] * 100)} % kl {best[0]} ({best[2]} samtal). Tillförlitlighet: {conf}.",
                                "change": {"call_time": best[0]}, "note": "Kundens uttryckliga önskemål och orderstoppet väger tyngre – kontrollera innan du godkänner."})
            done = [x for x in xs if x["outcome"] in FINAL]
            selfo = [x for x in done if x["outcome"] in ("already_ordered", "done")]
            if len(done) >= 4 and len(selfo) / len(done) >= .75 and p["contact_mode"] == "every":
                out.append({"kind": "self", "profile_id": pid, "customer": p["customer_name"], "title": "Behöver troligen inte ringas inför varje leverans",
                            "basis": f"{len(selfo)} av {len(done)} senaste leveranserna hade kunden redan beställt eller inget samtal behövdes.",
                            "change": {"contact_mode": "deviation"}, "note": "Kunden kontrolleras fortfarande före orderstopp och ringas om ingen order kommit."})
            na = [x for x in xs if x["outcome"] == "no_answer"]
            if len(na) >= 4 and len(na) / max(1, len(calls)) >= .5:
                out.append({"kind": "method", "profile_id": pid, "customer": p["customer_name"], "title": "Prova SMS eller e-post i förväg",
                            "basis": f"{len(na)} av {len(calls)} samtal utan svar.", "change": {"method": "sms", "method_fallback": "phone"}, "note": ""})
        for p in profs.values():
            pl = delivery.plan(ctx, p)
            for w in pl.get("warnings", []):
                if "Önskad ringtid" in w:
                    out.append({"kind": "deadline", "profile_id": p["id"], "customer": p["customer_name"], "title": "Ringtiden ligger för nära orderstoppet",
                                "basis": w, "change": None, "note": "Ändras inte automatiskt."})
        # arbetsbelastning per veckodag
        load = Counter(d for p in profs.values() if not p["internal"] for d in p["ring_days"])
        if load:
            avg = sum(load.values()) / max(1, len(load))
            hi = [d for d, n in load.items() if n > avg * 1.3]
            lo = [d for d, n in load.items() if n < avg * .7]
            if hi and lo:
                out.append({"kind": "load", "profile_id": None, "customer": "", "title": f"Ojämn arbetsbelastning: {', '.join(WD[d - 1] for d in hi)} har många kunder",
                            "basis": "Kunder per ringdag: " + ", ".join(f"{WD[d - 1]} {load[d]}" for d in sorted(load)) + f". Lättast: {', '.join(WD[d - 1] for d in lo)}.",
                            "change": None, "note": "Flytta bara kunder vars leverans och orderstopp tillåter det (veckovyn kontrollerar reglerna)."})
        # stabila beställningsmönster → förslag på ordermall (inga ordrar skapas)
        for p in profs.values():
            if not p["customer_number"]:
                continue
            docs = [r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE customer_number=? AND cancelled=0 ORDER BY order_date DESC LIMIT 4", (p["customer_number"],))]
            if len(docs) < 4:
                continue
            sets = [frozenset(r[0] for r in c.execute("SELECT article_number FROM fx_order_rows WHERE doc=? AND article_number<>''", (dd,))) for dd in docs]
            if all(sets) and all(len(s & sets[0]) / len(s | sets[0]) >= .8 for s in sets[1:]):
                out.append({"kind": "template", "profile_id": p["id"], "customer": p["customer_name"], "title": "Stabilt beställningsmönster – kandidat för ordermall",
                            "basis": f"De senaste 4 ordrarna innehåller nästan samma {len(sets[0])} artiklar.", "change": None,
                            "note": "Ordermallar skapas först när ordermodulen är klar. Inga ordrar skapas automatiskt."})
                if sum(1 for x in out if x["kind"] == "template") >= 15:
                    break
    seen = set()
    out = [x for x in out if not ((x["kind"], x["profile_id"]) in seen or seen.add((x["kind"], x["profile_id"])))]
    h.send_json({"suggestions": out, "contacts_analyzed": len(cons)})


PREP_SYSTEM = ("Du hjälper personalen på orderkontoret på ett charkuteri i Norrbotten att förbereda ett kort orderupptagningssamtal med en butik. "
               "Använd ENDAST uppgifterna i underlaget – hitta aldrig på produkter, priser, kampanjer eller överenskommelser. Saknas något, säg det. "
               "Svara ENDAST med JSON: {\"sammanfattning\": str (max 2 meningar), \"tre_bästa\": [{\"produkt\": str, \"varför\": str (kort, säljbart), \"underlag\": str (vilken uppgift i underlaget)}] (högst 3), "
               "\"samtalspunkter\": [str] (högst 4, korta), \"till_kundansvarig\": str|null (större frågor om sortiment/kampanj som bör lämnas över)}. Svenska, kort.")


def _prep_facts(c, p):
    import insikter
    det = insikter._customer_detail(c, p["customer_number"])
    today = date.today()
    items = det.get("items") or []
    due = []
    for i in items[:40]:
        try:
            last = date.fromisoformat(str(i.get("last"))[:10])
        except ValueError:
            continue
        if i.get("times", 0) >= 4 and det.get("interval") and (today - last).days >= det["interval"] * 1.5:
            due.append({"produkt": i["name"], "senast": i["last"], "gånger_12_mån": i["times"]})
    notes = [r["note"] for r in c.execute("SELECT note FROM rl_contacts WHERE customer_number=? AND note<>'' ORDER BY id DESC LIMIT 3", (p["customer_number"],))]
    instr = [r["text"] for r in c.execute("SELECT text FROM rl_tasks WHERE direction='to_defekt' AND status='open' AND customer_number=?", (p["customer_number"],))]
    return {"kund": det.get("customer") or p["customer_name"], "avdelning": p.get("label") or "",
            "brukar_köpa": [{"produkt": i["name"], "gånger_12_mån": i["times"], "senast": i["last"]} for i in sorted(items, key=lambda x: -x.get("times", 0))[:8]],
            "senaste_order": det.get("last"), "normalt_orderintervall_dagar": det.get("interval"),
            "försäljning_90d_mot_90d_innan_kr": [det.get("recent"), det.get("prev")], "samma_90d_förra_året_kr": det.get("ly"),
            "slutat_köpa": [{"produkt": s["name"], "senast": s["last"], "brukade_var_dag": s.get("interval")} for s in (det.get("stopped") or [])[:5]],
            "brukar_beställa_men_ej_på_länge": due[:5],
            "köptes_förra_året_vid_denna_tid": [{"produkt": s["name"], "antal": s.get("ly_qty")} for s in (det.get("seasonal") or [])[:5]],
            "aldrig_köpt_men_liknande_butiker_köper": [{"produkt": s["name"], "antal_liknande_kunder": s.get("buyers")} for s in (det.get("suggest") or [])[:5]],
            "aktuella_kampanjer": "Inga kampanjer är registrerade i systemet ännu", "klipperbjudanden": "Inga registrerade ännu",
            "återkommande_beställning": p.get("recurring") or "", "instruktioner_från_kundansvarig": instr, "senaste_anteckningar": notes}


def prepare(h, u, pid):
    """AI-förberedelse inför samtal: verifierat underlag ur Fortnox-ordrarna + högst tre förslag. Inga kontaktuppgifter skickas till AI."""
    force = bool(h.body().get("force"))
    day = date.today().isoformat()
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM rl_profiles WHERE id=?", (pid,)).fetchone()
        if not r:
            raise srv.ApiError(404, "Profilen finns inte")
        p = dict(r)
        if not p["customer_number"]:
            raise srv.ApiError(400, "Kunden är inte kopplad till Fortnox – koppla den först")
        if not force:
            x = c.execute("SELECT data FROM rl_ai WHERE profile_id=? AND day=?", (pid, day)).fetchone()
            if x:
                return h.send_json({**json.loads(x[0]), "cached": True})
        facts = _prep_facts(c, p)
    out = {"facts": facts, "ai": None, "error": None, "at": srv.now()}
    try:
        import insikter
        txt = insikter._ai_call("Underlag (JSON):\n" + json.dumps(facts, ensure_ascii=False), 900, PREP_SYSTEM)
        out["ai"] = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except srv.ApiError as e:
        out["error"] = e.msg
    except Exception as e:
        out["error"] = f"AI-svaret kunde inte tolkas ({e}). Underlaget visas ändå."
    if out["ai"]:
        with srv.db_lock:
            c = srv.db()
            c.execute("INSERT INTO rl_ai(profile_id, day, data, at) VALUES(?,?,?,?) ON CONFLICT(profile_id, day) DO UPDATE SET data=excluded.data, at=excluded.at",
                      (pid, day, json.dumps(out, ensure_ascii=False), srv.now()))
            c.commit()
    h.send_json(out)


def stats(h, u):
    days = int(h.query.get("days") or 30)
    since = (date.today() - timedelta(days=days)).isoformat()
    prev = (date.today() - timedelta(days=days * 2)).isoformat()
    with srv.db_lock:
        c = srv.db()
        cons = [dict(r) for r in c.execute("SELECT * FROM rl_contacts WHERE at >= ?", (prev,))]
        dl = [dict(r) for r in c.execute("SELECT * FROM rl_daylog WHERE day >= ? ORDER BY day", (prev,))]
        tasks = c.execute("SELECT COUNT(*) FROM rl_tasks WHERE direction='to_seller' AND created_at >= ? AND source<>'import'", (since,)).fetchone()[0]
        missed = c.execute("SELECT COUNT(*) FROM rl_state WHERE missed=1 AND dkey >= ?", (since,)).fetchone()[0]

    def calc(cs, ds):
        calls = [x for x in cs if x["answered"] is not None]
        groups = defaultdict(list)
        for x in cs:
            groups[(x["profile_id"], x["dkey"])].append(x)
        first = [sorted(v, key=lambda x: x["at"])[0] for v in groups.values()]
        first_calls = [x for x in first if x["answered"] is not None]
        ov = [x["order_value"] for x in cs if x["order_value"]]
        return {"planned": sum(d["planned"] or 0 for d in ds), "contacts": len(groups), "calls": len(calls),
                "first_answer_pct": round(sum(1 for x in first_calls if x["answered"]) / len(first_calls) * 100) if first_calls else None,
                "callbacks": sum(1 for x in cs if x["outcome"] in ("callback", "other_day")), "no_answer": sum(1 for x in cs if x["outcome"] == "no_answer"),
                "already_ordered": sum(1 for x in cs if x["outcome"] == "already_ordered"),
                "avoided": sum(1 for x in cs if x["outcome"] == "done"), "orders": sum(1 for x in cs if x["outcome"] == "order"),
                "order_value": round(sum(ov)), "avg_order": round(sum(ov) / len(ov)) if ov else None,
                "value_per_contact": round(sum(ov) / len(groups)) if groups else None,
                "attempts_per_customer": round(sum(len(v) for v in groups.values()) / len(groups), 2) if groups else None,
                "pitched": sum(1 for x in cs if x["pitched"])}
    cur = calc([x for x in cons if x["at"] >= since], [d for d in dl if d["day"] >= since])
    old = calc([x for x in cons if x["at"] < since], [d for d in dl if d["day"] < since])
    hours = defaultdict(lambda: [0, 0])
    wd = Counter()
    for x in cons:
        if x["at"] >= since:
            wd[x["weekday"]] += 1
            if x["answered"] is not None and x["hhmm"]:
                hours[x["hhmm"][:2]][0] += 1
                hours[x["hhmm"][:2]][1] += x["answered"]
    cur.update({"missed": missed, "tasks_to_sellers": tasks})
    h.send_json({"days": days, "current": cur, "previous": old,
                 "hours": [{"hour": k, "calls": v[0], "answer_pct": round(v[1] / v[0] * 100)} for k, v in sorted(hours.items())],
                 "weekdays": [{"day": WD[d - 1], "contacts": wd[d]} for d in range(1, 6)], "daylog": [d for d in dl if d["day"] >= since],
                 "note": "Statistiken visar arbetsflödet för hela teamet. Kundens totala försäljning och säljarnas resultat redovisas separat i Säljinsikter. "
                         "En order kopplas inte till ett samtal om det inte registrerats i samtalet."})


def summary(c):
    """Sammanfattning för skärmar/ledning – inga kontaktuppgifter eller anteckningar."""
    items, ctx = build_day(c)
    real = [x for x in items if not x["internal"]]
    cnt = Counter(x["bucket"] for x in real)
    return {"planned": len(real), "done": cnt["done"] + cnt["ordered"], "remaining": len(real) - cnt["done"] - cnt["ordered"], "ordered": cnt["ordered"],
            "callbacks": cnt["callback"], "risk": cnt["risk"], "countdown": countdown(items, ctx), "now": ctx.now.isoformat(sep=" ")}


ROUTES = [
    ("POST", r"/api/ringlista/import", import_preview, ("calls_import", "manage_users")),
    ("POST", r"/api/ringlista/import/(\d+)/genomfor", import_commit, ("calls_import", "manage_users")),
    ("GET", r"/api/ringlista/importer", import_list, ("calls_import", "manage_users")),
    ("POST", r"/api/ringlista/import/(\d+)/angra", import_undo, ("calls_import", "manage_users")),
    ("GET", r"/api/ringlista/profiler", list_profiles, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/profiler", create_profile, ("calls_profiles", "manage_users")),
    ("POST", r"/api/ringlista/profiler/massandring", bulk, ("calls_profiles", "manage_users")),
    ("GET", r"/api/ringlista/profiler/(\d+)", get_profile, ("calls", "calls_admin", "sale")),
    ("PUT", r"/api/ringlista/profiler/(\d+)", update_profile, ("calls_profiles", "manage_users")),
    ("POST", r"/api/ringlista/profiler/(\d+)/kopiera", copy_profile, ("calls_profiles", "manage_users")),
    ("GET", r"/api/ringlista/kundsok", customer_search, ("calls", "calls_admin", "sale")),
    ("GET", r"/api/ringlista/idag", today_view, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/nasta", take_next, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/(\d+)/reservera", claim, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/(\d+)/kontakt", register, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/(\d+)/forbered", prepare, ("calls", "calls_admin", "sale")),
    ("GET", r"/api/ringlista/uppfoljning", tasks_list, ("calls", "calls_admin", "sale")),
    ("POST", r"/api/ringlista/uppfoljning", task_add, ("calls", "calls_admin", "sale")),
    ("PUT", r"/api/ringlista/uppfoljning/(\d+)", task_done, ("calls", "calls_admin", "sale")),
    ("GET", r"/api/ringlista/forslag", suggestions, ("calls_admin", "manage_users")),
    ("GET", r"/api/ringlista/statistik", stats, ("calls", "calls_admin", "sale", "mgmt_view")),
]
