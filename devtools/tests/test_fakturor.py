"""Modultest för fakturerad försäljning (sales.py) – nattpass 2026-12-10.

sales.py räknar fakturerad nettoförsäljning ur Portalens kopia av kundfakturorna i Fortnox (Ledning → Fakturerad
försäljning, avstämningen per månad och faktura, försäljningsanalysen, skärmarna). Mattias återkoppling [9]: "Hur ser jag
om de stämmer?" – därför testas definitionerna här en och en med påhittade fakturor i en egen tillfällig databas.
Den riktiga databasen, Fortnox och e-post rörs aldrig.

Definitioner (sales.py, PROJECT_PLAN §5) som kontrolleras:
- nettobelopp exkl. moms + frakt- och fakturaavgift, × valutakurs; kreditfakturor negativt; makulerade räknas inte
- fakturor där bara huvudet hämtats: total inkl. moms / 1,12 som tillfällig uppskattning, märkt "uppskattad"
- artikelrader: rader utan artikel räknas bara i totalen; produktgrupp = lagerkategori, annars konto, annars Okategoriserad
- perioder mot samma period förra året, år/kvartal/månad, kreditandel, avstämning per månad och per faktura
- försäljning per säljare = ansvarig säljare enligt kundfördelningen
Kör: python devtools/tests/test_fakturor.py"""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
from datetime import date

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TMP = tempfile.mkdtemp(prefix="ps-fakturor-")
os.environ["LAGER_DB"] = os.path.join(TMP, "lager.db")   # måste sättas före import av server
os.environ["PS_ENV"] = "utveckling"
sys.path.insert(0, SRC)

with contextlib.redirect_stdout(io.StringIO()):   # första start skriver ut ett engångslösen – visa det inte
    import server  # noqa: E402
    server.init_db()
import sales  # noqa: E402

sales.srv = server
chk = {}
c = server.db()
for t in ("fx_cinvoice_rows", "fx_cinvoices", "crm_assign"):
    c.execute(f"DELETE FROM {t}")


def ok(name, cond, info=""):
    chk[name] = bool(cond)
    print(("  ✓ " if cond else "  ✗ FEL ") + name + ("" if cond else f"  [{info}]"))


def inv(doc, cn, d, net=None, total=None, freight=0, fee=0, credit=0, cancelled=0, rate=1, fetched=1, rows=()):
    """Faktura som den lagras efter hämtning (fortnox._store_cust_invoice): kreditbelopp negativa."""
    c.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, total, net, vat, freight, admin_fee, credit, "
              "cancelled, rows_fetched, rate) VALUES(?,?,?,?,?,?,0,?,?,?,?,?,?)",
              (doc, cn, "Kund " + cn, d, total, net, freight, fee, credit, cancelled, fetched, rate))
    for art, q, v, acc in rows:
        c.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, total, account) VALUES(?,?,?,?,?,?)", (doc, art, art, q, v, acc))


def reload():
    sales._cache["key"] = None


# Kategori i lagret för en artikel (produktgrupp = lagerkategorin när artikeln är kopplad)
cat = c.execute("INSERT INTO categories(name) VALUES('TESTKORV')").lastrowid
c.execute("INSERT INTO items(category_id, name, fx_article) VALUES(?,?,?)", (cat, "Testkorv", "9001"))
c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active) VALUES('9001','TESTKORV 500G','st',1)")

# --- I år (2026) ---
inv("1001", "501", "2026-12-01", net=1000, total=1120 + 50 * 1.25, freight=50, rows=[("9001", 10, 1000, "3001")])
inv("1002", "501", "2026-12-03", net=-200, total=-224, credit=1, rows=[("9001", -2, -200, "3001")])          # kreditfaktura
inv("1003", "502", "2026-12-02", net=500, total=560, fee=30, rows=[("9002", 5, 400, "3002"), ("", 0, 100, "")])  # rad utan artikel
inv("1004", "502", "2026-12-04", net=9999, total=11199, cancelled=1, rows=[("9001", 99, 9999, "3001")])       # makulerad
inv("1005", "503", "2026-11-15", net=100, total=112, rate=11.5, rows=[("9003", 1, 100, "")])                  # EUR-faktura
inv("1006", "503", "2026-12-05", total=1120, fetched=0)                                                       # bara huvudet hämtat
inv("1007", "501", "2026-12-06", total=-336, credit=1, fetched=0)                                             # kredit, bara huvudet
inv("1008", "501", "2026-12-07", total=336, credit=1, fetched=0)                                              # kredit, huvudet med plustecken
# --- I fjol (2025), samma period ---
inv("0901", "501", "2025-12-02", net=800, total=896, rows=[("9001", 8, 800, "3001")])
inv("0902", "504", "2025-12-04", net=300, total=336, rows=[("9002", 3, 300, "3002")])

sid = c.execute("INSERT INTO crm_sellers(name, refs, active, created_at) VALUES('Säljare Testsson','Säljare Testsson',1,'2026-12-01')").lastrowid
c.execute("INSERT INTO crm_assign(customer_number, primary_id, since, updated_at) VALUES('501',?,'2026-01-01','2026-01-01')", (sid,))
c.commit()
reload()
before = hashlib.sha256(open(os.environ["LAGER_DB"], "rb").read()).hexdigest()
ivs = {x["doc"]: x for x in sales.invoices(c)}

print("1. Fakturornas nettobelopp")
ok("Nettobelopp exkl. moms + frakt (1000 + 50 = 1050)", round(ivs["1001"]["net"], 2) == 1050, ivs["1001"])
ok("Fakturaavgift räknas med (500 + 30 = 530)", round(ivs["1003"]["net"], 2) == 530, ivs["1003"])
ok("Varuvärde och frakt/avgifter redovisas var för sig", ivs["1001"]["goods"] == 1000 and ivs["1001"]["freight"] == 50 and ivs["1003"]["freight"] == 30, (ivs["1001"], ivs["1003"]))
ok("Kreditfaktura räknas negativt (−200)", round(ivs["1002"]["net"], 2) == -200 and ivs["1002"]["credit"], ivs["1002"])
ok("Makulerad faktura räknas inte", "1004" not in ivs, list(ivs))
ok("Utländsk valuta räknas om till SEK (100 EUR × 11,5 = 1150)", round(ivs["1005"]["net"], 2) == 1150, ivs["1005"])
ok("Bara huvudet hämtat: total / 1,12 som uppskattning, märkt uppskattad", round(ivs["1006"]["net"], 2) == 1000 and ivs["1006"]["estimated"] and ivs["1006"]["goods"] is None, ivs["1006"])
ok("Uppskattad kreditfaktura blir negativ (−336 / 1,12 = −300)", round(ivs["1007"]["net"], 2) == -300, ivs["1007"])
ok("Uppskattad kreditfaktura blir negativ även om huvudet har plustecken", round(ivs["1008"]["net"], 2) == -300, ivs["1008"])
ok("Hämtade fakturor är inte märkta uppskattade", not ivs["1001"]["estimated"] and not ivs["1002"]["estimated"])

print("2. Artikelrader och produktgrupper")
rows = sales.article_lines(c)
docs = {r[6] for r in rows}
ok("Rader utan artikel tas inte med bland artikelraderna", all(r[2] for r in rows) and not any(r[6] == "1003" and r[2] == "" for r in rows), rows)
ok("Makulerade fakturors rader tas inte med", "1004" not in docs, docs)
ok("Radvärdet räknas om med fakturans valutakurs (100 × 11,5)", any(r[6] == "1005" and round(r[4], 2) == 1150 for r in rows), [r for r in rows if r[6] == "1005"])
ok("Kreditfakturans rad är negativ", any(r[6] == "1002" and r[4] == -200 and r[3] == -2 for r in rows))
g = sales.groups(c)
ok("Produktgrupp = lagerkategorin när artikeln är kopplad", g.get("9001") == "TESTKORV", g)

print("3. Sammanställning och avstämning")
today = date(2026, 12, 7)
sm = sales.summary(c, today=today)
dec_net = 1050 - 200 + 530 + 1000 - 300 - 300            # december 2026: 1780
ok("Summeringen per månad (december 2026 = 1 780)", round(sales.monthly(c).get("2026-12", 0)) == dec_net, sales.monthly(c))
ok("Månadens försäljning mot samma period i fjol (1 780 mot 1 100)", sm["periods"]["month"]["value"] == dec_net and sm["periods"]["month"]["ly"] == 1100, sm["periods"]["month"])
ok("Rullande 12 månader tar med november (1 780 + 1 150)", sm["periods"]["r12"]["value"] == dec_net + 1150, sm["periods"]["r12"])
yrs = {y["y"]: y for y in sm["years"]}
ok("Kreditandel per år: summa och antal kreditfakturor", yrs["2026"]["credits"] == -800 and yrs["2026"]["credit_count"] == 3, yrs["2026"])
ok("Kvartal räknas rätt (2026-K4 = 2 930)", {q["q"]: q["v"] for q in sm["quarters"]}.get("2026-K4") == dec_net + 1150, sm["quarters"])
rc = {r["month"]: r for r in sm["reconciliation"]}["2026-12"]
ok("Avstämningen visar antal fakturor, krediter, varor, frakt/avgifter och uppskattade",
   rc["invoices"] == 6 and rc["credit_count"] == 3 and rc["goods"] == 1300 and rc["freight_fees"] == 80 and rc["estimated"] == 3 and rc["net"] == dec_net, rc)
ok("Antalet uppskattade fakturor syns i sammanställningen", sm["estimated"] == 3, sm["estimated"])
ok("Jämförelsen märks ofullständig när historiken börjar mitt i fjolårets period", sm["history_from"] == "2025-12-02" and not sm["periods"]["month"]["ly_ok"]
   and not sm["periods"]["year"]["ly_ok"], (sm["periods"], sm["history_from"]))
mi = sales.month_invoices(c, "2026-12")
ok("Faktura för faktura: en rad per faktura, sorterad på datum, summan stämmer med avstämningen",
   mi["count"] == 6 and [x["date"] for x in mi["invoices"]] == sorted(x["date"] for x in mi["invoices"]) and round(mi["net"]) == rc["net"], mi)
ok("Faktura för faktura: makulerade visas inte", all(x["doc"] != "1004" for x in mi["invoices"]))

print("4. Uppdelning per kund, säljare, artikel och grupp")
br = sales.breakdown(c, date(2026, 12, 1), date(2026, 12, 7), today=today)
cu = {x["key"]: x for x in br["customer"]}
ok("Per kund med fjolåret (501: 1050 − 200 − 300 − 300 = 250 mot 800)", cu["501"]["value"] == 250 and cu["501"]["ly"] == 800, cu.get("501"))
ok("Kund som bara köpte i fjol syns med fjolårets värde", cu.get("504", {}).get("value") == 0 and cu["504"]["ly"] == 300, cu.get("504"))
se = {x["key"]: x for x in br["seller"]}
ok("Per säljare enligt kundfördelningen", se.get("Säljare Testsson", {}).get("value") == 250, se)
ok("Kunder utan säljare samlas under (saknar säljare)", se.get("(saknar säljare)", {}).get("value") == 1530, se)
ar = {x["key"]: x for x in br["article"]}
ok("Per artikel med namn ur Fortnox", ar["9001"]["name"] == "TESTKORV 500G" and ar["9001"]["value"] == 800 and ar["9001"]["ly"] == 800, ar.get("9001"))
gr = {x["key"]: x["value"] for x in br["group"]}
ok("Per produktgrupp: lagerkategori, annars konto", gr.get("TESTKORV") == 800 and gr.get("Konto 3002") == 400, gr)

print("5. Bara läsning")
ok("Databasen är oförändrad efter alla beräkningar", before == hashlib.sha256(open(os.environ["LAGER_DB"], "rb").read()).hexdigest())
src = open(os.path.join(SRC, "sales.py"), encoding="utf-8").read().upper()
ok("sales.py innehåller inga skrivningar", not any(x in src for x in ("INSERT ", "UPDATE ", "DELETE ", ".COMMIT(")))
ok("Rutterna kräver behörigheten mgmt_view", all(r[3] == "mgmt_view" for r in sales.ROUTES), sales.ROUTES)

fail = [k for k, v in chk.items() if not v]
print(f"\n{len(chk) - len(fail)}/{len(chk)} kontroller godkända")
if fail:
    print("FEL: " + ", ".join(fail))
sys.exit(1 if fail else 0)
