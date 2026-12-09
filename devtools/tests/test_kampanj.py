"""Kampanjuppföljning – enhetstest av räknesättet (minnesdatabas, fast datum) och röktest av sidan mot port 8099."""
import os, sys, sqlite3
from datetime import date
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import kampanj, insikter
insikter._mark_articles = lambda c, a, b: {"KORDER"}
insikter.srv = type("S", (), {"get_setting": staticmethod(lambda k, d="": d)})
T = date(2026, 12, 9)   # onsdag v50
chk = {}
chk["kampanjvecka: mån–tor hör till veckan, fre–sön till nästa (levereras på måndagen)"] = [kampanj.camp_week(date(2026, 12, d)).isoformat() for d in (7, 10, 11, 12, 13, 14)] == ["2026-12-07"] * 2 + ["2026-12-14"] * 4

c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
c.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, raw TEXT);
CREATE TABLE fx_customers(customer_number TEXT, price_list TEXT);
CREATE TABLE fx_orders(doc TEXT, customer_number TEXT, customer_name TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, total REAL, our_ref TEXT, raw TEXT);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, unit TEXT, ordered REAL, delivered REAL, price REAL, total REAL);
CREATE TABLE crm_sellers(name TEXT, refs TEXT);""")
c.executemany("INSERT INTO fx_articles VALUES(?,?,?,?)", [("1007", "Prinskorv", "kg", None), ("1026", "Julkorv 300 g", "st", '{"Weight": 300}'), ("601", "SRS back", "st", None), ("KORDER", "Korder", "st", None)])
c.executemany("INSERT INTO fx_customers VALUES(?,?)", [("30015", "ICA"), ("40001", "COOP"), ("30020", "ICA"), ("30030", "ICA")])
c.execute("INSERT INTO crm_sellers VALUES('Felicia Nilsson','Felicia')")
def order(doc, cn, name, dd, ref, rows, kor=True, canc=0):
    c.execute("INSERT INTO fx_orders VALUES(?,?,?,?,?,?,?,?,NULL)", (doc, cn, name, "2026-11-01", dd, canc, 0, ref))
    for a, q, p in rows:
        c.execute("INSERT INTO fx_order_rows VALUES(?,?,?,?,?,NULL,?,?)", (doc, a, a, "st", q, p, q * p))
    if kor:
        c.execute("INSERT INTO fx_order_rows VALUES(?,'KORDER','Korder','st',1,NULL,0,0)", (doc,))
order("A1", "30015", "ICA Kvantum Boden", "2026-12-04", "B2B", [("1007", 240, 96.03)])                 # fredag v49 → kampanj v50
order("A2", "30015", "ICA Kvantum Boden", "2026-12-08", "Felicia", [("1026", 100, 18.81), ("601", 4, 50)])  # tisdag v50, emballage räknas inte
order("A3", "40001", "Coop Luleå", "2026-12-09", "B2B", [("1026", 50, 18.81)])
order("A4", "30020", "ICA Maxi", "2026-12-08", "B2B", [("1007", 999, 99)], kor=False)                 # utan KORDER – ingen kampanjorder
order("A5", "30020", "ICA Maxi", "2026-12-08", "B2B", [("1007", 999, 96)], canc=1)                    # makulerad
order("A6", "30015", "ICA Kvantum Boden", "2026-12-11", "B2B", [("1007", 10, 96)])                    # fredag v50 → kampanj v51
for i, dd in enumerate(("2026-11-17", "2026-11-24", "2026-12-01")):                                   # ICA Nära: tre tidigare kampanjveckor, inget v50
    order(f"H{i}", "30030", "ICA Nära", dd, "B2B", [("1026", 40, 18.81)])
order("H9", "30020", "ICA Maxi", "2026-12-01", "B2B", [("1026", 10, 18.81)])                          # bara en tidigare order → inte "brukar köpa"
d = kampanj.build(c, T)
w = d["week"]
chk["vald vecka är pågående kampanjvecka v50"] = d["selected"] == "2026-12-07" and w["nr"] == 50
chk["bara ordrar med raden KORDER räknas, inte makulerade"] = w["orders"] == 3 and w["customers"] == 2
chk["värde exkl. emballage: 240×96,03 + 100×18,81 + 50×18,81"] = w["value"] == round(240 * 96.03 + 100 * 18.81 + 50 * 18.81)
chk["kg: kg-artikel rakt av, styckartikel × vikt"] = w["kg"] == 240 + 30 + 15
chk["fredagsavgången 4/12 hör till v50, fredagen 11/12 till v51"] = {x["nr"]: x["orders"] for x in d["weeks"]}.get(51) == 1 and any(x["future"] for x in d["weeks"])
L = {x["name"]: x for x in w["by_list"]}
chk["per kedja (prislista): ICA och COOP"] = L["ICA"]["orders"] == 2 and L["COOP"]["value"] == round(50 * 18.81)
P = {x["name"]: x for x in w["by_placer"]}
chk["vem lade ordern: kunden själv (B2B) eller säljaren"] = P["Kunden själv (B2B)"]["orders"] == 2 and P["Felicia Nilsson"]["orders"] == 1
wk = next(x for x in d["weeks"] if x["nr"] == 50)
chk["veckoraden: 2 lagda av kunden, 1 av säljare"] = wk["by_customer_self"] == 2 and wk["by_seller"] == 1
chk["kunder som köpt, störst först"] = [x["name"] for x in w["buyers"]] == ["ICA Kvantum Boden", "Coop Luleå"] and w["buyers"][0]["by"] == ["Felicia Nilsson", "Kunden själv (B2B)"]
chk["brukar köpa men inte den här veckan: ICA Nära (3 veckor), inte ICA Maxi (1 order)"] = [(x["name"], x["weeks"]) for x in w["missing"]] == [("ICA Nära", 3)]
A = {x["article"]: x for x in w["articles"]}
chk["artiklar: emballage och KORDER är inte med"] = set(A) == {"1007", "1026"}
chk["artikel mot snittet de åtta veckorna före (julkorv 150 mot 130/8)"] = A["1026"]["qty"] == 150 and A["1026"]["avg_qty"] == round(130 / 8, 1) and A["1026"]["weeks_sold"] == 3 and A["1007"]["diff_pct"] is None
d2 = kampanj.build(c, T, week="2026-12-03")
chk["annan vecka går att välja (v49)"] = d2["week"]["nr"] == 49 and d2["week"]["orders"] == 2
# Förslag på artiklar till en kampanjvecka (Mattias 2026-12-08): ur kampanjordrarna, 4 veckor mellan, högtid, 7 packade + 2 lösvikt
from datetime import timedelta
_old_srv = getattr(kampanj, "srv", None)
kampanj.srv = type("S", (), {"get_setting": staticmethod(lambda k, d="": d)})
s2 = sqlite3.connect(":memory:"); s2.row_factory = sqlite3.Row
s2.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, sales_price REAL, active INTEGER DEFAULT 1, raw TEXT);
CREATE TABLE fx_customers(customer_number TEXT, price_list TEXT);
CREATE TABLE fx_orders(doc TEXT, customer_number TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, unit TEXT, ordered REAL, delivered REAL, price REAL, total REAL);
CREATE TABLE fx_prices(price_list TEXT, article_number TEXT, from_qty REAL, price REAL);""" + kampanj.SCHEMA)
for i in range(1, 11):
    s2.execute("INSERT INTO fx_articles VALUES(?,?,?,?,1,NULL)", (f"P{i}", f"Packad {i}", "st", 20.0))
for i in range(1, 4):
    s2.execute("INSERT INTO fx_articles VALUES(?,?,?,?,1,NULL)", (f"L{i}", f"Lösvikt {i}", "kg", 90.0))
s2.execute("INSERT INTO fx_articles VALUES('JUL','Julkorv','st',25.0,1,NULL)"); s2.execute("INSERT INTO fx_articles VALUES('GAM','Utgången','st',25.0,0,NULL)")
s2.execute("INSERT INTO fx_articles VALUES('601','SRS back','st',50.0,1,NULL)"); s2.execute("INSERT INTO fx_articles VALUES('KORDER','Korder','st',0,1,NULL)")
s2.executemany("INSERT INTO fx_customers VALUES(?,?)", [("S1", "ICA"), ("S2", "COOP")])
_n = [0]
def so(cn, dd, rows, canc=0):
    _n[0] += 1; doc = f"S{_n[0]}"
    s2.execute("INSERT INTO fx_orders VALUES(?,?,?,?)", (doc, cn, dd.isoformat(), canc))
    for a_, v_ in rows:
        s2.execute("INSERT INTO fx_order_rows VALUES(?,?,'st',1,NULL,?,?)", (doc, a_, v_, v_))
    s2.execute("INSERT INTO fx_order_rows VALUES(?,'KORDER','st',1,NULL,0,0)", (doc,))
MON = date(2026, 12, 21)                      # veckan som ska planeras: v52
for k in range(1, 9):                         # åtta veckor bakåt: P1 säljer mest, P10 minst; L1 > L2 > L3
    dd = date(2026, 12, 8) - timedelta(weeks=k)
    so("S1", dd, [(f"P{i}", 1100 - 100 * i) for i in range(1, 11)] + [(f"L{i}", 500 - 100 * i) for i in range(1, 4)] + [("601", 5000), ("GAM", 9000)])
so("S1", date(2026, 12, 1), [("P10", 99999)], canc=1)                 # makulerad räknas inte
so("S2", date(2026, 12, 1), [("P9", 99999)])                          # annan kedja räknas inte
so("S1", date(2025, 12, 23), [("JUL", 6000)]); so("S1", date(2026, 12, 1), [("JUL", 50)])   # julkorv: sålde stort samma vecka förra året
cid = s2.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('v50','ICA','2026-12-07','2026-12-11','publicerad')").lastrowid   # två veckor före v52
s2.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price, min_order, message) VALUES(?,?,?,?,?,?)", (cid, "P1", 8, 29.9, 6, "Bra vara"))
cid0 = s2.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('v49','ICA','2026-11-30','2026-12-04','publicerad')").lastrowid   # tre veckor före v52
s2.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?,?,?)", (cid0, "JUL", 5))
cid2 = s2.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('v46','ICA','2026-11-09','2026-11-13','publicerad')").lastrowid  # sex veckor före
s2.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, rec_price) VALUES(?,?,?,?)", (cid2, "P2", 9, 24.9))
cid3 = s2.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('v52','ICA','2026-12-21','2026-12-25','publicerad')").lastrowid
s2.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?,?,?)", (cid3, "P3", 5))
S = kampanj.week_suggestions(s2, "ICA", MON, T)
SA = [x["article"] for x in S["rows"]]; SM = {x["article"]: x for x in S["rows"]}
chk["förslag: 7 konsumentpackade och 2 lösvikt, det som sålt mest på kampanjorder först"] = [x for x in SA if not SM[x]["bulk"]] == ["JUL", "P2", "P4", "P5", "P6", "P7", "P8"] and [x for x in SA if SM[x]["bulk"]] == ["L1", "L2"]
chk["förslag: artikel som låg på kampanj för två veckor sedan föreslås inte (minst 4 veckor), sex veckor sedan går bra"] = "P1" not in SA and "P2" in SA and "6 veckor före" in " ".join(SM["P2"]["why"])
chk["förslag: högtid – julkorven sålde stort samma vecka förra året och får komma efter tre veckor i stället för fyra, märkt"] = SM["JUL"]["season"] is True and any("högtid" in y for y in SM["JUL"]["why"]) and any("tillåtet vid högtid" in y for y in SM["JUL"]["why"])
chk["förslag: det som redan ligger i veckan, emballage, KORDER, inaktiva, makulerade och andra kedjors ordrar är inte med"] = not ({"P3", "601", "KORDER", "GAM"} & set(SA)) and SM["P8"]["recent"] == 8 * 300
chk["förslag: villkoren är de från förra gången (rabatt, utpris); saknas de: 3 % och brutto för ca 22 % butiksmarginal"] = SM["P2"]["discount_pct"] == 9 and SM["P2"]["rec_price"] == 24.9 \
    and SM["P4"]["discount_pct"] == 3 and SM["P4"]["rec_price"] == round(20 * 0.97 / 0.78 * 1.12) and "rec_price" in SM["P4"]["standard"] and "rec_price" not in SM["P2"]["standard"]
chk["förslag: ingenting sparas av att be om förslag"] = s2.execute("SELECT COUNT(*) FROM camp_rows").fetchone()[0] == 4
s2.execute("UPDATE camp_rows SET article_number='JUL' WHERE camp_id=? AND article_number='JUL'", (cid0,))
S4 = kampanj.week_suggestions(s2, "ICA", MON, T, busy={MON + timedelta(weeks=1): {"P2", "JUL"}})
chk["förslag: det som redan föreslås för veckan efter föreslås inte (inte heller vid högtid)"] = not ({"P2", "JUL"} & {x["article"] for x in S4["rows"]})
s2.execute("DELETE FROM camp_rows WHERE camp_id=?", (cid0,))
cid00 = s2.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('v50b','ICA','2026-12-07','2026-12-11','utkast')").lastrowid
s2.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?,?,?)", (cid00, "JUL", 5))
S5 = kampanj.week_suggestions(s2, "ICA", MON, T)
chk["förslag: högtid två veckor före – för tätt, föreslås inte"] = "JUL" not in {x["article"] for x in S5["rows"]}
S3 = kampanj.week_suggestions(s2, "WILLYS", MON, T)
chk["förslag: kedja utan egna kampanjordrar får förslag ur alla kedjors, och det sägs"] = S3["basis"] == "alla kedjor" and len(S3["rows"]) > 0
if _old_srv is not None:
    kampanj.srv = _old_srv
insikter._mark_articles = lambda c, a, b: set()
chk["saknas artikeln KORDER sägs det, inget räknas"] = kampanj.build(c, T)["has_mark"] is False
src = open(os.path.join(SRC, "kampanj.py"), encoding="utf-8").read()
import re
chk["ingen AI, inget Fortnox-anrop, inga skrivningar i Fortnox-tabellerna"] = not any(x in src for x in ("_ai_call", "urlopen", "api_get", "api_post")) and not re.search(r"(INSERT INTO|UPDATE|DELETE FROM)\s+(fx_|items|r_)", src)
try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P2 = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    with sync_playwright() as p:
        b = p.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P2, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        st, j = pg.evaluate(P2, ["GET", "/api/kampanj"])
        chk["API:t svarar"] = st == 200 and "weeks" in j
        pg.goto(B + "/kampanj"); pg.wait_for_timeout(2000)
        txt = pg.inner_text("body")
        chk["sidan går att öppna utan JS-fel"] = "Kampanjer" in txt and ("Kampanjveckor" in txt or "KORDER" in txt) and not errs
        chk["menyn finns på sidan"] = pg.locator("#psNavB").count() == 1
        # ---- kampanjregistret: lägg upp, ändra, kopiera, ta bort (testkopians databas via API – inga Fortnox-anrop)
        import sqlite3 as _s
        db = _s.connect(os.path.join(os.environ.get("PS_TEST_DIR", "/tmp/ip/live"), "lager.db"), timeout=20)
        db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active) VALUES('KT1','Kampanjtestkorv 300 g','st',20,1)")
        db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active) VALUES('KT2','Kampanjtestsylta','kg',109,1)")
        db.execute("INSERT OR REPLACE INTO fx_prices(price_list, article_number, from_qty, price) VALUES('KTLISTA','KT1',0,19.00)"); db.commit(); db.close()
        A = lambda m, u, body=None: pg.evaluate(P2, [m, u, body])
        st, lst = A("GET", "/api/kampanjer")
        chk["registret: prislistor från Fortnox går att välja"] = st == 200 and "KTLISTA" in lst["price_lists"] and lst["can_edit"]
        st, k = A("POST", "/api/kampanjer", {"name": "Vecka 52 test", "price_list": "KTLISTA", "date_from": "2026-12-21", "date_to": "2026-12-25"})
        chk["registret: ny kampanj skapas som utkast"] = st == 201 and k["status"] == "utkast" and k["week"] == 52
        st, k2 = A("PUT", f"/api/kampanjer/{k['id']}", {"rows": [{"article": "KT1", "discount_pct": "1", "rec_price": "22", "min_order": 25, "per_back": 50, "message": "Julvecka"}, {"article": "KT2", "discount_pct": 5}]})
        r1, r2 = k2["rows"]
        chk["registret: ordinarie pris från prislistan, kampanjnetto = pris minus rabatt (19,00 − 1 % = 18,81)"] = st == 200 and r1["price"] == 19 and r1["price_source"] == "prislista" and r1["net"] == 18.81
        chk["registret: marginal vid rek. utpris räknas på pris exkl. 12 % moms (22,00 → 4,24 %)"] = r1["margin_pct"] == 4.24
        chk["registret: artikel utan pris i listan visar artikelpriset och märks"] = r2["price"] == 109 and r2["price_source"] == "artikelpris" and r2["net"] == 103.55
        chk["registret: okänd artikel, dubblett och orimlig rabatt stoppas"] = A("PUT", f"/api/kampanjer/{k['id']}", {"rows": [{"article": "FINNSINTE"}]})[0] == 400 \
            and A("PUT", f"/api/kampanjer/{k['id']}", {"rows": [{"article": "KT1"}, {"article": "KT1"}]})[0] == 400 and A("PUT", f"/api/kampanjer/{k['id']}", {"rows": [{"article": "KT1", "discount_pct": 150}]})[0] == 400
        chk["registret: ett stoppat sparande lämnar raderna orörda"] = len(A("GET", f"/api/kampanjer/{k['id']}")[1]["rows"]) == 2
        st, kc = A("POST", "/api/kampanjer", {"name": "Vecka 53 test", "price_list": "KTLISTA", "date_from": "2026-12-28", "date_to": "2027-01-01", "copy_from": k["id"]})
        chk["registret: kopiera till ny vecka tar med artiklar och rabatter"] = st == 201 and [(x["article"], x["discount_pct"]) for x in kc["rows"]] == [("KT1", 1), ("KT2", 5)] and kc["status"] == "utkast"
        A("PUT", f"/api/kampanjer/{k['id']}", {"status": "publicerad"})
        chk["registret: publicerad kampanj går inte att ta bort, utkast går"] = A("DELETE", f"/api/kampanjer/{k['id']}")[0] == 400 and A("DELETE", f"/api/kampanjer/{kc['id']}")[0] == 200
        chk["registret: fel datum stoppas"] = A("POST", "/api/kampanjer", {"name": "X", "price_list": "KTLISTA", "date_from": "2026-12-28", "date_to": "2026-12-20"})[0] == 400
        A("PUT", f"/api/kampanjer/{k['id']}", {"status": "avslutad"})
        # ---- veckovyn: enkel administration, varje ruta sparas direkt
        import time as _t
        PL = "KTV%d" % (_t.time() % 100000)   # egen prislista per körning
        db = _s.connect(os.path.join(os.environ.get("PS_TEST_DIR", "/tmp/ip/live"), "lager.db"), timeout=20)
        db.execute("INSERT OR REPLACE INTO fx_prices(price_list, article_number, from_qty, price) VALUES(?,'KT1',0,19.00)", (PL,))
        db.execute("INSERT OR REPLACE INTO fx_prices(price_list, article_number, from_qty, price) VALUES(?,'KT2',0,109.00)", (PL,)); db.commit(); db.close()
        st, v = A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-02&till=2027-04")
        chk["veckovy: veckorna finns utan att man skapar dem (v2–v4, tomma)"] = st == 200 and [x["week"] for x in v["weeks"]] == [2, 3, 4] and all(x["id"] is None and x["rows"] == [] for x in v["weeks"]) and v["weeks"][0]["monday"] == "2027-01-11"
        st, o = A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-11", "article": "KT1"})
        chk["veckovy: första artikeln skapar veckans kampanj, aktiv direkt, standardrabatt 3 %"] = st == 200 and o["row"]["price"] == 19 and o["row"]["discount_pct"] == 3 and o["row"]["net"] == 18.43 and A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-02&till=2027-02")[1]["weeks"][0]["active"]
        st, o = A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-11", "article": "KT1", "discount_pct": "5", "per_back": 50, "min_order": 25})
        chk["veckovy: en ruta sparas åt gången (rabatt 5 % → 18,05)"] = st == 200 and o["row"]["net"] == 18.05 and o["row"]["per_back"] == 50
        st, o = A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-11", "article": "KT1", "price": "18,81"})
        chk["veckovy: skriver man priset räknas rabatten ut (18,81 av 19,00 = 1 %)"] = st == 200 and o["row"]["net"] == 18.81 and round(o["row"]["discount_pct"], 2) == 1.0 and o["row"]["per_back"] == 50
        chk["veckovy: pris över ordinarie pris stoppas, okänd artikel stoppas"] = A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-11", "article": "KT1", "price": 25})[0] == 400 and A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-11", "article": "NEJ"})[0] == 400
        st, o2 = A("PUT", "/api/kampanjer/rad", {"lista": PL, "monday": "2027-01-18", "article": "KT1"})
        chk["veckovy: antal i back och min order följer med artikeln till nästa vecka"] = o2["row"]["per_back"] == 50 and o2["row"]["min_order"] == 25 and round(o2["row"]["discount_pct"], 2) == 1.0
        # förslag från förra gången artikeln låg på kampanj (Mattias 2026-12-08): min order, utpris, meddelande – och rabatt bara om den var under 11 %
        PL2 = PL + "B"
        A("PUT", "/api/kampanjer/rad", {"lista": PL2, "monday": "2027-03-01", "article": "KT1", "discount_pct": 8, "rec_price": "29,90", "min_order": 12, "message": "Nyhet i disken"})
        A("PUT", "/api/kampanjer/rad", {"lista": PL2, "monday": "2027-03-08", "article": "KT1", "discount_pct": 20, "message": ""})
        st, s3 = A("PUT", "/api/kampanjer/rad", {"lista": PL2, "monday": "2027-03-15", "article": "KT1"}); r3 = s3["row"]
        chk["förslag: min order, utpris och meddelande följer med till nästa kampanjvecka; rabatt över 11 % föreslås inte – den senaste under 11 % används (8 %)"] = st == 200 and r3["min_order"] == 12 and r3["rec_price"] == 29.9 and r3["message"] == "Nyhet i disken" and r3["discount_pct"] == 8
        import kampanj as _k
        chk["förslag: exakt 11 % räknas inte som lägre än 11; utan tidigare kampanj föreslås inget"] = A("PUT", "/api/kampanjer/rad", {"lista": PL2, "monday": "2027-03-15", "article": "KT1", "discount_pct": 11})[0] == 200 and A("PUT", "/api/kampanjer/rad", {"lista": PL2, "monday": "2027-03-22", "article": "KT1"})[1]["row"]["discount_pct"] == 8 and _k.SUGGEST_MAX_DISCOUNT == 11
        chk["veckovy: kopiera förra veckan stoppas om veckan redan har artiklar"] = A("POST", "/api/kampanjer/vecka", {"lista": PL, "monday": "2027-01-18", "copy_prev": True})[0] == 400
        chk["veckovy: kopiera förra veckan till en tom vecka"] = A("DELETE", f"/api/kampanjer/rad?id={o2['id']}&artikel=KT1")[0] == 200 and A("POST", "/api/kampanjer/vecka", {"lista": PL, "monday": "2027-01-18", "copy_prev": True})[0] == 200 \
            and round(A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-03&till=2027-03")[1]["weeks"][0]["rows"][0]["discount_pct"], 2) == 1.0
        A("POST", "/api/kampanjer/vecka", {"lista": PL, "monday": "2027-01-18", "active": False})
        chk["veckovy: Aktiv går att slå av"] = A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-03&till=2027-03")[1]["weeks"][0]["active"] is False
        # i webbläsaren
        pg.goto(B + "/kampanj"); pg.wait_for_timeout(1500); pg.click("[data-tab=reg]"); pg.wait_for_timeout(1200)
        pg.select_option("#fLista", PL); pg.wait_for_timeout(900); pg.fill("#fFran", "2027-02"); pg.press("#fFran", "Tab"); pg.wait_for_timeout(900); pg.fill("#fTill", "2027-04"); pg.press("#fTill", "Tab"); pg.wait_for_timeout(1200)
        W2, W4 = '.wk[data-m="2027-01-11"]', '.wk[data-m="2027-01-25"]'
        chk["veckovy: sidan visar veckorna under varandra med gula rutor"] = pg.locator("#reg .wk").count() == 3 and pg.input_value(f'{W2} tr[data-a="KT1"] [data-f=price]') == "18,81" and pg.locator("td.y").count() > 5
        pg.fill(f"{W4} .add", "KT2"); pg.press(f"{W4} .add", "Tab"); pg.wait_for_timeout(1300)
        chk["veckovy: skriv artikelnummer på sista raden – artikeln läggs till"] = pg.locator(f'{W4} tr[data-a="KT2"]').count() == 1 and "109,00" in pg.inner_text(f'{W4} tr[data-a="KT2"]')
        pg.fill(f'{W4} tr[data-a="KT2"] [data-f=discount_pct]', "5"); pg.press(f'{W4} tr[data-a="KT2"] [data-f=discount_pct]', "Tab"); pg.wait_for_timeout(1000)
        chk["veckovy: rabatten sparas när man lämnar rutan och priset räknas ut (103,55)"] = pg.input_value(f'{W4} tr[data-a="KT2"] [data-f=price]') == "103,55" \
            and A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-04&till=2027-04")[1]["weeks"][0]["rows"][0]["discount_pct"] == 5
        pg.fill(f'{W4} tr[data-a="KT2"] [data-f=rec_price]', "139"); pg.press(f'{W4} tr[data-a="KT2"] [data-f=rec_price]', "Tab"); pg.wait_for_timeout(1000)
        chk["veckovy: Kampanj netto % räknas ut från Förslag brutto (139 → 16,56)"] = pg.inner_text(f'{W4} tr[data-a="KT2"] .mar') == "16,56"
        pg.on("dialog", lambda d: d.accept()); pg.click(f'{W4} tr[data-a="KT2"] [data-del]'); pg.wait_for_timeout(900)
        chk["veckovy: × tar bort artikeln ur veckan"] = pg.locator(f'{W4} tr[data-a="KT2"]').count() == 0 and A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-04&till=2027-04")[1]["weeks"][0]["rows"] == []
        st, fj = A("GET", f"/api/kampanjer/forslag?lista={PL}&monday=2027-01-25")
        pg.click(f"{W4} [data-sug]"); pg.wait_for_timeout(1200)
        chk["förslag på sidan: knappen Föreslå artiklar öppnar en ruta under veckan, och inget sparas av det"] = st == 200 and "rows" in fj and pg.locator(f"{W4} .sug").count() == 1 and A("GET", f"/api/kampanjer/veckor?lista={PL}&fran=2027-04&till=2027-04")[1]["weeks"][0]["rows"] == []
        pg.click(f"{W4} [data-sugx]"); pg.wait_for_timeout(400)
        chk["förslag på sidan: Stäng tar bort rutan"] = pg.locator(f"{W4} .sug").count() == 0
        chk["registret: inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    print("UI-test:", repr(e)[:300], "JSFEL", errs[:3] if "errs" in dir() else ""); chk["sidan går att öppna"] = False
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad: print({k: w[k] for k in ("orders", "customers", "value", "kg", "by_list", "by_placer", "missing")}, w["articles"])
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
