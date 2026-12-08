"""Produktionsprognos – enhetstest av räknesättet (egen minnesdatabas, fast datum) och röktest av sidan mot port 8099."""
import os, sys, sqlite3
from datetime import date, timedelta
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import prognos, insikter
insikter._mark_articles = lambda c, a, b: {"KORDER"}

c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
c.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, raw TEXT DEFAULT NULL);
CREATE TABLE fx_orders(doc TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, ordered REAL);
CREATE TABLE r_recipes(id INTEGER PRIMARY KEY, name TEXT, batch_weight REAL, reduction REAL);
CREATE TABLE r_lines(recipe_id INTEGER, weight REAL);
CREATE TABLE r_recipe_fx(recipe_id INTEGER, article_number TEXT, kg REAL DEFAULT 1, kg_set INTEGER DEFAULT 0);""")
c.executemany("INSERT INTO r_recipes VALUES(?,?,?,?)", [(1, "Falukorv", 100, 10), (2, "Prinskorv", 50, 0), (3, "Utan satsvikt", 0, 0)])
c.executemany("INSERT INTO r_recipe_fx VALUES(?,?,?,?)", [(1, "F1", 1, 0), (2, "P1", 1, 0), (2, "S1", 1, 0), (3, "N1", 0.3, 1)])
c.executemany("INSERT INTO fx_articles(article_number,description,unit) VALUES(?,?,?)", [("F1", "Falukorv 450g", "st"), ("P1", "Prinskorv", "kg"), ("J1", "Julkorv", "kg"), ("S1", "Sällankorv", "st"), ("N1", "Nyhet", "st"), ("KORDER", "Korder", "st")])
TODAY = date(2026, 12, 9)                      # onsdag v50 → prognosen gäller v51 (14–20 dec)
mon = TODAY - timedelta(days=TODAY.weekday())
n = [0]
def order(d, rows, cancelled=0):
    n[0] += 1; doc = f"O{n[0]}"
    c.execute("INSERT INTO fx_orders VALUES(?,?,?,?)", (doc, d.isoformat(), d.isoformat(), cancelled))
    c.executemany("INSERT INTO fx_order_rows VALUES(?,?,?)", [(doc, a, q) for a, q in rows])
for k in range(1, 9):                           # 8 hela veckor bakåt
    w = mon - timedelta(weeks=k)
    order(w, [("F1", 100 if k != 3 else 900), ("KORDER", 1)])        # måndagar: 100, en extremvecka 900 → medianen 100
    order(w + timedelta(days=3), [("F1", 40), ("P1", 20)])            # torsdagar
    order(w + timedelta(days=1), [("J1", 10)])                        # tisdagar: julkorv 10
    if k % 2 == 0: order(w + timedelta(days=2), [("S1", 8)])          # varannan onsdag
order(mon - timedelta(weeks=1), [("F1", 5000)], cancelled=1)          # makulerad order räknas inte
nxt = mon + timedelta(weeks=1)
order(nxt, [("F1", 150)]); order(nxt + timedelta(days=3), [("F1", 10)]); order(nxt + timedelta(days=4), [("N1", 30)])   # redan bokat nästa vecka
ly = date.fromisocalendar(2025, 51, 1)                                # förra året: julkorv 3× i v51 mot veckorna innan
order(ly + timedelta(days=1), [("J1", 30), ("P1", 400)])
for k in range(1, 9):
    order(ly - timedelta(weeks=k) + timedelta(days=1), [("J1", 10), ("P1", 20)])
c.commit()

d = prognos.build(c, today=TODAY, offset=1)
R = {r["article"]: r for r in d["rows"]}
chk = {}
chk["gäller nästa vecka (v51, mån–sön)"] = d["week"] == 51 and d["from"] == "2026-12-14" and d["to"] == "2026-12-20"
f = R["F1"]["days"]
chk["bas = median av samma veckodag (extremveckan slår inte igenom)"] = f[0]["base"] == 100 and f[3]["base"] == 40
chk["redan bokat över prognos → räkna med det bokade"] = f[0]["booked"] == 150 and f[0]["need"] == 150
chk["bokat under prognos → räkna med prognosen"] = f[3]["booked"] == 10 and f[3]["need"] == 40
chk["veckosumma och säkerhet hög"] = R["F1"]["need"] == 190 and R["F1"]["confidence"] == "hög" and R["F1"]["weeks_active"] == 8
chk["makulerad order räknas inte"] = f[0]["base"] == 100
chk["säsong: julkorv ×3 från förra årets v51"] = R["J1"]["season"] == 3.0 and R["J1"]["days"][1]["forecast"] == 30 and "förra året v51" in R["J1"]["season_why"]
chk["säsongsfaktorn begränsas till ×4"] = R["P1"]["season"] == 4.0 and "begränsad" in R["P1"]["season_why"] and R["P1"]["days"][3]["forecast"] == 80
chk["artikel utan förra året får ingen säsongsjustering"] = R["F1"]["season"] == 1.0
chk["varannan vecka: snittet används och säkerheten är medel"] = R["S1"]["days"][2]["base"] == 4 and R["S1"]["confidence"] == "medel"
chk["ny artikel som bara är bokad visas med låg säkerhet"] = R["N1"]["need"] == 30 and R["N1"]["confidence"] == "låg" and R["N1"]["new"]
chk["Korder är ingen produkt"] = "KORDER" not in R
B = {x["name"]: x for x in d["recipes"]["recipes"]}
fk = B["Falukorv"]   # 190 st × 0,45 kg (vikten i benämningen) = 85,5 kg; en sats ger 100 kg − 10 % = 90 kg → 0,95 → förslag 1 sats
chk["satser: kg räknas från artikelns vikt i benämningen"] = fk["kg"] == 85.5 and fk["articles"][0]["kg_per_unit"] == 0.45 and fk["articles"][0]["kg_source"] == "namn"
chk["satser: en sats ger satsvikt minus svinn, förslaget är närmaste halva sats uppåt"] = fk["yield_kg"] == 90 and fk["batches_exact"] == 0.95 and fk["batches"] == 1 and fk["surplus_kg"] == 4.5
pk = B["Prinskorv"]  # P1 är kg-artikel: 80 kg; S1 saknar vikt → listas, räknas inte. 80/50 = 1,6 → 2 satser
chk["satser: kg-artikel räknas rakt av, 1,6 satser blir 2"] = pk["kg"] == 80 and pk["batches"] == 2 and pk["days"][3] == 80
chk["satser: På order visas för sig (160 st × 0,45 kg), före veckans behov"] = fk["booked_kg"] == 72 and fk["articles"][0]["booked"] == 160 and fk["kg"] == 85.5
chk["satser: andel av en sats per artikelnummer"] = fk["articles"][0]["batches_exact"] == 0.95 and pk["articles"][0]["batches_exact"] == 1.6
chk["satser: artikel utan vikt listas och gissas inte"] = [a["article"] for a in d["recipes"]["no_kg"]] == ["S1"]
chk["satser: recept utan rader och utan satsvikt flaggas"] = B["Utan satsvikt"]["batches"] is None and B["Utan satsvikt"]["kg"] == 9
chk["satser: utan rader används receptets standardsatsvikt"] = fk["batch_source"] == "standardsatsvikt" and fk["batch_weight"] == 100
c.executemany("INSERT INTO r_lines VALUES(?,?)", [(2, 30), (2, 9.5), (2, 0.5), (3, 20)])   # Prinskorv inskrivet som 40 kg (standardsatsvikt 50), "Utan satsvikt" 20 kg
ls = {x["name"]: x for x in prognos._batches(c, d["rows"])["recipes"]}
chk["satser: en sats = receptet som det är inskrivet (summan av raderna), inte standardsatsvikten"] = ls["Prinskorv"]["batch_weight"] == 40 and ls["Prinskorv"]["batch_source"] == "receptet" and ls["Prinskorv"]["batches_exact"] == 2 and ls["Prinskorv"]["std_weight"] == 50
chk["satser: recept utan standardsatsvikt räknas ändå när raderna finns"] = ls["Utan satsvikt"]["yield_kg"] == 20 and ls["Utan satsvikt"]["batches_exact"] == 0.45 and ls["Utan satsvikt"]["batches"] == 0.5
c.execute("DELETE FROM r_lines")
chk["satser: artiklar utan recept listas"] = {a["article"] for a in d["recipes"]["no_link"]} == {"J1"}
chk["lager: utan lagerkoppling dras inget av"] = d["recipes"]["has_stock"] is False and fk["stock_kg"] == 0 and fk["net_kg"] == 85.5
row = lambda art, need: [{"article": art, "name": art, "unit": "kg", "need": need, "confidence": "hög", "days": [{"need": need}] + [{"need": 0}] * 6}]
half = prognos._batches(c, row("P1", 60))["recipes"][0]
chk["satser: 1,2 satser visas oavrundat, förslaget blir 1½"] = half["batches_exact"] == 1.2 and half["batches"] == 1.5
third = prognos._batches(c, row("P1", 100 / 3))["recipes"][0]
chk["inget avrundas i beräkningen (33,333… kg behålls)"] = abs(third["kg"] - 100 / 3) < 1e-5 and abs(third["batches_exact"] - 2 / 3) < 1e-5 and third["batches"] == 1
# färdigvarulager: lagersaldo / lagerenheter per såld enhet, minus det som går ut före veckan
c.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY, name TEXT, quantity REAL, fx_article TEXT, fx_factor REAL, active INTEGER DEFAULT 1);")
c.executemany("INSERT INTO items(name,quantity,fx_article,fx_factor,active) VALUES(?,?,?,?,?)",
              [("Prinskorv lager", 30, "P1", 1, 1), ("Prinskorv lager 2", 10, "P1", 1, 1), ("Falukorv kartong", 500, "F1", 10, 1), ("Borttagen", 999, "P1", 1, 0), ("Minus", -50, "P1", 1, 1)])
off = prognos._batches(c, row("P1", 60))
chk["lager: dras INTE av förrän lagret är live (bocken Dra av sålda artiklar automatiskt)"] = off["has_stock"] is False and off["recipes"][0]["stock_kg"] == 0 and off["recipes"][0]["net_kg"] == 60
prognos.stock_live = lambda: True
st = prognos._batches(c, row("P1", 60))["recipes"][0]
chk["lager: saldot dras av (flera lagerartiklar summeras, borttagna och minussaldo räknas inte)"] = st["stock_kg"] == 40 and st["net_kg"] == 20 and st["batches_exact"] == 0.4 and st["batches"] == 0.5
st = prognos._batches(c, row("P1", 60), before={"P1": 25})["recipes"][0]
chk["lager: det som går ut före veckan minskar lagret först"] = st["stock_kg"] == 15 and st["net_kg"] == 45 and st["articles"][0]["before"] == 25
st = prognos._batches(c, row("P1", 20))["recipes"][0]
chk["lager: täcker lagret hela behovet blir det 0 satser"] = st["net_kg"] == 0 and st["batches"] == 0 and st["stock_kg"] == 20
st = prognos._batches(c, row("F1", 100))["recipes"][0]   # 500 lagerenheter / 10 per såld = 50 sålda enheter
chk["lager: lagerenheter räknas om till sålda enheter"] = st["articles"][0]["stock"] == 50 and st["articles"][0]["net"] == 50 and abs(st["net_kg"] - 22.5) < 1e-9
d1 = prognos.build(c, today=TODAY, offset=1)
p1 = [a for x in d1["recipes"]["recipes"] for a in x["articles"] if a["article"] == "P1"][0]
chk["lager: nästa vecka – resten av innevarande veckas behov räknas som går ut före"] = d1["recipes"]["has_stock"] and p1["before"] > 0 and p1["stock"] == 40
d0 = prognos.build(c, today=TODAY, offset=0)
chk["innevarande vecka: bara det som är kvar att leverera räknas"] = d0["recipes"]["remaining_only"] is True and all(a["before"] == 0 for x in d0["recipes"]["recipes"] for a in x["articles"])
c.execute("DROP TABLE items")
chk["störst behov först"] = [r["article"] for r in d["rows"]][0] == "F1"
d0 = prognos.build(c, today=TODAY, offset=0)
chk["denna vecka går att välja"] = d0["week"] == 50 and d0["from"] == "2026-12-07"
src = open(os.path.join(SRC, "prognos.py"), encoding="utf-8").read()
# kampanjer i prognosen: aktiva kampanjer i Lagersaldo för veckan märks på raden, med vad kampanjorder brukar ge
c.executescript("""CREATE TABLE camp(id INTEGER PRIMARY KEY, price_list TEXT, date_from TEXT, status TEXT);
CREATE TABLE camp_rows(camp_id INTEGER, article_number TEXT, discount_pct REAL);""")
c.executemany("INSERT INTO camp VALUES(?,?,?,?)", [(1, "ICA", "2026-12-14", "publicerad"), (2, "COOP", "2026-12-14", "publicerad"), (3, "WILLYS", "2026-12-14", "utkast"), (4, "ICA", "2026-12-21", "publicerad")])
c.executemany("INSERT INTO camp_rows VALUES(?,?,?)", [(1, "F1", 5), (2, "F1", 3), (3, "P1", 9), (4, "J1", 5), (1, "Z9", 5)])
c.execute("INSERT INTO fx_articles(article_number,description,unit) VALUES('Z9','Kampanjnyhet','st')")
for doc, dd, q in (("KA", "2026-11-24", 60), ("KB", "2026-12-01", 100), ("KC", "2026-12-02", 20)):   # kampanjordrar (KORDER) v48 och v49
    c.execute("INSERT INTO fx_orders VALUES(?,?,?,0)", (doc, "2026-11-01", dd)); c.execute("INSERT INTO fx_order_rows VALUES(?,'Z9',?)", (doc, q)); c.execute("INSERT INTO fx_order_rows VALUES(?,'KORDER',1)", (doc,))
kd = prognos.build(c, today=TODAY, offset=1)
KR = {r["article"]: r for r in kd["rows"]}
chk["kampanj: artikeln märks med kedjor och rabatt för veckans aktiva kampanjer"] = KR["F1"]["campaign"]["lists"] == [{"list": "COOP", "discount_pct": 3}, {"list": "ICA", "discount_pct": 5}]
chk["kampanj: utkast och andra veckor märks inte"] = KR["P1"]["campaign"] is None and KR["J1"]["campaign"] is None
# viktiga varor och backar: VIP=true och PACK_SIZE på artikelkortet följer med på raden
_cols = {r[1] for r in c.execute("PRAGMA table_info(fx_articles)")}
for _col in ("raw", "detail"):
    if _col not in _cols: c.execute(f"ALTER TABLE fx_articles ADD COLUMN {_col} TEXT")
c.execute("UPDATE fx_articles SET detail='{\"Note\": \"VIP=true PACK_SIZE=18\"}' WHERE article_number='F1'")
_vr = {r["article"]: r for r in prognos.build(c, today=TODAY, offset=1)["rows"]}
chk["viktig vara: VIP och PACK_SIZE från artikelkortet står på prognosraden, andra artiklar omärkta"] = _vr["F1"]["vip"] is True and _vr["F1"]["pack"] == 18 and _vr["P1"]["vip"] is False and _vr["P1"]["pack"] is None
chk["kampanj: behovet ändras inte av kampanjen"] = KR["F1"]["forecast"] == R["F1"]["forecast"] and KR["F1"]["need"] == R["F1"]["need"]
chk["kampanj: artikel på kampanj utan prognos listas för sig"] = [x["article"] for x in kd["campaign_only"]] == ["Z9"] and kd["campaign_articles"] == 2
chk["kampanj: vad kampanjorder brukar ge (snitt per kampanjvecka: 60 och 120 → 90, 2 veckor)"] = kd["campaign_only"][0]["avg_qty"] == 90 and kd["campaign_only"][0]["weeks"] == 2
kb = {x["name"]: x for x in kd["recipes"]["recipes"]}
chk["kampanj: syns även på artikeln under receptet"] = kb["Falukorv"]["articles"][0]["campaign"]["lists"][0]["list"] == "COOP"
c.executescript("DROP TABLE camp; DROP TABLE camp_rows; DELETE FROM fx_orders WHERE doc IN ('KA','KB','KC'); DELETE FROM fx_order_rows WHERE doc IN ('KA','KB','KC'); DELETE FROM fx_articles WHERE article_number='Z9';")
chk["kampanj: utan kampanjregister fungerar prognosen som förut"] = prognos.build(c, today=TODAY, offset=1)["rows"][0].get("campaign") is None

# klara ordrar (hänglåset borta) räknas inte som bokat
c2 = sqlite3.connect(":memory:"); c2.row_factory = sqlite3.Row
c2.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, raw TEXT);
CREATE TABLE fx_orders(doc TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, not_completed INTEGER DEFAULT 0, rows_fetched INTEGER DEFAULT 0, invoice_ref TEXT DEFAULT '');
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, ordered REAL);""")
c2.execute("INSERT INTO fx_articles VALUES('P1','Prinskorv','kg',NULL)")
for doc, nc, rf, inv, q in (("Q1", 1, 1, "", 10), ("Q2", 0, 1, "", 20), ("Q3", 0, 0, "", 40), ("Q4", 0, 1, "555", 80)):   # ej klar · klar · rader ej hämtade · klar och fakturerad
    c2.execute("INSERT INTO fx_orders VALUES(?,?,?,0,?,?,?)", (doc, "2026-12-08", "2026-12-15", nc, rf, inv)); c2.execute("INSERT INTO fx_order_rows VALUES(?,'P1',?)", (doc, q))
bk = prognos.build(c2, today=TODAY, offset=1)["rows"][0]
chk["bokat: order klar för fakturering (hänglåset borta) räknas inte, Ej klar och ohämtade räknas"] = bk["booked"] == 50 and bk["need"] == 50
prognos.done_rule = lambda: "faktura"
chk["bokat: med regeln fakturerad räknas allt som inte är fakturerat"] = prognos.build(c2, today=TODAY, offset=1)["rows"][0]["booked"] == 70
prognos.done_rule = lambda: "klar"
# backtest (te-backtest): prognosen räknas om för hela veckor bakåt och jämförs med utfallet
c3 = sqlite3.connect(":memory:"); c3.row_factory = sqlite3.Row
c3.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT);
CREATE TABLE fx_orders(doc TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, ordered REAL);""")
c3.executemany("INSERT INTO fx_articles VALUES(?,?,?)", [("A", "Falukorv", "st"), ("B", "Prinskorv", "kg")])
def order3(d, rows, cancelled=0):
    n[0] += 1; doc = f"B{n[0]}"
    c3.execute("INSERT INTO fx_orders VALUES(?,?,?,?)", (doc, d.isoformat(), d.isoformat(), cancelled))
    c3.executemany("INSERT INTO fx_order_rows VALUES(?,?,?)", [(doc, a, q) for a, q in rows])
for k in range(1, 15):
    w = mon - timedelta(weeks=k)
    order3(w, [("A", 150 if k == 1 else 100), ("KORDER", 1)])          # måndagar 100, toppen 150 i senaste veckan
    if k != 3: order3(w + timedelta(days=1), [("B", 10)])                # tisdagar 10, uteblev en vecka
order3(mon - timedelta(weeks=2), [("A", 999)], cancelled=1)
bt = prognos.backtest(c3, weeks=4, today=TODAY)
BT = {r["article"]: r for r in bt["rows"]}
chk["backtest: fyra hela veckor bakåt, äldst först"] = [w["from"] for w in bt["weeks"]] == ["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"]
chk["backtest: jämn artikel – prognos 400 mot utfall 450, avvikelse 11 %, för lågt"] = BT["A"]["forecast"] == 400 and BT["A"]["actual"] == 450 and BT["A"]["dev"] == 0.111 and BT["A"]["bias"] == -0.111
chk["backtest: makulerad order och Korder räknas inte"] = "KORDER" not in BT and BT["A"]["actual"] == 450
chk["backtest: utebliven vecka – avvikelse 33 % mot 67 % för förra veckan rakt av, bättre 1 gång"] = BT["B"]["dev"] == 0.333 and BT["B"]["naive_dev"] == 0.667 and BT["B"]["better"] == 1 and BT["B"]["weeks"] == 3
wl = bt["weeks"][-1]
chk["backtest: veckosiffror per artikel (A 50/150 = 33 % och B 0 % → median 17 %; förra veckan rakt av 33 % och 100 % → 67 %; A lika, B bättre → bättre i 100 % av de som skilde sig)"] = wl["articles"] == 2 and wl["median_dev"] == 0.167 and wl["naive_median_dev"] == 0.667 and wl["better_pct"] == 100 and bt["weeks"][1]["better_pct"] is None
chk["backtest: sammanfattning (median 22 %, 1 för högt, 1 för lågt)"] = bt["summary"]["median_dev"] == 0.222 and bt["summary"]["over"] == 1 and bt["summary"]["under"] == 1 and bt["summary"]["better_pct"] == 100
chk["backtest: antal veckor begränsas (minst 2)"] = prognos.backtest(c3, weeks=1, today=TODAY)["n_weeks"] == 2 and len(prognos.backtest(c3, weeks=99, today=TODAY)["weeks"]) == 26
chk["backtest: tom databas ger tomt svar, inget fel"] = prognos.backtest(c2, weeks=3, today=date(2020, 1, 8))["summary"]["median_dev"] is None
chk["ingen AI, inget Fortnox-anrop, inga skrivningar"] = not any(x in src for x in ("_ai_call", "fortnox._http", "fortnox.api", "urlopen", "INSERT", "UPDATE", "DELETE"))

try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
    db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
    t = date.today(); m = t - timedelta(days=t.weekday())
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active) VALUES('PG1','Prognoskorv 300g','st',1)")
    for k in range(1, 9):
        dd = (m - timedelta(weeks=k) + timedelta(days=1)).isoformat()
        db.execute("INSERT OR REPLACE INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref, rows_fetched) VALUES(?,?,?,?,?,0,100,'',1)", (f"PG{k}", "PGK", "Prognoskund", dd, dd))
        db.execute("DELETE FROM fx_order_rows WHERE doc=?", (f"PG{k}",))
        db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered) VALUES(?, 'PG1', 'Prognoskorv 300g', 60)", (f"PG{k}",))
    db.commit(); db.close()
    with sync_playwright() as pw:
        b = pw.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/admin/prognos"); pg.wait_for_timeout(2000)
        txt = pg.inner_text("#body")
        chk["sidan visar artikeln med 60 på tisdagen"] = "Prognoskorv 300g" in txt and "60" in txt
        pg.click("[data-w='0']"); pg.wait_for_timeout(1200)
        chk["byte av vecka fungerar"] = "Vecka" in pg.inner_text("#sub")
        pg.click("[data-v='traff']"); pg.wait_for_timeout(2500)
        tt = pg.inner_text("#body")
        chk["Träffsäkerhet: vyn visar nyckeltal, veckor och artikeln"] = "avvikelse per artikel" in tt.lower() and "Prognoskorv 300g" in tt and "Så räknas träffsäkerheten" in tt
        pg.click("[data-bts='dev']"); pg.click("[data-btw='4']"); pg.wait_for_timeout(2000)
        chk["Träffsäkerhet: byte av antal veckor och sortering fungerar"] = pg.locator("[data-btw='4'].on").count() == 1 and pg.locator("[data-bts='dev'].on").count() == 1
        pg.screenshot(path="/tmp/prognos_traff.png", full_page=True)
        pg.click("[data-v='artiklar']"); pg.wait_for_timeout(500)
        pg.screenshot(path="/tmp/prognos.png", full_page=True)
        g = pg.evaluate(P, ["POST", "/api/permgroups", {"name": "Produktion (prognostest)", "perms": ["stock_view", "forecast"]}])[1]["id"]
        pg.evaluate(P, ["POST", "/api/users", {"username": "prodtest", "display_name": "Pelle Produktion", "password": "Prod12345", "group_ids": [g]}])
        p2 = b.new_context().new_page(); p2.goto(B + "/?app=1")
        p2.evaluate(P, ["POST", "/api/login", {"username": "prodtest", "password": "Prod12345"}]); p2.evaluate(P, ["POST", "/api/me/password", {"old": "Prod12345", "new": "Prod123456"}])
        chk["behörigheten Prognos räcker – och ger inte Lönsamhet"] = p2.evaluate(P, ["GET", "/api/prognos", None])[0] == 200 and p2.evaluate(P, ["GET", "/api/prognos/backtest?veckor=4", None])[0] == 200 and p2.evaluate(P, ["GET", "/api/prognos/backtest?veckor=x", None])[0] == 400 and p2.evaluate(P, ["GET", "/api/lonsamhet", None])[0] == 403
        chk["sidan: inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    chk["sidan går att öppna"] = False; print("UI-test:", repr(e)[:300])

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad: print({a: (r["season"], r["confidence"], [(x["base"], x["forecast"], x["booked"]) for x in r["days"][:5]]) for a, r in R.items()})
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
