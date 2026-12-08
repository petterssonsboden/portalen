"""Skärmvyerna Veckans försäljning, Orderdjup och Säljare försäljning – enhetstest av räknesättet (minnesdatabas, fast datum)
och röktest mot testservern (port 8099): vyerna går att välja i en skärmprofil och ritas utan JS-fel."""
import os, sys, sqlite3
from datetime import date
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import signage, insikter, kpi, sales, crm
insikter._mark_articles = lambda c, a, b: {"KORDER"}
insikter.srv = type("S", (), {"get_setting": staticmethod(lambda k, d="": d)})   # standardregler: emballage, frakt (T, 600–610)
T = date(2026, 12, 9)   # onsdag v50 (7–13 dec)
chk = {}

# --- Veckans försäljning: kpi.lines ger (orderdatum, leveransdatum, doc, kund, artikel, antal, värde, kg|None)
kpi.lines = lambda c: [("2026-12-04", "2026-12-08", "A", "1", "F1", 10, 1000.0, 4.5),     # lagd förra veckan, levereras i veckan → med
                       ("2026-12-09", "2026-12-10", "B", "1", "P1", 5, 500.0, 5.0), ("2026-12-09", "2026-12-10", "B", "1", "X9", 1, 250.0, None),
                       ("2026-12-02", "2026-12-03", "C", "2", "F1", 20, 2000.0, 9.0),      # levererad förra veckan → bara månaden
                       ("2026-11-27", "2026-11-30", "D", "2", "F1", 99, 9900.0, 44.0),     # november
                       ("2026-12-09", "2026-12-15", "E", "2", "F1", 7, 700.0, 3.0),        # lagd i dag, levereras nästa vecka → bara månaden
                       ("2026-12-09", "2027-01-04", "G", "2", "F1", 3, 300.0, 1.0)]        # levereras i januari
sales.groups = lambda c: {"F1": "Korv", "P1": "Korv"}
w = signage.week(sqlite3.connect(":memory:"), T)
chk["vecka: mån–sön, v50"] = w["from"] == "2026-12-07" and w["to"] == "2026-12-13" and w["week"] == 50
chk["vecka: allt med leveransdag i veckan räknas, även det som inte är levererat och det som beställdes tidigare"] = w["total"] == 1750
chk["vecka: utan CATEGORY någonstans används lagerkategorin, och det syns"] = w["group_field"] is None and w["groups"] == [{"name": "Korv", "value": 1500}, {"name": "Okategoriserad", "value": 250}]
chk["vecka: vikt, och hur stor del av värdet som har vikt"] = w["kg"] == 10 and w["kg_coverage"] == 86
chk["månad: hela kalendermånaden på leveransdag, även kommande leveranser"] = w["month"]["value"] == 4450 and w["month"]["kg"] == 22 and w["month"]["from"] == "2026-12-01" and w["month"]["to"] == "2026-12-31"

# produktgrupp: CATEGORY=KORV:PARISAREKP på artikelkortet – gruppen är delen före kolon, oavsett vilket fält texten står i
g = sqlite3.connect(":memory:"); g.execute("CREATE TABLE fx_articles(article_number TEXT, raw TEXT, detail TEXT, active INTEGER DEFAULT 1)")
g.executemany("INSERT INTO fx_articles(article_number, raw, detail) VALUES(?,?,?)", [
    ("F1", '{"ArticleNumber":"F1","Description":"KORV"}', '{"Note":"CATEGORY=KORV:PARISAREKP"}'), ("P1", '{}', '{"Note":"Pall 40\\ncategory = korv:PRINS; EAN ok"}'),
    ("S1", '{"StockPlace":"CATEGORY=SÄSONG"}', None), ("X9", '{}', '{"Note":"CATEGORY=FÄRDIGMAT:SOPPA","Manufacturer":"x"}'), ("Z1", '{}', '{"Note":"ingen kategori"}'), ("Z2", 'trasig json', None),
    ("T1", '{}', '{"Note":"CATEGORY=\\nPACK_SIZE=18\\nVIKT=true"}'), ("T2", '{}', '{"Note":"CATEGORY=\\nVIKT=true"}'), ("T3", '{}', '{"Note":"VIKT=true\\nCATEGORY=CHARK\\nPACK_SIZE=6"}')])
pg, fld = signage.product_groups(g)
chk["produktgrupp: CATEGORY=KORV:PARISAREKP ger gruppen KORV (skiftläge och mellanslag spelar ingen roll)"] = pg == {"F1": "KORV", "P1": "KORV", "S1": "SÄSONG", "X9": "FÄRDIGMAT", "T3": "CHARK"} and "5 av 9" in fld
chk["produktgrupp: tom CATEGORY= ger ingen grupp – nästa rad (PACK_SIZE, VIP) blir aldrig ett gruppnamn"] = "T1" not in pg and "T2" not in pg and not any("VIKT" in v or "PACK" in v or "\\" in v for v in pg.values())
w2 = signage.week(g, T)
chk["vecka: grupperas enligt CATEGORY, artiklar utan hamnar under OKATEGORISERAD"] = w2["groups"] == [{"name": "KORV", "value": 1500}, {"name": "FÄRDIGMAT", "value": 250}] and "CATEGORY" in w2["group_field"]
chk["vecka: skärmen ser hur många artikelkort som är hämtade"] = w2["group_status"] == {"articles": 6, "fetched": 4}
chk["produktgrupp: benämningen KORV räcker inte – bara CATEGORY= räknas"] = signage.product_groups(sqlite3.connect(":memory:")) == ({}, None)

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
pk = signage.packed(c, date(2026, 12, 1), date(2026, 12, 31))
chk["packat: beställd vikt = beställt antal × vikt, alla ordrar i månaden (inte makulerade, inte Korder, inte utan vikt)"] = pk["ordered_kg"] == 50 + 40 + 10 + 250 + 10 + 5 + 5   # även K8: lagd i november, levereras i december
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
# ordervärde: exkl. moms och utan emballage
v = sqlite3.connect(":memory:"); v.row_factory = sqlite3.Row
v.executescript("""CREATE TABLE fx_orders(doc TEXT, order_date TEXT, cancelled INTEGER DEFAULT 0, total REAL, our_ref TEXT, raw TEXT);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, ordered REAL, price REAL, total REAL); CREATE TABLE crm_sellers(name TEXT, refs TEXT);""")
v.executemany("INSERT INTO fx_orders VALUES(?,?,0,?,?,?)", [("V1", "2026-12-09", 1220, "Felicia", '{"Total": 1220, "Net": 1100, "VATIncluded": false}'),     # 1000 varor + 100 emballage + moms
              ("V2", "2026-12-09", 1120, "Felicia", '{"Total": 1120, "Net": 1000, "VATIncluded": true}'),                                                 # priser inkl. moms
              ("V3", "2026-12-09", 560, "Felicia", '{"Total": 560, "Net": 500}'), ("V4", "2026-12-09", 336, "Felicia", None)])                           # rader utan pris · inget alls hämtat
v.executemany("INSERT INTO fx_order_rows VALUES(?,?,?,?,?,?)", [("V1", "F1", "Falukorv", 10, 100, 1000), ("V1", "601", "SRS back", 2, 50, 100), ("V2", "F1", "Falukorv", 10, 112, 1120), ("V3", "F1", "Falukorv", 5, None, None)])
chk["ordervärde: raden SRS back (art.nr 601) är emballage enligt säljreglerna"] = insikter.excluder()("601") and not insikter.excluder()("F1")
ov = signage.order_values(v, "2026-12-01")
chk["ordervärde: emballage och moms räknas inte (1 220 kr på ordern blir 1 000)"] = ov("V1") == 1000
chk["ordervärde: order med priser inkl. moms räknas om till exkl. moms"] = round(ov("V2")) == 1000
chk["ordervärde: saknas radpriser används orderns nettobelopp, i sista hand totalen"] = ov("V3") == 500 and ov("V4") == 336
chk["säljare: summan på skärmen är exkl. moms och utan emballage"] = signage.sellers(v, T)["rows"][0]["today"]["t"] == 1000 + 1000 + 500 + 336
src = open(os.path.join(SRC, "signage.py"), encoding="utf-8").read()
chk["ingen AI, inget Fortnox-anrop, inga skrivningar"] = not any(x in src for x in ("_ai_call", "urlopen", "INSERT", "UPDATE", "DELETE"))

# --- röktest mot testservern: vyerna finns att välja och ritas
# --- Viktiga varor: VIP=true och PACK_SIZE på artikelkortet, per leveransdag, bara det som inte är klart
v = sqlite3.connect(":memory:"); v.row_factory = sqlite3.Row
v.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, raw TEXT, detail TEXT, active INTEGER DEFAULT 1);
CREATE TABLE fx_orders(doc TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, not_completed INTEGER DEFAULT 1, rows_fetched INTEGER DEFAULT 1, invoice_ref TEXT DEFAULT '');
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, unit TEXT, ordered REAL, delivered REAL);""")
v.executemany("INSERT INTO fx_articles(article_number, description, unit, raw, detail) VALUES(?,?,?,?,?)", [
    ("A1", "älgkorv 250g", "st", "{}", '{"Note": "CATEGORY=KORV:VILT VIP=true PACK_SIZE=18"}'),
    ("A2", "köttfärs mald lv", "kg", '{"Note": "VIP = TRUE"}', None),
    ("A3", "falukorv", "st", "{}", '{"Note": "VIP=false PACK_SIZE=12"}'),
    ("A4", "prinskorv", "st", "{}", '{"Note": "CATEGORY=KORV"}')])
v.executemany("INSERT INTO fx_orders(doc, order_date, delivery_date, cancelled, not_completed, invoice_ref) VALUES(?,?,?,?,?,?)", [
    ("V1", "2026-12-07", "2026-12-08", 0, 1, ""), ("V2", "2026-12-07", "2026-12-09", 0, 1, ""), ("V3", "2026-12-07", "2026-12-09", 0, 0, ""),
    ("V4", "2026-12-07", "2026-12-09", 1, 1, ""), ("V5", "2026-12-01", "2026-12-04", 0, 1, ""), ("V6", "2026-12-07", "2026-12-09", 0, 1, "55")])
v.executemany("INSERT INTO fx_order_rows VALUES(?,?,?,?,?,?)", [
    ("V1", "A1", "", "st", 27, 0), ("V1", "A2", "", "kg", 325, 0), ("V1", "A3", "", "st", 50, 0), ("V1", "A4", "", "st", 9, 0),
    ("V2", "A1", "", "st", 9, 0), ("V2", "A1", "", "st", 9, 0), ("V3", "A1", "", "st", 500, 500), ("V4", "A1", "", "st", 700, 0), ("V5", "A2", "", "kg", 40, 0), ("V6", "A1", "", "st", 900, 0)])
kpi._weights = lambda c: {"A1": 0.25, "A2": 1.0}
fl = signage.article_flags(v)
chk["artikelkort: VIP=true/false och PACK_SIZE läses var de än står"] = fl["A1"] == {"vip": True, "pack": 18.0} and fl["A2"]["vip"] is True and fl["A3"] == {"vip": False, "pack": 12.0} and "A4" not in fl
import json as _json
v.execute("INSERT INTO fx_articles(article_number, description, unit, raw, detail) VALUES('A5','renkorv 250g','st','{}',?)", (_json.dumps({"Note": "CATEGORY=KORV:VILT\r\nVIP=true\r\nPACK_SIZE=18\r\nEAN_BOX=123"}),))
v.execute("INSERT INTO fx_articles(article_number, description, unit, raw, detail) VALUES('A6','hjortkorv 250g','st','{}',?)", (_json.dumps({"Note": "DELIVERY=X\nVIP=false\nPACK_SIZE=12"}),))
fl = signage.article_flags(v)
chk["artikelkort: nycklar på egna rader i anteckningen hittas (radbrytning sparad som \\n i artikelkortet)"] = fl["A5"] == {"vip": True, "pack": 18.0} and fl["A6"] == {"vip": False, "pack": 12.0}
vv = signage.vip(v, T); D = {x["date"]: {r["article"]: r for r in x["rows"]} for x in vv["days"]}
chk["viktiga varor: bara VIP=true, per leveransdag i datumordning"] = [x["date"] for x in vv["days"]] == ["2026-12-04", "2026-12-08", "2026-12-09"] and set(D["2026-12-08"]) == {"A1", "A2"}
chk["viktiga varor: antal, vikt och backar (antal / PACK_SIZE, inte för kg-varor)"] = D["2026-12-08"]["A1"]["qty"] == 27 and D["2026-12-08"]["A1"]["kg"] == 6.75 and D["2026-12-08"]["A1"]["crates"] == 1.5 and D["2026-12-08"]["A2"]["kg"] == 325 and D["2026-12-08"]["A2"]["crates"] is None
chk["viktiga varor: klara, makulerade och fakturerade ordrar räknas inte; rader på samma dag läggs ihop"] = D["2026-12-09"]["A1"]["qty"] == 18 and len(D["2026-12-09"]) == 1
chk["viktiga varor: försenad leveransdag är med och markeras"] = vv["days"][0]["late"] is True and vv["days"][2]["late"] is False and D["2026-12-04"]["A2"]["qty"] == 40
od = {r["article"]: r for r in signage.orderdepth(v, T)["rows"]}
chk["orderdjup: backar (antal / PACK_SIZE) och VIP-märke på raden, inga backar för kg-varor eller utan PACK_SIZE"] = od["A1"]["crates"] == 2.5 and od["A1"]["vip"] is True and od["A2"]["crates"] is None and od["A3"]["crates"] == round(50 / 12, 1) and od["A3"]["vip"] is False and od["A4"]["crates"] is None
chk["viktiga varor: utan VIP på någon artikel blir listan tom, inget påhittat"] = signage.vip(g, T)["days"] == [] if "g" in dir() else True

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
        chk["vyerna finns att välja i skärmprofilerna"] = st == 200 and all(k in j["views"] for k in ("week", "orderdepth", "sellers", "vip"))
        chk["två nya färdiga mallar finns"] = any("orderdjup" in (x.get("name") or "").lower() for x in j["profiles"]) and any("säljare försäljning" in (x.get("name") or "").lower() for x in j["profiles"])
        vid = next((x["id"] for x in j["profiles"] if "viktiga varor" in (x.get("name") or "").lower()), None)
        chk["mallen Veckans viktiga varor finns och ritas utan JS-fel"] = False
        if vid:
            pg.goto(f"{B}/display?preview={vid}"); pg.wait_for_timeout(2500)
            chk["mallen Veckans viktiga varor finns och ritas utan JS-fel"] = "viktiga varor" in pg.inner_text("body").lower() and not errs
            pg.screenshot(path="/tmp/vip_tom.png")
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
