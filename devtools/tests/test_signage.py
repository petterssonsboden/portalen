"""Skärmvyerna Veckans försäljning, Orderdjup och Säljare försäljning – enhetstest av räknesättet (minnesdatabas, fast datum)
och röktest mot testservern (port 8099): vyerna går att välja i en skärmprofil och ritas utan JS-fel."""
import os, sys, sqlite3
from datetime import date
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import signage, insikter, kpi, sales, crm
insikter._mark_articles = lambda c, a, b: {"KORDER"}
T = date(2026, 12, 9)   # onsdag v50 (7–13 dec)
chk = {}

# --- Veckans försäljning: kpi.lines ger (orderdatum, leveransdatum, doc, kund, artikel, antal, värde, kg|None)
kpi.lines = lambda c: [("2026-12-07", "2026-12-08", "A", "1", "F1", 10, 1000.0, 4.5), ("2026-12-09", "2026-12-10", "B", "1", "P1", 5, 500.0, 5.0),
                       ("2026-12-09", "2026-12-10", "B", "1", "X9", 1, 250.0, None), ("2026-12-02", "2026-12-03", "C", "2", "F1", 20, 2000.0, 9.0),
                       ("2026-11-30", "2026-12-01", "D", "2", "F1", 99, 9900.0, 44.0), ("2026-12-14", "2026-12-15", "E", "2", "F1", 7, 700.0, 3.0)]
sales.groups = lambda c: {"F1": "Korv", "P1": "Korv"}
w = signage.week(sqlite3.connect(":memory:"), T)
chk["vecka: mån–sön, v50"] = w["from"] == "2026-12-07" and w["to"] == "2026-12-13" and w["week"] == 50
chk["vecka: summeras per produktgrupp, okopplade blir Okategoriserad"] = w["groups"] == [{"name": "Korv", "value": 1500}, {"name": "Okategoriserad", "value": 250}]
chk["vecka: total och vikt, och hur stor del av värdet som har vikt"] = w["total"] == 1750 and w["kg"] == 10 and w["kg_coverage"] == 86
chk["månad: 1:a till i dag (inte november, inte nästa vecka)"] = w["month"]["value"] == 3750 and w["month"]["kg"] == 18 and w["month"]["from"] == "2026-12-01"

# produktgrupp ur Fortnox-artikeln: fältet hittas genom de kända gruppnamnen, sedan gäller fältets värde för alla artiklar
g = sqlite3.connect(":memory:"); g.execute("CREATE TABLE fx_articles(article_number TEXT, raw TEXT)")
g.executemany("INSERT INTO fx_articles VALUES(?,?)", [("F1", '{"ArticleNumber":"F1","Description":"KORV","StockPlace":"Korv","Note":"x"}'), ("P1", '{"StockPlace":"KORV "}'),
              ("S1", '{"StockPlace":"säsong"}'), ("X9", '{"StockPlace":"Julbord"}'), ("Z1", '{"StockPlace":""}'), ("Z2", 'trasig json')])
pg, fld = signage.product_groups(g)
chk["produktgrupp: fältet hittas (inte benämningen), värdet gäller även grupper vi inte kände till"] = fld == "StockPlace" and pg == {"F1": "KORV", "P1": "KORV", "S1": "SÄSONG", "X9": "JULBORD"}
w2 = signage.week(g, T)
chk["vecka: grupperas enligt Fortnox-fältet när det finns"] = w2["group_field"] == "StockPlace" and w2["groups"] == [{"name": "KORV", "value": 1500}, {"name": "JULBORD", "value": 250}]
chk["produktgrupp: hittas inget fält används lagerkategorin och det syns"] = w["group_field"] is None and signage.product_groups(sqlite3.connect(":memory:")) == ({}, None)

# --- Orderdjup och säljare: riktiga tabeller
c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
c.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, raw TEXT);
CREATE TABLE fx_orders(doc TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, total REAL, our_ref TEXT);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, ordered REAL, unit TEXT);
CREATE TABLE crm_sellers(name TEXT, refs TEXT);""")
c.executemany("INSERT INTO fx_articles VALUES(?,?,?,?)", [("1007", "Prinskorv 500 g", "st", '{"Weight": 500}'), ("007", "Prinskorv lösvikt", "kg", None), ("N1", "Nyhet", "st", None), ("KORDER", "Korder", "st", None)])
c.executemany("INSERT INTO crm_sellers VALUES(?,?)", [("Felicia Nilsson", "Felicia, FN"), ("Johanna Robén", "Johanna")])
O = [("K1", "2026-12-09", "2026-12-10", 0, 1000, "Felicia", [("1007", 100), ("KORDER", 1)]),      # i dag, Korder
     ("K2", "2026-12-09", "2026-12-11", 0, 400, "FN", [("007", 40)]),                               # i dag, övrigt
     ("K3", "2026-12-07", "2026-12-09", 0, 300, "Johanna", [("1007", 20), ("N1", 3)]),              # veckan, levereras i dag
     ("K4", "2026-12-02", "2026-12-03", 0, 5000, "Felicia Nilsson", [("1007", 500)]),               # månaden, redan levererad
     ("K5", "2026-12-09", "2026-12-12", 0, 900, "B2B", [("007", 10)]),                              # systemreferens
     ("K6", "2026-12-08", "2026-12-15", 0, 700, "Mattias Vestberg", [("1007", 10), ("KORDER", 1)]), # inte säljare
     ("K7", "2026-12-09", "2026-12-10", 1, 99999, "Felicia", [("1007", 9999)]),                     # makulerad
     ("K8", "2026-11-28", "2026-12-20", 0, 800, "Okänd Olle", [("007", 5)])]                        # lagd i november, levereras framåt
for doc, od, dd, canc, tot, ref, rows in O:
    c.execute("INSERT INTO fx_orders VALUES(?,?,?,?,?,?)", (doc, od, dd, canc, tot, ref))
    c.executemany("INSERT INTO fx_order_rows VALUES(?,?,?,?,?)", [(doc, a, a, q, "st") for a, q in rows])
c.executescript("ALTER TABLE fx_orders ADD COLUMN not_completed INTEGER DEFAULT 1; ALTER TABLE fx_orders ADD COLUMN rows_fetched INTEGER DEFAULT 1; ALTER TABLE fx_order_rows ADD COLUMN delivered REAL;")
chk["packat: saknas kolumnerna i äldre data visas inget påhittat"] = signage.packed(sqlite3.connect(":memory:"), date(2026, 12, 1), T)["packed_kg"] is None
c.execute("UPDATE fx_orders SET not_completed=0 WHERE doc IN ('K3','K4')")          # klara ordrar: K3 (20 st 1007 + 3 N1), K4 (500 st 1007)
c.execute("UPDATE fx_order_rows SET delivered=22 WHERE doc='K3' AND article_number='1007'"); c.execute("UPDATE fx_order_rows SET delivered=490 WHERE doc='K4'")
c.execute("UPDATE fx_order_rows SET delivered=999 WHERE doc='K1'")                 # Ej klar: levererat antal räknas inte som packat
pk = signage.packed(c, date(2026, 12, 1), T)
chk["packat: beställd vikt = beställt antal × vikt, alla ordrar i månaden (inte makulerade, inte Korder, inte utan vikt)"] = pk["ordered_kg"] == 50 + 40 + 10 + 250 + 10 + 5
chk["packat: packad vikt och viktskillnad bara på klara ordrar (levererat − beställt)"] = pk["packed_kg"] == 11 + 245 and pk["diff_kg"] == 1 - 5 and pk["packed_orders"] == 2
d = signage.orderdepth(c, T)
R = {r["article"]: r for r in d["rows"]}
# Ej klara: K1 (100 st 1007), K2 (40 kg 007), K5 (10 kg 007), K6 (10 st 1007), K8 (5 kg 007). Klara: K3, K4. Makulerad: K7.
chk["orderdjup: allt som ligger på order och inte är klart, oavsett leveransdag"] = R["1007"]["qty"] == 110 and R["007"]["qty"] == 55 and d["orders"] == 5 and d["from"] == "2026-12-10" and d["to"] == "2026-12-20"
chk["orderdjup: klara ordrar (hänglåset borta) och makulerade räknas inte"] = "N1" not in R and R["1007"]["qty"] < 130
c.execute("UPDATE fx_orders SET delivery_date='2026-12-05' WHERE doc='K6'")
chk["orderdjup: olevererad order från i förrgår är med"] = signage.orderdepth(c, T)["from"] == "2026-12-05" and signage.orderdepth(c, T)["orders"] == 5
c.execute("ALTER TABLE fx_orders ADD COLUMN invoice_ref TEXT DEFAULT ''"); c.execute("UPDATE fx_orders SET invoice_ref='900' WHERE doc='K8'")
chk["orderdjup: fakturerad order räknas aldrig"] = signage.orderdepth(c, T)["orders"] == 4
chk["orderdjup: vikt = antal × artikelns vikt (Fortnox gram, kg-artikel = 1)"] = R["1007"]["kg"] == 55 and R["007"]["kg"] == 55
c.execute("UPDATE fx_orders SET not_completed=1 WHERE doc='K3'"); d = signage.orderdepth(c, T); R = {r["article"]: r for r in d["rows"]}
chk["orderdjup: artikel utan vikt visas utan gissad vikt"] = R["N1"]["kg"] is None and d["no_weight"] == 1
chk["orderdjup: störst vikt först, Korder är ingen produkt"] = [r["article"] for r in d["rows"]] == ["1007", "007", "N1"]
c.execute("UPDATE fx_orders SET not_completed=0 WHERE doc='K3'")
s = signage.sellers(c, T)
S = {r["seller"]: r for r in s["rows"]}
f = S["Felicia Nilsson"]
chk["säljare: K = order med Korder, Ö = övriga, T = summan (i dag)"] = f["today"] == {"k": 1000, "o": 400, "t": 1400}
chk["säljare: vecka och månad, alias slås ihop till säljarens namn"] = f["week"]["t"] == 1400 and f["month"] == {"k": 1000, "o": 5400, "t": 6400}
chk["säljare: makulerad order räknas inte"] = f["month"]["t"] < 99999
chk["säljare: order från förra månaden räknas inte"] = "Okänd Olle" not in S
chk["säljare: B2B och Mattias visas för sig, märkta som ej säljare och sist"] = S["B2B"]["system"] and S["Mattias Vestberg"]["system"] and not f["system"] and [r["system"] for r in s["rows"]] == [False, False, True, True]
chk["säljare: summarad"] = s["total"]["today"] == {"k": 1000, "o": 1300, "t": 2300} and s["total"]["month"]["t"] == 6400 + 300 + 900 + 700
src = open(os.path.join(SRC, "signage.py"), encoding="utf-8").read()
chk["ingen AI, inget Fortnox-anrop, inga skrivningar"] = not any(x in src for x in ("_ai_call", "urlopen", "INSERT", "UPDATE", "DELETE"))

# --- röktest mot testservern: vyerna finns att välja och ritas
try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    with sync_playwright() as p:
        b = p.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
        A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
        st, j = A("GET", "/api/display/admin")
        chk["vyerna finns att välja i skärmprofilerna"] = st == 200 and all(k in j["views"] for k in ("week", "orderdepth", "sellers"))
        chk["två nya färdiga mallar finns"] = any("orderdjup" in (x.get("name") or "").lower() for x in j["profiles"]) and any("säljare försäljning" in (x.get("name") or "").lower() for x in j["profiles"])
        pid = next((x["id"] for x in j["profiles"] if "orderdjup" in (x.get("name") or "").lower()), None)
        chk["förhandsgranskning ritar Veckans försäljning utan JS-fel"] = False
        if pid:
            pg.goto(f"{B}/display?preview={pid}"); pg.wait_for_timeout(2500)
            chk["förhandsgranskning ritar Veckans försäljning utan JS-fel"] = "veckans försäljning" in pg.inner_text("body").lower() and not errs
            if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    print("UI-test:", repr(e)[:300]); chk["sidan går att öppna"] = False

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad: print(w, d, s)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
