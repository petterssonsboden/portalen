"""Ordermejl → orderutkast. En kund som mejlar sin beställning: säljaren klistrar in mejltexten och får ett orderförslag
(kund, artiklar, antal) att kontrollera. Mattias 2026-12-04: "säljaren får lägga in, alternativt tolkas det direkt från
ordermejlen" – steg 1 är klistra in; läsning direkt från en orderbrevlåda är steg 2 och kräver hans godkännande av kopplingen.

Tolkningen är deterministisk (regler + kundens egen orderhistorik) – ingen AI, och mejltexten lämnar aldrig servern.
Varje rad visar hur den tolkades och hur säker tolkningen är. Osäkra rader måste väljas av säljaren.
Ingenting skickas till Fortnox: utkastet är ett underlag som säljaren registrerar i Fortnox och sedan markerar som registrerat
(orderregistrering till Fortnox kräver Mattias uttryckliga godkännande, beslut d-fortnox-write).
"""
import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS om_drafts (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL, username TEXT,
  customer_number TEXT NOT NULL DEFAULT '', customer_name TEXT NOT NULL DEFAULT '',
  raw_text TEXT NOT NULL DEFAULT '',
  lines TEXT NOT NULL DEFAULT '[]',
  delivery TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',      -- draft | registered | discarded
  fx_doc TEXT NOT NULL DEFAULT '', done_by TEXT, done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_om_status ON om_drafts(status);
"""
PERMS = ("sale", "calls", "calls_admin")
UNITS = r"st|styck|stycken|kg|kilo|kart|kartong|kartonger|krt|förp|fp|pkt|paket|back|backar|låda|lådor|ring|ringar|bit|bitar"
QTY_RE = re.compile(rf"(?<![\w/])(\d{{1,4}}(?:[.,]\d{{1,2}})?)\s*({UNITS})?(?![\w/])\.?", re.I)
MULT_RE = re.compile(r"(?:^|\s)(?:x\s*(\d{1,4})|(\d{1,4})\s*x)(?=\s|$)", re.I)
SIZE_RE = re.compile(r"^\d+(?:[.,]\d+)?(?:g|gr|gram|kg|ml|cl|l|mm|cm)$", re.I)
PHONE_RE = re.compile(r"\+?\d[\d\s\-–/]{6,}\d")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
END_RE = re.compile(r"^\s*(mvh|m\.v\.h|med vänlig|vänliga hälsning|hälsning|hälsar|//|/[A-ZÅÄÖ]|tack på förhand|skickat från|sent from|-- ?$)", re.I)
SKIP_RE = re.compile(r"^\s*(hej|hejsan|tjena|god morgon|från:|from:|till:|to:|skickat:|sent:|ämne:|subject:|datum:|date:|kopia:|cc:|tel|telefon|mobil|www\.|http)", re.I)
STOP = {"och", "samt", "med", "av", "en", "ett", "till", "för", "vi", "vill", "ha", "beställa", "beställer", "gärna", "tack", "st", "kg", "på", "i",
        "den", "det", "de", "också", "lite", "leverans", "leverera", "order", "beställning", "önskar", "behöver", "skicka", "hej", "ny", "nya", "är", "som"}
WD = {"måndag": 1, "tisdag": 2, "onsdag": 3, "torsdag": 4, "fredag": 5, "lördag": 6, "söndag": 7}
SURE, MAYBE = 0.72, 0.4


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _tok(s):
    return [t for t in re.findall(r"[a-zåäöéü]+|\d+(?:[.,]\d+)?[a-zåäö]*", (s or "").lower()) if t]


def _articles(c):
    return [(r["article_number"], r["description"], r["unit"] or "") for r in
            c.execute("SELECT article_number, description, unit FROM fx_articles WHERE active=1 AND description<>''")]


def _history(c, cn, days=365):
    """Kundens fakturerade artiklar senaste året: {artikel: [antal per faktura]}."""
    if not cn:
        return {}
    import sales
    lo = date.today() - timedelta(days=days)
    per = defaultdict(lambda: defaultdict(float))
    for d, kn, art, qty, val, acc, doc in sales.article_lines(c):
        if kn == cn and d > lo and art and qty and qty > 0:
            per[art][doc] += qty
    return {a: list(v.values()) for a, v in per.items()}


def _match(phrase, arts, hist):
    """Bästa artiklar för en fras. Poäng = andel av frasens ord som finns i artikelnamnet (prefix räknas, t.ex. falu → falukorv),
    storlek som 450g måste stämma om den anges, och artiklar kunden brukar köpa får förtur."""
    pt = [t for t in _tok(phrase) if t not in STOP]
    if not pt:
        return []
    sizes = [t.replace(",", ".") for t in pt if SIZE_RE.match(t)]
    words = [t for t in pt if not SIZE_RE.match(t)]
    out = []
    top = max((len(v) for v in hist.values()), default=0)
    for no, desc, unit in arts:
        dt = _tok(desc)
        if no.lower() in pt:
            out.append((1.5, no, desc, unit, "artikelnumret står i mejlet"))
            continue
        if not words:
            continue
        hit = 0.0
        for w in words:
            if w in dt:
                hit += 1
            elif len(w) >= 3 and any(x.startswith(w) or (len(x) >= 4 and w.startswith(x)) for x in dt):
                hit += 0.8
            elif len(w) >= 5 and any(len(x) >= 5 and (w[:5] == x[:5]) for x in dt):
                hit += 0.5
        if hit <= 0:
            continue
        sc = hit / len(words)
        dsz = [t.replace(",", ".") for t in dt if SIZE_RE.match(t)]
        why = []
        if sizes:
            if any(s in dsz for s in sizes):
                sc += 0.15
                why.append("storleken stämmer")
            elif dsz:
                sc -= 0.35
        extra = max(0, len([t for t in dt if not SIZE_RE.match(t)]) - len(words))
        sc -= min(0.15, 0.03 * extra)  # kortare, mer exakt namn före långa
        if no in hist:
            sc += 0.2 + 0.1 * (len(hist[no]) / top if top else 0)
            why.append(f"kunden har köpt den {len(hist[no])} gånger senaste året")
        out.append((round(sc, 3), no, desc, unit, ", ".join(why)))
    out.sort(key=lambda x: (-x[0], x[2]))
    return out[:5]


def _qty(line):
    """(antal, enhet, resten av raden). Storlekar som 450g och artikelnummer räknas inte som antal."""
    m = MULT_RE.search(line)
    if m:
        return float(m.group(1) or m.group(2)), "", (line[:m.start()] + " " + line[m.end():]).strip()
    best = None
    for m in QTY_RE.finditer(line):
        raw, unit = m.group(1), (m.group(2) or "").lower()
        if not unit and len(raw.replace(",", "").replace(".", "")) >= 4:
            continue  # ser ut som ett artikelnummer
        pos = 0 if m.start() <= 2 else 1 if m.end() >= len(line.rstrip(" .,;")) - 1 else 2
        key = (0 if unit else 1, pos, m.start())
        if best is None or key < best[0]:
            best = (key, m)
    if not best:
        return None, "", line
    m = best[1]
    return float(m.group(1).replace(",", ".")), (m.group(2) or "").lower(), (line[:m.start()] + " " + line[m.end():]).strip(" -–:;,.\t")


def parse(c, text, customer_number=""):
    text = (text or "").replace("\r", "")[:20000]
    arts = _articles(c)
    # kund: e-postadress i mejlet som finns på ett kundkort
    cust, how = None, ""
    if customer_number:
        cust = c.execute("SELECT customer_number, name, city FROM fx_customers WHERE customer_number=?", (customer_number,)).fetchone()
        how = "vald av dig"
    if not cust:
        for em in dict.fromkeys(e.lower() for e in EMAIL_RE.findall(text)):
            r = c.execute("SELECT customer_number, name, city FROM fx_customers WHERE active=1 AND lower(email) LIKE ?", (f"%{em}%",)).fetchall()
            if len(r) == 1:
                cust, how = r[0], "avsändarens e-postadress finns på kundkortet"
                break
    hist = _history(c, cust["customer_number"] if cust else "")
    lines, ignored, delivery = [], [], ""
    for raw in text.split("\n"):
        ln = raw.strip()
        if not ln or ln.startswith(">"):
            continue
        if END_RE.match(ln):
            break
        low = ln.lower()
        for w, n in WD.items():
            if w in low and re.search(r"lev|skick|hämt|till ", low):
                delivery = delivery or w
        if SKIP_RE.match(ln) or EMAIL_RE.fullmatch(ln):
            ignored.append(ln)
            continue
        for part in [p for p in re.split(r"\s*[;•]\s*|\s+och\s+(?=\d)|,\s+(?=\d)", ln) if p.strip()]:
            part = re.sub(r"^[\-–*·\s]+", "", part.strip())
            nophone = PHONE_RE.sub(" ", part)  # telefonnummer är aldrig antal
            qty, unit, rest = _qty(nophone)
            cand = _match(rest if qty is not None else part, arts, hist)
            if not cand or cand[0][0] < MAYBE:
                orderlike = qty is not None and (unit or len(nophone.split()) <= 4)  # "2 kart drakfrukt" – inte löpande text
                (lines if orderlike else ignored).append(part if not orderlike else
                                                           {"text": part, "qty": qty, "unit": unit, "article": "", "name": "", "status": "none",
                                                            "why": "Hittar ingen artikel som passar – välj själv", "alts": []})
                continue
            if qty is None and cand[0][0] < SURE:
                ignored.append(part)
                continue
            top = cand[0]
            sure = top[0] >= SURE and (len(cand) == 1 or top[0] - cand[1][0] >= 0.12)
            x = {"text": part, "qty": qty, "unit": unit, "article": top[1] if sure else "", "name": top[2] if sure else "", "fx_unit": top[3],
                 "status": "sure" if sure else "unsure", "why": (top[4] or "namnet stämmer") if sure else "Flera artiklar passar – välj rätt",
                 "alts": [{"article": a[1], "name": a[2], "unit": a[3], "bought": len(hist.get(a[1], []))} for a in cand]}
            if qty is None:
                x.update(status="unsure", why="Inget antal på raden – fyll i")
            elif sure and len(hist.get(top[1], [])) >= 3:
                med = statistics.median(hist[top[1]])
                x["usual"] = med
                if med > 0 and (qty > 3 * med or qty < 0.25 * med):
                    x["warn"] = f"Kunden brukar ta {med:g} – kontrollera antalet"
            lines.append(x)
    usual = [{"article": a, "name": next((d for n, d, u in arts if n == a), a), "times": len(v), "median": statistics.median(v)}
             for a, v in sorted(hist.items(), key=lambda kv: -len(kv[1]))[:12] if a not in {l["article"] for l in lines}]
    return {"customer": dict(cust) if cust else None, "customer_how": how, "lines": lines, "ignored": ignored[:30], "delivery": delivery,
            "usual_missing": [u for u in usual if u["times"] >= 4][:6],
            "summary": Counter(l["status"] for l in lines)}


# ------------------------------------------------------------------ API
def api_parse(h, u):
    d = h.body()
    with srv.db_lock:
        r = parse(srv.db(), d.get("text") or "", srv.txt(d, "customer_number", 30))
    r["summary"] = dict(r["summary"])
    h.send_json(r)


def _clean_lines(c, rows):
    out = []
    for x in rows or []:
        art = str(x.get("article") or "").strip()[:50]
        if not art:
            continue
        a = c.execute("SELECT description, unit FROM fx_articles WHERE article_number=?", (art,)).fetchone()
        if not a:
            raise srv.ApiError(400, f"Artikel {art} finns inte i Fortnox-registret")
        try:
            qty = float(str(x.get("qty")).replace(",", "."))
        except (TypeError, ValueError):
            raise srv.ApiError(400, f"Antal saknas för {a['description']}")
        if qty <= 0:
            raise srv.ApiError(400, f"Antal måste vara större än 0 för {a['description']}")
        out.append({"article": art, "name": a["description"], "unit": a["unit"] or "", "qty": qty, "text": str(x.get("text") or "")[:300]})
    if not out:
        raise srv.ApiError(400, "Utkastet har inga rader med artikel och antal")
    return out


def api_save(h, u):
    d = h.body()
    with srv.db_lock:
        c = srv.db()
        cn = srv.txt(d, "customer_number", 30)
        cu = c.execute("SELECT name FROM fx_customers WHERE customer_number=?", (cn,)).fetchone()
        if not cu:
            raise srv.ApiError(400, "Välj kund innan du sparar utkastet")
        lines = _clean_lines(c, d.get("lines"))
        did = c.execute("INSERT INTO om_drafts(created_at, username, customer_number, customer_name, raw_text, lines, delivery, note) VALUES(?,?,?,?,?,?,?,?)",
                        (srv.now(), u["username"], cn, cu["name"], str(d.get("text") or "")[:20000], json.dumps(lines, ensure_ascii=False),
                         srv.txt(d, "delivery", 60), srv.txt(d, "note", 500))).lastrowid
        c.commit()
    h.send_json({"id": did})


def _out(r, full=False):
    x = {k: r[k] for k in ("id", "created_at", "username", "customer_number", "customer_name", "delivery", "note", "status", "fx_doc", "done_by", "done_at")}
    x["lines"] = json.loads(r["lines"])
    if full:
        x["raw_text"] = r["raw_text"]
    return x


def api_list(h, u):
    with srv.db_lock:
        rows = srv.db().execute("SELECT * FROM om_drafts ORDER BY (status='draft') DESC, id DESC LIMIT 100").fetchall()
    h.send_json({"drafts": [_out(r) for r in rows]})


def api_get(h, u, did):
    with srv.db_lock:
        r = srv.db().execute("SELECT * FROM om_drafts WHERE id=?", (did,)).fetchone()
    if not r:
        raise srv.ApiError(404, "Utkastet finns inte")
    h.send_json(_out(r, True))


def api_set(h, u, did):
    """Body: {"status": "registered"|"discarded"|"draft", "fx_doc": "12345"} – markera att ordern är registrerad i Fortnox (för hand)."""
    d = h.body()
    st = d.get("status")
    if st not in ("registered", "discarded", "draft"):
        raise srv.ApiError(400, "Okänd status")
    with srv.db_lock:
        c = srv.db()
        if not c.execute("SELECT 1 FROM om_drafts WHERE id=?", (did,)).fetchone():
            raise srv.ApiError(404, "Utkastet finns inte")
        c.execute("UPDATE om_drafts SET status=?, fx_doc=?, done_by=?, done_at=? WHERE id=?",
                  (st, srv.txt(d, "fx_doc", 30) if st == "registered" else "", u["username"] if st != "draft" else None, srv.now() if st != "draft" else None, did))
        c.commit()
    h.send_json({"ok": True})


def api_articles(h, u):
    q = (h.query.get("q") or "").strip()
    with srv.db_lock:
        c = srv.db()
        arts = _articles(c)
    if not q:
        return h.send_json({"articles": []})
    res = _match(q, arts, {})
    exact = [(2, n, d, un, "") for n, d, un in arts if n == q]
    h.send_json({"articles": [{"article": a[1], "name": a[2], "unit": a[3]} for a in (exact + res)[:10]]})


ROUTES = [
    ("POST", r"/api/ordermejl/tolka", api_parse, PERMS),
    ("GET", r"/api/ordermejl/artiklar", api_articles, PERMS),
    ("GET", r"/api/ordermejl", api_list, PERMS),
    ("POST", r"/api/ordermejl", api_save, PERMS),
    ("GET", r"/api/ordermejl/(\d+)", api_get, PERMS),
    ("PUT", r"/api/ordermejl/(\d+)", api_set, PERMS),
]
