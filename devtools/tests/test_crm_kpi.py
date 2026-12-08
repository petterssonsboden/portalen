"""Modultest för kundfördelning (crm.py) och nyckeltalsmotorn (kpi.lines) – uppgift te-modules.

Kontrollerar de fasta affärsreglerna i CLAUDE.md med påhittade data i en egen tillfällig databas:
- Kunder som börjar med BK/PK/LK är Bodens/Piteå/Luleå kommun (Norrbotten). "LKAB" är inte Luleå kommun.
- Manuell klassificering vinner över förslaget.
- B2B och Mattias är systemreferenser: räknas aldrig som säljare, ordern går till kundens ansvariga säljare.
- Föreslagen ansvarig säljare = flest korder hos kunden (senaste året väger 3×), annars flest ordrar.
- Orderrader som räknas: inte 0 kr, inte emballage 600–610 eller ord "emballage", inte frakt (T), inte Korder-raden,
  inte kundersättningar, inte makulerade ordrar, inte dolda kunder. Levererat antal före beställt.
Kör: python devtools/tests/test_crm_kpi.py   Rör aldrig den riktiga databasen eller Fortnox."""
import json
import os
import sys
import tempfile
from datetime import date, timedelta

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TMP = tempfile.mkdtemp(prefix="ps-crmkpi-")
os.environ["LAGER_DB"] = os.path.join(TMP, "lager.db")   # måste sättas före import av server
os.environ["PS_ENV"] = "utveckling"
sys.path.insert(0, SRC)

import io, contextlib  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):   # första start skriver ut ett engångslösen – visa det inte
    import server  # noqa: E402
    server.init_db()
import crm, kpi, insikter  # noqa: E402

chk = {}
T = date.today()
NY, GAMMAL = (T - timedelta(days=30)).isoformat(), (T - timedelta(days=500)).isoformat()

# ------------------------------------------------------------------ crm: klassificering
chk["kommun: BK = Bodens kommun"] = crm.municipality("BK Hedenskolan") == "Bodens kommun"
chk["kommun: PK- = Piteå kommun, LK 12 = Luleå kommun"] = crm.municipality("PK-Strömbacka") == "Piteå kommun" and crm.municipality("LK 12 Kök") == "Luleå kommun"
chk["kommun: LKAB och små bokstäver räknas inte"] = crm.municipality("LKAB Malmberget") == "" and crm.municipality("bk skola") == ""
chk["kedja: ICA Kvantum, Stora Coop, Willys"] = (crm.suggest_type("ICA Kvantum Boden") == ("ICA", "ICA Kvantum")
                                                 and crm.suggest_type("Stora Coop Luleå") == ("Coop", "Stora Coop")
                                                 and crm.suggest_type("Willys Piteå") == ("Axfood", "Willys"))
chk["kedja: kommunens förskola = kommunen som kedja, Storkök"] = crm.suggest_type("BK Björkens förskola") == ("Bodens kommun", "Storkök")
k = crm.classify({"name": "BK Hedenskolan", "zip": ""}, None)
chk["län: kommunkund utan postnummer hamnar i Norrbotten"] = k["county"] == "Norrbotten"
chk["län: postnummer 961 = Norrbotten, okänt = tomt (visas som okänt)"] = crm.county_from_zip("961 31") == "Norrbotten" and crm.county_from_zip("") == ""
k = crm.classify({"name": "ICA Kvantum Boden", "zip": "96131"}, {"chain": "Egen kedja", "county": "Finland", "manual": "chain"})
chk["manuell ändring vinner bara för de fält som satts manuellt"] = k["chain"] == "Egen kedja" and k["county"] == "Norrbotten" and k["store_type"] == "ICA Kvantum"

# ------------------------------------------------------------------ crm: säljare och systemreferenser
c = server.db()
c.executemany("INSERT INTO crm_sellers(name, refs, active) VALUES(?,?,1)", [("Felicia Nilsson", "Felicia, FN"), ("Johanna Robén", "Johanna")])
fel = c.execute("SELECT id FROM crm_sellers WHERE name='Felicia Nilsson'").fetchone()[0]
c.execute("INSERT INTO crm_assign(customer_number, primary_id) VALUES('100', ?)", (fel,))
c.commit()
sysr = crm.system_refs()
chk["systemreferens: B2B, Mattias Vestberg och Matte"] = all(crm.is_system_ref(x, sysr) for x in ("B2B", "b2b", "Mattias Vestberg", "Matte"))
chk["systemreferens: en riktig säljare är ingen systemreferens"] = not crm.is_system_ref("Felicia", sysr) and not crm.is_system_ref("", sysr)
own, rmap = crm.owners(c), crm.ref_map(c)
chk["order med B2B räknas till kundens ansvariga säljare"] = crm.seller_for_order("B2B", "100", rmap, own, sysr) == "Felicia Nilsson"
chk["order med B2B utan ansvarig säljare visas som okänd – ingen gissning"] = crm.seller_for_order("B2B", "200", rmap, own, sysr) == "(B2B – ingen ansvarig säljare)"
chk["Vår referens-alias FN = Felicia Nilsson"] = crm.seller_for_order("FN", "200", rmap, own, sysr) == "Felicia Nilsson"

# ------------------------------------------------------------------ data för förslag och kpi
arts = [("KORDER", "Korder", "st", "{}", 0), ("KUNDERS", "Kundersättning", "st", "{}", 0), ("10011", "Falukorv 800 g", "st", json.dumps({"Weight": 800}), 40),
        ("20001", "Bacon", "kg", "{}", 120), ("600", "Emballage back", "st", "{}", 50), ("610", "Pall", "st", "{}", 150), ("611", "Isterband", "st", "{}", 30),
        ("T", "Frakt", "st", "{}", 200), ("700", "SRS emballage retur", "st", "{}", 10)]
c.executemany("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, raw, sales_price, active) VALUES(?,?,?,?,?,1)", arts)


def order(doc, cn, ref, d, rows, cancelled=0):
    c.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref) VALUES(?,?,?,?,?,?,?,?)",
              (doc, cn, "Kund " + cn, d, d, cancelled, 99999, ref))
    for a, q, dq, pr, tot in rows:
        c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, delivered, price, total) VALUES(?,?,?,?,?,?,?)",
                  (doc, a, dict((x[0], x[1]) for x in arts).get(a, a), q, dq, pr, tot))


# Förslag på ansvarig säljare
order("A1", "1", "Felicia", NY, [("KORDER", 1, 0, 0, 0), ("10011", 10, 0, 40, 400)])         # korder i år → vikt 3
order("A2", "1", "Johanna", GAMMAL, [("KORDER", 1, 0, 0, 0), ("10011", 10, 0, 40, 400)])     # korder för länge sedan → vikt 1
order("A3", "1", "Johanna", GAMMAL, [("KORDER", 1, 0, 0, 0)])
for i in range(5):
    order(f"A4{i}", "1", "Johanna", NY, [("10011", 1, 0, 40, 40)])                              # många ordrar utan korder väger inte in
order("A5", "1", "B2B", NY, [("KORDER", 1, 0, 0, 0)])                                           # B2B lägger korder – räknas aldrig
order("A6", "1", "B2B", NY, [("KORDER", 1, 0, 0, 0)])
for i in range(4):
    order(f"B1{i}", "2", "Mattias Vestberg", NY, [("10011", 1, 0, 40, 40)])                     # Mattias räknas aldrig
    order(f"B2{i}", "2", "B2B", NY, [("10011", 1, 0, 40, 40)])
order("B3", "2", "Johanna", GAMMAL, [("10011", 1, 0, 40, 40)])
order("C1", "3", "B2B", NY, [("10011", 1, 0, 40, 40)])                                          # bara systemreferenser
order("C2", "3", "Matte", NY, [("KORDER", 1, 0, 0, 0)])
c.commit()
g = crm._ref_owner_guess(c)
chk["förslag: flest korder vinner, senaste året väger 3× (Felicia 3 mot Johanna 2)"] = g.get("1") == "Felicia Nilsson"
chk["förslag: utan korder gäller flest ordrar – B2B och Mattias räknas inte"] = g.get("2") == "Johanna Robén"
chk["förslag: bara B2B/Mattias ger inget förslag (okänt)"] = "3" not in g
chk["förslag: grunden visas (korder eller ordrar)"] = crm.guess_basis(c).get("1") == "korder" and "2" not in crm.guess_basis(c)

# Orderrader som räknas
c.execute("DELETE FROM fx_order_rows")
c.execute("DELETE FROM fx_orders")
order("K1", "1", "Felicia", NY, [("KORDER", 1, 0, 0, 0), ("10011", 10, 8, 40, 320), ("600", 3, 0, 50, 150), ("610", 1, 0, 150, 150),
                                 ("611", 2, 0, 30, 60), ("T", 1, 0, 200, 200), ("700", 4, 0, 10, 40), ("20001", 2.5, 0, 120, 300), ("10011", 5, 0, 0, 0)])
order("K2", "1", "Felicia", NY, [("KUNDERS", 1, 0, 0, 0), ("10011", 3, 0, 40, 120)])          # kundersättning – hela ordern räknas inte
order("K3", "1", "Felicia", NY, [("10011", 9, 0, 40, 360)], cancelled=1)                        # makulerad
order("K4", "999", "Felicia", NY, [("10011", 9, 0, 40, 360)])                                    # dold kund
order("K5", "1", "Felicia", NY, [("10011", 2, 0, 40, None)])                                     # utan radbelopp: antal × pris
c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('ai_rules', ?)", (json.dumps(dict(insikter.DEFAULT_RULES, hidden_customers=["999"])),))
c.commit()
L = kpi.lines(c)
got = {(r[2], r[4]): r for r in L}
chk["kpi: Korder-raden räknas inte, men resten av kampanjordern gör det"] = ("K1", "KORDER") not in got and ("K1", "10011") in got
chk["kpi: emballage 600 och 610 räknas inte, 611 räknas (intervallet 600–610)"] = ("K1", "600") not in got and ("K1", "610") not in got and ("K1", "611") in got
chk["kpi: frakt (T) och artiklar med ordet emballage räknas inte"] = ("K1", "T") not in got and ("K1", "700") not in got
chk["kpi: 0-kronorsrader räknas inte"] = sum(1 for r in L if r[2] == "K1" and r[4] == "10011") == 1
chk["kpi: kundersättning, makulerad order och dold kund räknas inte"] = not any(r[2] in ("K2", "K3", "K4") for r in L)
r = got.get(("K1", "10011"))
chk["kpi: levererat antal före beställt, värde = radbeloppet (utan moms)"] = bool(r) and r[5] == 8 and r[6] == 320
chk["kpi: vikt från artikelkortet (gram → kg) och kg-artiklar"] = bool(r) and abs(r[7] - 6.4) < 1e-9 and got[("K1", "20001")][7] == 2.5
chk["kpi: utan radbelopp räknas antal × pris"] = got.get(("K5", "10011"), (0,) * 8)[6] == 80
chk["kpi: summan blir 320 + 60 + 300 + 80"] = round(sum(r[6] for r in L), 2) == 760

c.close()
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK  " if v else "FEL ") + k)
print(f"\n{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
