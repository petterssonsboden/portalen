"""Datapaket för AI – en fil med sammanställda siffror ur Lagersaldo som Mattias laddar upp i en AI-tjänst (t.ex. Grok)
och ställer frågor mot (Mattias 2026-12-07: "Ja gör ett datapaket").

Ingenting öppnas mot internet: filen skapas på servern och laddas ner av den som trycker på knappen.
Vad som ALDRIG finns med: kontaktuppgifter (personer, telefon, e-post, adresser), recept och receptkalkylens innehåll,
lösenord, nycklar, fritextanteckningar om kunder. Kundnamn och säljarnamn tas bara med om det kryssas i vid exporten –
annars står kunderna som kundnummer och säljarna som Säljare 1, 2, 3.
Varje export loggas (vem, när, vilka val). Siffrorna räknas av samma kod som sidorna i Lagersaldo – inget räknas om här.
"""
import json
from datetime import date, datetime

srv = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS dp_log (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, username TEXT, names INTEGER NOT NULL DEFAULT 0, sellers INTEGER NOT NULL DEFAULT 0,
  sections TEXT NOT NULL DEFAULT '', bytes INTEGER NOT NULL DEFAULT 0
);
"""
SECTIONS = [("oversikt", "Översikt och nyckeltal"), ("manader", "Fakturerad försäljning per månad"), ("bokforing", "Bokförd bruttovinst per månad"),
            ("artiklar", "Artiklar: försäljning, volym och marginal"), ("kunder", "Kunder: försäljning och marginal"),
            ("mojligheter", "Lönsamhetsmöjligheter"), ("prognos", "Produktionsprognos nästa vecka"), ("saljare", "Säljaraktivitet"),
            ("elfrakt", "El- och fraktkostnad per månad")]
MAX_ART, MAX_CUST = 200, 150
SRC = {"recipe": "receptkalkyl", "stock": "lagerpris", "fortnox": "Fortnox inköpspris"}  # receptets namn och innehåll tas aldrig med


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


def _n(v, d=0):
    if v is None:
        return "–"
    try:
        return f"{round(v, d):.{d}f}".replace(".", ",") if d else str(int(round(v)))
    except (TypeError, ValueError):
        return str(v)


def _pct(v):
    return "–" if v is None else f"{v * 100:.1f}".replace(".", ",") + " %"


def _tbl(head, rows):
    if not rows:
        return "_Inga uppgifter._\n"
    esc = lambda x: str(x).replace("|", "/").replace("\n", " ")
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(esc(x) for x in r) + " |" for r in rows]) + "\n"


def build(c, names=False, sellers=False, sections=None, today=None):
    today = today or date.today()
    want = [k for k, _ in SECTIONS if not sections or k in sections]
    out, done, missing = [], [], []

    def sec(key, title, fn):
        if key not in want:
            return
        try:
            body = fn()
        except Exception as e:  # ett avsnitt som inte går att räkna får inte stoppa hela paketet
            body = None
            missing.append(f"{title} ({e.__class__.__name__})")
        if body:
            out.append(f"## {title}\n\n{body}\n")
            done.append(key)
        elif body is not None:
            missing.append(title)

    a = {}
    try:
        import profit
        a = profit.analyze(c)
    except Exception as e:
        missing.append(f"Lönsamhetsanalysen ({e.__class__.__name__})")
    t = a.get("total") or {}
    cust_label = (lambda x: f"{x.get('name')} ({x.get('customer')})") if names else (lambda x: f"Kund {x.get('customer')}")

    def f_oversikt():
        if not t:
            return ""
        return _tbl(["Nyckeltal", "Värde"], [
            ["Period (fakturerat)", f"{t.get('from')} – {t.get('to')}"], ["Fakturerad försäljning, kr exkl. moms", _n(t.get("rev"))],
            ["Andel av försäljningen där artikelkostnaden är känd", _pct(t.get("coverage"))],
            ["Bruttovinst på artiklar med känd kostnad, kr", _n(t.get("gp_known"))], ["Bruttomarginal på artiklar med känd kostnad", _pct(t.get("margin_known"))],
            ["Antal artiklar / varav med känd kostnad", f"{t.get('articles')} / {t.get('articles_known')}"],
            ["Identifierad förbättringspotential per år, kr", _n(a.get("potential"))]])

    def f_manader():
        import sales
        s = sales.summary(c, today)
        if not s.get("available"):
            return ""
        return _tbl(["Månad", "Fakturor", "Fakturerat netto kr", "Varav krediter kr", "Fakturerad frakt kr"],
                    [[m["month"], m["invoices"], _n(m["net"]), _n(m.get("credits")), _n(m.get("freight_fees"))] for m in s["reconciliation"][-24:]])

    def f_bokforing():
        import books
        m = books.model(c)
        rows = [[x["period"], _n(x.get("revenue")), _n(x.get("gp")), _pct(x.get("margin"))] for x in m.get("months", [])[-24:]]
        if not rows:
            return ""
        ref = m.get("ref") or {}
        extra = (f"\nEgen referens: bruttomarginal {str(ref.get('margin')).replace('.', ',')} % vid inventeringen {ref.get('date')} "
                 f"(försäljning minus råvarukostnad, utan backkonton).\n") if ref.get("margin") else ""
        return _tbl(["Månad", "Nettoomsättning kr", "Bruttovinst kr", "Bruttomarginal"], rows) + extra

    def f_artiklar():
        arts = a.get("articles") or []
        rows = [[x.get("article"), x.get("name"), _n(x.get("rev")), _n(x.get("qty"), 1), x.get("unit") or "", _n(x.get("gp")) if "gp" in x else "–",
                 _pct(x.get("margin")) if "gp" in x else "–", SRC.get(x.get("cost_source"), "kostnad saknas")] for x in arts[:MAX_ART]]
        note = f"\nVisar de {MAX_ART} största av {len(arts)} artiklar.\n" if len(arts) > MAX_ART else ""
        return _tbl(["Art.nr", "Artikel", "Försäljning kr", "Antal", "Enhet", "Bruttovinst kr", "Marginal", "Kostnadskälla"], rows) + note if rows else ""

    def f_kunder():
        cu = a.get("customers") or []
        rows = [[cust_label(x), _n(x.get("rev")), _n(x.get("gp_known")), _pct(x.get("margin")), _pct(x.get("coverage")), x.get("articles", "")] for x in cu[:MAX_CUST]]
        note = f"\nVisar de {MAX_CUST} största av {len(cu)} kunder.\n" if len(cu) > MAX_CUST else ""
        return _tbl(["Kund", "Försäljning kr", "Bruttovinst (känd) kr", "Marginal", "Andel med känd kostnad", "Antal artiklar"], rows) + note if rows else ""

    def f_mojl():
        # möjligheter som gäller en enskild kund nämner kunden vid namn – de tas bara med när kundnamn är valt
        ops = [o for o in (a.get("opportunities") or []) if names or not o.get("customer")][:40]
        rows = [[o.get("title"), _n(o.get("effect_year")), o.get("basis", ""), o.get("uncertainty", "")] for o in ops]
        return _tbl(["Möjlighet", "Effekt per år kr", "Underlag", "Osäkerhet"], rows) if rows else ""

    def f_prognos():
        import prognos
        p = prognos.build(c, today=today, offset=1)
        nd = 7 if p["show_weekend"] else 5
        rows = [[r["article"], r["name"], r["unit"]] + [_n(x["need"], 1) for x in r["days"][:nd]] + [_n(r["need"], 1), _n(r["booked"], 1), r["confidence"]] for r in p["rows"][:MAX_ART]]
        if not rows:
            return ""
        return (f"Vecka {p['week']} ({p['from']} – {p['to']}). Antal att räkna med per dag = det största av prognos och redan bokat.\n\n"
                + _tbl(["Art.nr", "Artikel", "Enhet"] + [d["wd"] for d in p["days"][:nd]] + ["Veckan", "Redan bokat", "Säkerhet"], rows))

    def f_saljare():
        import saljaktivitet
        s = saljaktivitet.build(c, today=today, days=14)
        rows = []
        for i, x in enumerate(s["sellers"], 1):
            m = x["month"]
            rows.append([x["seller"] if sellers else f"Säljare {i}", m["opened"], m["contacts"], m["orders_n"], _n(m["orders_value"]), m["korder_n"], _n(m["korder_value"]), m["other_n"], _n(m["other_value"])])
        return ("Innevarande månad. Defektering = ordrar med artikeln Korder, övrig försäljning = ordrar utan Korder.\n\n"
                + _tbl(["Säljare", "Öppnade kunder", "Kontakter", "Ordrar", "Ordervärde kr", "Defektering antal", "Defektering kr", "Övrig antal", "Övrig kr"], rows)) if rows else ""

    def f_elfrakt():
        import costsup
        d = costsup.build(c, today)
        rows = [[m["month"], _n(m["el"]), _n(m["frakt"]), _n(m.get("freight_invoiced")), _n(m.get("revenue"))] for m in d["months"] if m["el"] or m["frakt"]]
        return _tbl(["Månad", "El kr", "Fraktkostnad kr", "Fakturerad frakt till kund kr", "Fakturerad försäljning kr"], rows) if rows else ""

    for key, fn in (("oversikt", f_oversikt), ("manader", f_manader), ("bokforing", f_bokforing), ("artiklar", f_artiklar), ("kunder", f_kunder),
                    ("mojligheter", f_mojl), ("prognos", f_prognos), ("saljare", f_saljare), ("elfrakt", f_elfrakt)):
        sec(key, dict(SECTIONS)[key], fn)

    head = (f"# Petterssons Charkuteri – datapaket ur Lagersaldo\n\n"
            f"Skapat {datetime.now().strftime('%Y-%m-%d %H:%M')}. Ögonblicksbild – siffrorna gäller det som var hämtat från Fortnox då.\n\n"
            "## Läs detta först\n\n"
            "- Petterssons Charkuteri i Boden tillverkar och säljer chark (korv, skinka, pålägg) till butiker, restauranger och storkök.\n"
            "- Alla belopp är i svenska kronor exklusive moms. Försäljning = fakturerat. Antal står i artikelns enhet (st eller kg).\n"
            "- Bruttovinst per artikel = försäljning minus kalkylerad kostnad (receptkalkyl, annars lagerpris, annars inköpspris). "
            "Artiklar utan känd kostnad har ingen bruttovinst – de är inte olönsamma, uppgiften saknas.\n"
            "- Bokförd bruttovinst kommer ur bokföringen och räknas på ett annat sätt än den kalkylerade. Jämför dem inte rakt av.\n"
            f"- {'Kunder står med namn och kundnummer.' if names else 'Kunder står som kundnummer, utan namn.'} "
            f"{'Säljare står med namn.' if sellers else 'Säljare står som Säljare 1, 2, 3.'} Kontaktuppgifter och recept finns inte med.\n"
            "- Hitta inte på siffror som inte står här. Saknas något – säg det.\n"
            + (f"- Avsnitt som saknar underlag just nu: {', '.join(missing)}.\n" if missing else "") + "\n")
    return head + "\n".join(out), done, missing


def api_info(h, u):
    with srv.db_lock:
        log = [dict(r) for r in srv.db().execute("SELECT at, username, names, sellers, sections, bytes FROM dp_log ORDER BY id DESC LIMIT 15")]
    h.send_json({"sections": [{"key": k, "title": t} for k, t in SECTIONS], "log": log,
                 "never": ["Kontaktpersoner, telefonnummer, e-post och adresser", "Recept och receptkalkylens innehåll", "Lösenord och nycklar", "Anteckningar om kunder"]})


def api_download(h, u):
    q = h.query
    names, sellers = q.get("kundnamn") == "1", q.get("saljare") == "1"
    sections = [s for s in (q.get("delar") or "").split(",") if s] or None
    with srv.db_lock:
        c = srv.db()
        text, done, missing = build(c, names, sellers, sections)
        data = text.encode("utf-8")
        c.execute("INSERT INTO dp_log(at, username, names, sellers, sections, bytes) VALUES(?,?,?,?,?,?)",
                  (srv.now(), u["username"], int(names), int(sellers), ",".join(done), len(data)))
        c.commit()
    h.send_bytes(data, "text/markdown; charset=utf-8", f"petterssons-datapaket-{date.today().isoformat()}.md")


ROUTES = [
    ("GET", r"/api/datapaket", api_info, "profit"),
    ("GET", r"/api/datapaket/fil", api_download, "profit"),
]
