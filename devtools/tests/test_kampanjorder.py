"""Kampanjbeställning i Portalen (kampanjorder.py, /bestallning) – enhetstest av reglerna och test mot testservern (port 8099).
Kontrollerar: anteckningsnycklar på flera rader, kundens leveransdagar, kampanjveckans fönster (fre före – tor), pris räknas på
servern, en order per leveransdag, dubbelklick ger inte dubbla ordrar, fel avvisas utan att något sparas, makulering, behörighet,
och att ingenting skrivs till Fortnox (modulen har inga Fortnox-anrop)."""
import os, sys, sqlite3, json
from datetime import date, timedelta
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import kampanj, kampanjorder as ko
chk = {}
nv = ko.note_values(json.dumps({"Comments": "DELIVERY_DAYS=Mån, Ons, Fre\r\nPERM_SCOPES=customer\r\nTERMINAL=TL\r\nEMBALLAGE=600\r\nCOOP_STORE_NR="}))
chk["anteckning: en nyckel per rad läses, även sista och tomma"] = nv == {"DELIVERY_DAYS": "Mån, Ons, Fre", "PERM_SCOPES": "customer", "TERMINAL": "TL", "EMBALLAGE": "600", "COOP_STORE_NR": ""}
chk["leveransdagar: Mån, Ons, Fre → 0, 2, 4; saknas raden gäller mån–fre och det syns"] = ko.delivery_days(nv) == ([0, 2, 4], True) and ko.delivery_days({}) == ([0, 1, 2, 3, 4], False)
M = date(2026, 12, 14)  # måndag v51
w = [d.isoformat() for d in ko.window(M, [0, 1, 2, 3, 4], date(2026, 12, 7))]
chk["fönster: kampanjveckan beställs till fredagen före t.o.m. torsdagen"] = w == ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"]
chk["fönster: bara kundens dagar"] = [d.isoformat() for d in ko.window(M, [0, 2, 4], date(2026, 12, 7))] == ["2026-12-11", "2026-12-14", "2026-12-16"]
chk["fönster: passerade dagar och dagens datum går inte att välja"] = [d.isoformat() for d in ko.window(M, [0, 1, 2, 3, 4], date(2026, 12, 15))] == ["2026-12-16", "2026-12-17"]
src = open(os.path.join(SRC, "kampanjorder.py"), encoding="utf-8").read()
chk["modulen anropar aldrig Fortnox (ingen skrivning, ingen läsning)"] = "import fortnox" not in src and "api_post" not in src and "fortnox." not in src.replace("Fortnox.", "")

try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    today = date.today(); mon = kampanj.camp_week(today + timedelta(days=1)) + timedelta(days=7); wk = "%d-%02d" % mon.isocalendar()[:2]
    db = sqlite3.connect(os.path.join(os.environ.get("PS_TEST_DIR", "/tmp/ip/live"), "lager.db"), timeout=20)
    cols = {r[1] for r in db.execute("PRAGMA table_info(fx_customers)")}
    db.execute("DELETE FROM fx_customers WHERE customer_number IN ('KO1','KO2')"); db.execute("DELETE FROM fx_articles WHERE article_number IN ('KOA1','KOA2','KOA3')")
    db.execute("DELETE FROM fx_prices WHERE price_list='KOTEST'"); db.execute("DELETE FROM camp_rows WHERE camp_id IN (SELECT id FROM camp WHERE price_list='KOTEST')"); db.execute("DELETE FROM camp WHERE price_list='KOTEST'")
    db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES('KO1','Testbutiken Kvantum','Testköping',1,'{}','KOTEST',?)", (json.dumps({"Comments": "DELIVERY_DAYS=Mån, Ons\r\nTERMINAL=TL"}),))
    db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES('KO2','Butik utan lista','Testköping',1,'{}','',NULL)")
    for nr, nm, pr, det in (("KOA1", "Testkorv 250g", 100.0, "VIP=true\r\nPACK_SIZE=18"), ("KOA2", "Testskinka 500g", 80.0, ""), ("KOA3", "Inte på kampanj", 50.0, "")):
        db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES(?,?,?,?,1,'','{}',?)", (nr, nm, "st", pr, json.dumps({"Note": det})))
        db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('KOTEST',?,0,?)", (nr, pr))
    cid = db.execute("INSERT INTO camp(name,price_list,date_from,date_to,status,note) VALUES('Test','KOTEST',?,?,'publicerad','')", (mon.isoformat(), (mon + timedelta(days=4)).isoformat())).lastrowid
    db.execute("INSERT INTO camp_rows(camp_id,article_number,discount_pct,rec_price,min_order,sort) VALUES(?,?,?,?,?,1)", (cid, "KOA1", 4, 39.9, 6))
    db.execute("INSERT INTO camp_rows(camp_id,article_number,discount_pct,sort) VALUES(?,?,?,2)", (cid, "KOA2", 5))
    db.commit()
    with sync_playwright() as p:
        b = p.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
        A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
        st, cs = A("GET", "/api/kampanjorder/kunder?q=testbutiken")
        chk["kundsök: hittar kunden, lämnar inte ut kontaktuppgifter"] = st == 200 and cs["customers"][0]["customer_number"] == "KO1" and set(cs["customers"][0]) == {"customer_number", "name", "city", "price_list"}
        st, d = A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")
        R = {r["article"]: r for r in d["rows"]}; days = [x["date"] for x in d["days"]]
        chk["underlag: kampanjrader med pris räknat på servern (100 − 4 % = 96,00), rek. pris, minsta order, back och viktig vara"] = st == 200 and set(R) == {"KOA1", "KOA2"} and R["KOA1"]["net"] == 96.0 and R["KOA1"]["pack"] == 18 and R["KOA1"]["vip"] is True and R["KOA1"]["min_order"] == 6 and R["KOA2"]["net"] == 76.0
        chk["underlag: bara kundens leveransdagar (mån, ons) i kampanjveckan"] = days == [mon.isoformat(), (mon + timedelta(days=2)).isoformat()] and d["customer"]["delivery_days"] == [0, 2] and d["mail_to"] == "order@petterssonschark.se"
        st, d2 = A("GET", f"/api/kampanjorder/underlag?kund=KO2&vecka={wk}")
        chk["kund utan prislista: inga kampanjrader"] = st == 200 and d2["rows"] == [] and d2["customer"]["price_list"] == ""
        n0 = db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0]
        bad = lambda body: A("POST", "/api/kampanjorder", {"customer": "KO1", "week": wk, "token": "tok-fel-%d" % len(str(body)), **body})
        thu = (mon + timedelta(days=3)).isoformat()
        r1 = bad({"qty": {days[0]: {"KOA3": 5}}}); r2 = bad({"qty": {thu: {"KOA2": 5}}}); r3 = bad({"qty": {days[0]: {"KOA1": 3}}}); r4 = bad({"qty": {days[0]: {"KOA2": "abc"}}}); r5 = bad({"qty": {days[0]: {"KOA2": -4}}}); r6 = bad({"qty": {}})
        chk["avvisas: artikel utanför kampanjen, fel leveransdag, under minsta order, text, negativt antal, tom order"] = all(r[0] == 400 for r in (r1, r2, r3, r4, r5, r6))
        chk["avvisade beställningar sparar ingenting"] = db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0
        body = {"customer": "KO1", "week": wk, "token": "tok-riktig-0001", "your_ref": "Anna", "message": "Ring vid leverans", "qty": {days[0]: {"KOA1": 18, "KOA2": 10}, days[1]: {"KOA1": 36}}, "price": 1, "discount_pct": 99}
        st, o = A("POST", "/api/kampanjorder", body)
        O = {x["delivery_date"]: x for x in (o or {}).get("orders", [])}
        chk["order: en order per leveransdag, vår referens = inloggad användare"] = st == 201 and set(O) == set(days) and all(x["our_ref"] for x in O.values()) and O[days[0]]["your_ref"] == "Anna"
        chk["order: pris och summa räknas på servern – pris från klienten ignoreras"] = st == 201 and O[days[0]]["total"] == 18 * 96 + 10 * 76 and O[days[1]]["total"] == 36 * 96 and all(r["price"] in (96.0, 76.0) for x in O.values() for r in x["rows"])
        chk["order: mejlet skickas inte i testmiljön, och det syns på ordern i stället för att döljas"] = st == 201 and bool(o["mail_error"]) and all(not x["mail_at"] and x["mail_error"] for x in O.values())
        st, o2 = A("POST", "/api/kampanjorder", body)
        chk["dubbelklick: samma beställning en gång till ger inga nya ordrar"] = st == 200 and o2.get("duplicate") is True and db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0 + 2
        try:
            fxn = db.execute("SELECT COUNT(*) FROM fx_orders").fetchone()[0]
        except Exception:
            fxn = 0
        chk["ingenting har lagts i Fortnox-ordrarna"] = fxn == db.execute("SELECT COUNT(*) FROM fx_orders").fetchone()[0]
        # sidan
        pg.goto(f"{B}/bestallning?kund=KO1&vecka={wk}"); pg.wait_for_timeout(2500)
        txt = pg.inner_text("body")
        chk["sidan: kund, kampanjpris, leveransdagar och redan lagda ordrar visas"] = "Testbutiken Kvantum" in txt and "96,00" in txt and "Testkorv 250g" in txt and "Redan lagt" in txt and pg.locator("input.q").count() == 4
        i = pg.locator(f'input.q[data-d="{days[0]}"][data-a="KOA2"]'); i.fill("12"); pg.wait_for_timeout(300)
        chk["sidan: summan räknas när antal fylls i och knappen blir aktiv"] = "912,00" in pg.inner_text("#sumtxt") and pg.locator("#send").is_enabled()
        pg.locator("#send").click(); pg.wait_for_timeout(2500)
        chk["sidan: order läggs från sidan"] = db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0 + 3
        pg.screenshot(path="/tmp/kampanjorder.png", full_page=True)
        # makulera
        oid = O[days[1]]["id"]
        st, x = A("DELETE", f"/api/kampanjorder/{oid}"); st2, _ = A("DELETE", f"/api/kampanjorder/{oid}")
        chk["makulera: ordern markeras makulerad (raderas inte), andra gången nekas"] = st == 200 and x["order"]["status"] == "makulerad" and st2 == 409 and db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0 + 3
        # behörighet
        g = A("POST", "/api/permgroups", {"name": "Kampanjordertest lager", "perms": ["stock_view"]})[1]["id"]
        A("POST", "/api/users", {"username": "kotest", "display_name": "Ko Test", "password": "Kotest12345", "group_ids": [g]})
        p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
        A2("POST", "/api/login", {"username": "kotest", "password": "Kotest12345"}); A2("POST", "/api/me/password", {"old": "Kotest12345", "new": "Kotest123456"})
        chk["behörighet: användare utan säljbehörighet når varken kunder, underlag eller order"] = [A2("GET", "/api/kampanjorder/kunder")[0], A2("GET", "/api/kampanjorder/underlag?kund=KO1")[0], A2("POST", "/api/kampanjorder", body)[0], A2("DELETE", f"/api/kampanjorder/{oid}")[0]] == [403, 403, 403, 403]
        chk["inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
    db.execute("DELETE FROM camp_order_rows WHERE order_id IN (SELECT id FROM camp_orders WHERE customer_number='KO1')"); db.execute("DELETE FROM camp_orders WHERE customer_number='KO1'"); db.commit()
except Exception as e:
    import traceback; traceback.print_exc()
    chk["test mot testservern gick att köra"] = False
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
