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
chk["fönster: kampanjen beställs till fredagen före t.o.m. fredagen i veckan"] = w == ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
chk["fönster: bara kundens dagar"] = [d.isoformat() for d in ko.window(M, [0, 2, 4], date(2026, 12, 7))] == ["2026-12-11", "2026-12-14", "2026-12-16", "2026-12-18"]
chk["fönster: passerade dagar och dagens datum går inte att välja"] = [d.isoformat() for d in ko.window(M, [0, 1, 2, 3, 4], date(2026, 12, 15))] == ["2026-12-16", "2026-12-17", "2026-12-18"]
m = sqlite3.connect(":memory:"); m.row_factory = sqlite3.Row
m.executescript("CREATE TABLE fx_orders(doc TEXT, customer_number TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0); CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, ordered REAL);")
m.executemany("INSERT INTO fx_orders VALUES(?,?,?,?,0)", [("H1", "C1", "", "2026-11-01"), ("H2", "C1", "", "2026-11-20"), ("H3", "C1", "", "2025-06-01"), ("H4", "C2", "", "2026-11-20")])
m.executemany("INSERT INTO fx_order_rows VALUES(?,?,?)", [("H1", "A", 5), ("H2", "A", 5), ("H2", "B", 2), ("H3", "C", 9), ("H4", "D", 9)])
RW = [{"article": x, "name": x, "unit": u, "pack": pk, "min_order": mo, "vip": vip, "discount_pct": 4, "net": 10.0} for x, u, pk, mo, vip in (("A", "st", 18, None, False), ("B", "kg", 18, 5, False), ("C", "st", None, 6, False), ("D", "st", 12, 24, True), ("E", "st", None, None, False))]
sg = ko.suggestions(m, "C1", RW, date(2026, 12, 7))
chk["förslag: det kunden brukar köpa först (flest ordrar), sedan nyheter med viktiga varor först; andra kunders köp räknas inte"] = [(x["article"], x["kind"]) for x in sg] == [("A", "usual"), ("B", "usual"), ("D", "new"), ("C", "new"), ("E", "new")]
Q = {x["article"]: (x["qty"], x["crate"]) for x in sg}
chk["förslag: antal = en back för styckvaror, minsta order annars, aldrig under minsta order"] = Q == {"A": (18, True), "B": (5, False), "D": (24, True), "C": (6, False), "E": (1, False)}
ksrc = open(os.path.join(SRC, "kampanj.py"), encoding="utf-8").read()
chk["kampanjregistret hämtar antal i back från artikelkortets PACK_SIZE"] = "_pack_sizes" in ksrc and 'x["per_back"] = packs[x["article"]]' in ksrc
src = open(os.path.join(SRC, "kampanjorder.py"), encoding="utf-8").read()
chk["modulen anropar aldrig Fortnox (ingen skrivning, ingen läsning) – även följesedeln görs ur Portalens kopia"] = "import fortnox" not in src and "api_post" not in src and "fortnox.api_" not in src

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
        chk["sidan: kund, kampanjpris, leveransdagar och lagda order visas – ordern med sina rader under veckan, som träffarna i orderhistoriken"] = "Testbutiken Kvantum" in txt and "96,00" in txt and "Testkorv 250g" in txt and "Lagda order på kampanj" in txt and pg.locator("input.q").count() == 4 and pg.locator("tr[data-po]").count() >= 1 and pg.locator("tr.hitrow .hits > div").count() >= 1
        # butikens marginal: rek. utpris inkl. moms räknas om med artikelns moms ur Fortnox (Mattias: 99 kr inkl. moms, inköp 33,73)
        chk["marginal: 99 kr inkl. 12 % moms mot 33,73 ger 61,8 %; 6 % moms ger 63,9 %; utan känd moms eller utpris ingen marginal"] = ko.margin(99, 33.73, 12) == 61.8 and ko.margin(99, 33.73, 6) == 63.9 and ko.margin(99, 33.73, None) is None and ko.margin(None, 33.73, 12) is None
        chk["marginal: saknas momssats i Fortnox visas ingen marginal (gissas inte)"] = R["KOA1"]["vat"] is None and R["KOA1"]["margin_pct"] is None
        db.execute("INSERT OR REPLACE INTO fx_cinvoices(doc, customer_number, invoice_date, cancelled) VALUES('KOF1','KO1','2026-11-01',0)"); db.execute("DELETE FROM fx_cinvoice_rows WHERE doc='KOF1'")
        db.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, vat) VALUES('KOF1','KOA1','Testkorv 250g',1,100,12)"); db.commit()
        rv = {r["article"]: r for r in A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")[1]["rows"]}
        chk["marginal: momsen tas från artikelns senaste kundfaktura och marginalen räknas på kampanjpriset; sidan har kolumnerna Antal i back och Butikens marginal"] = rv["KOA1"]["vat"] == 12 and rv["KOA1"]["margin_pct"] == ko.margin(39.9, 96.0, 12) and rv["KOA2"]["margin_pct"] is None and "antal i back" in txt.lower() and "butikens marginal" in txt.lower() and pg.locator(".pack").first.inner_text() == "18"
        db.execute("DELETE FROM fx_cinvoice_rows WHERE doc='KOF1'"); db.execute("DELETE FROM fx_cinvoices WHERE doc='KOF1'"); db.commit()
        i = pg.locator(f'input.q[data-d="{days[0]}"][data-a="KOA2"]'); i.fill("12"); pg.wait_for_timeout(300)
        chk["sidan: summan räknas när antal fylls i och knappen blir aktiv"] = "912,00" in pg.inner_text("#sumtxt") and pg.locator("#send").is_enabled()
        pg.locator("#send").click(); pg.wait_for_timeout(600)
        dl = pg.inner_text("#up") if pg.locator("#up[open]").count() else ""
        chk["merförsäljning: innan ordern skickas föreslås en back av en kampanjvara som inte ligger i ordern, med kampanjpris"] = "Vill ni lägga till" in dl and "1 back Testkorv 250g" in dl and "96,00" in dl and "Testskinka" not in dl
        pg.screenshot(path="/tmp/merforsaljning.png")
        pg.locator('#up [data-s="0"]').check(); pg.locator("#upyes").click(); pg.wait_for_timeout(2500)
        chk["sidan: order läggs från sidan"] = db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0 + 3
        lastrows = {r[0]: r[1] for r in db.execute("SELECT article_number, qty FROM camp_order_rows WHERE order_id=(SELECT MAX(id) FROM camp_orders)")}
        chk["merförsäljning: det ikryssade förslaget läggs på ordern (en back = 18 st), till kampanjpris"] = lastrows == {"KOA2": 12.0, "KOA1": 18.0}
        pg.screenshot(path="/tmp/kampanjorder.png", full_page=True)
        # makulera
        oid = O[days[1]]["id"]
        st, x = A("DELETE", f"/api/kampanjorder/{oid}"); st2, _ = A("DELETE", f"/api/kampanjorder/{oid}")
        chk["makulera: ordern markeras makulerad (raderas inte), andra gången nekas"] = st == 200 and x["order"]["status"] == "makulerad" and st2 == 409 and db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0 + 3
        # behörighet
        import time as _t
        tag = str(int(_t.time()) % 1000000)
        g = A("POST", "/api/permgroups", {"name": "Kampanjordertest lager " + tag, "perms": ["stock_view"]})[1]["id"]
        A("POST", "/api/users", {"username": "kotest" + tag, "display_name": "Ko Test", "password": "Kotest12345", "group_ids": [g]})
        p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
        A2("POST", "/api/login", {"username": "kotest" + tag, "password": "Kotest12345"}); A2("POST", "/api/me/password", {"old": "Kotest12345", "new": "Kotest123456"})
        chk["behörighet: användare utan säljbehörighet når varken kunder, underlag eller order"] = [A2("GET", "/api/kampanjorder/kunder")[0], A2("GET", "/api/kampanjorder/underlag?kund=KO1")[0], A2("POST", "/api/kampanjorder", body)[0], A2("DELETE", f"/api/kampanjorder/{oid}")[0]] == [403, 403, 403, 403]
        # ---- kundinloggning: kundnummer som användarnamn, lösenord i Portalens databas, flera inloggningar per butik
        db.execute("DELETE FROM users WHERE customer_number IN ('KO1','KO2')"); db.commit()
        st, a1 = A("POST", "/api/kampanjorder/kundkonto", {"customer": "KO1", "name": "Anna i kassan"}); st2, a2 = A("POST", "/api/kampanjorder/kundkonto", {"customer": "KO1", "name": "Bertil"})
        chk["kundkonto: första inloggningen heter kundnumret, nästa KO1-2; engångslösenord 12 tecken visas en gång"] = st == 201 and st2 == 201 and a1["username"] == "KO1" and a2["username"] == "KO1-2" and len(a1["password"]) == 12 and len(a2["accounts"]) == 2
        row = db.execute("SELECT pw_hash, must_change, customer_number, role FROM users WHERE username='KO1'").fetchone()
        chk["kundkonto: lösenordet sparas som hash i Portalens databas, aldrig i klartext"] = row[0].startswith("pbkdf2$") and a1["password"] not in row[0] and row[1] == 1 and row[2] == "KO1"
        chk["kundkonto: kund utan säljledarbehörighet kan inte skapa konton"] = A2("POST", "/api/kampanjorder/kundkonto", {"customer": "KO1"})[0] == 403
        kc = b.new_context(viewport={"width": 1200, "height": 900}); kp = kc.new_page(); kerr = []; kp.on("pageerror", lambda e: kerr.append(str(e)))
        kp.goto(B + "/kund"); K = lambda m, u, body=None: kp.evaluate(P, [m, u, body])
        st, me = K("POST", "/api/login", {"username": "KO1", "password": a1["password"]})
        chk["kund: loggar in med kundnumret och måste byta lösenord först"] = st == 200 and me["must_change"] is True and me["customer_number"] == "KO1" and me["perms"] == [] and K("GET", "/api/kampanjorder/underlag")[0] == 403
        weak = [K("POST", "/api/me/password", {"old": a1["password"], "new": x})[0] for x in ("kort123", "1234567890123", "KO1")]
        chk["kund: svaga lösenord avvisas (kort, bara siffror, kundnumret)"] = weak == [400, 400, 400]
        chk["kund: byter till eget lösenord"] = K("POST", "/api/me/password", {"old": a1["password"], "new": "Kvantum-korv-2026"})[0] == 200
        st, kd = K("GET", f"/api/kampanjorder/underlag?kund=KO2&vecka={wk}")
        past = "%d-%02d" % (mon - timedelta(days=28)).isocalendar()[:2]
        st0, kd0 = K("GET", f"/api/kampanjorder/underlag?vecka={past}")
        chk["kund: kan inte titta på veckor bakåt i tiden, och har ingen knapp för det"] = st0 == 200 and kd0["week"]["monday"] == ko.first_open(today).isoformat() and kd0["week"]["prev"] == ""
        st0, mc = K("PUT", "/api/kampanjorder/mina-uppgifter", {"email": "anna@testbutiken.example", "mail_ok": True}); st1, _ = K("PUT", "/api/kampanjorder/mina-uppgifter", {"email": "inte en adress"})
        chk["kund: kan ange egen e-post för utskick; felaktig adress avvisas"] = st0 == 200 and mc["email"] == "anna@testbutiken.example" and st1 == 400
        chk["kund: ser alltid bara sin egen kund, även om adressen pekar på en annan"] = st == 200 and kd["customer"]["customer_number"] == "KO1" and kd["customer_mode"] is True and "accounts" not in kd and kd["can_accounts"] is False and kd["mail_to"] == ""
        blocked = [K("GET", u)[0] for u in ("/api/kampanjorder/kunder", "/api/kampanjorder", "/api/items", "/api/systemstatus", "/api/notiser", "/api/rec/meta", "/api/kampanj", "/api/fortnox/progress", "/api/users")]
        chk["kund: når inget annat i Portalen – inte kundsök, lager, recept, status, notiser eller användare"] = blocked == [403] * 9
        if blocked != [403] * 9: print("kundens åtkomst:", blocked)
        # orderhistorik ur Fortnox: kunden ser bara sina egna order
        db.execute("DELETE FROM fx_order_rows WHERE doc IN ('KOH1','KOH2','KOH3','KOH4')"); db.execute("DELETE FROM fx_orders WHERE doc IN ('KOH1','KOH2','KOH3','KOH4')")
        ocols = [r[1] for r in db.execute("PRAGMA table_info(fx_orders)")]
        for doc, cn, dd, canc, nc, inv in (("KOH1", "KO1", "2026-11-10", 0, 0, "501"), ("KOH2", "KO1", "2026-11-24", 0, 1, ""), ("KOH3", "KO2", "2026-11-12", 0, 0, ""), ("KOH4", "KO1", "2026-11-17", 0, 0, "")):
            db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, not_completed, invoice_ref, delivery_state, rows_fetched, raw) VALUES(?,?,?,?,?,?,?,?,'',1,?)",
                       (doc, cn, "x", "2026-11-01", dd, canc, nc, inv, json.dumps({"YourReference": "Anna", "Remarks": "INTERN ANTECKNING", "CustomerName": "TESTBUTIKEN KVANTUM AB", "DeliveryName": "TESTBUTIKEN KVANTUM" if doc == "KOH1" else "", "Address1": "Postbox 99", "ZipCode": "111 11", "City": "POSTORT",
                                                                                 "DeliveryAddress1": "Testgatan 1", "DeliveryZipCode": "961 73", "DeliveryCity": "TESTKÖPING", "TermsOfDelivery": "", "WayOfDelivery": "EU", "Net": 1623.52, "TotalVAT": 194.82, "Total": 1818.0, "VATIncluded": False})))
        db.executemany("INSERT INTO fx_order_rows(doc, article_number, description, ordered, delivered, unit, price, total) VALUES(?,?,?,?,?,?,?,?)", [
            ("KOH1", "KOA1", "Testkorv 250g", 10, 10, "st", 96.0, 960.0), ("KOH1", "600", "Emballage back", 2, 2, "st", 50.0, 100.0), ("KOH1", "KORDER", "Korder", 1, 1, "st", 0.0, 0.0), ("KOH2", "KOA2", "Testskinka 500g", 5, 0, "st", 76.0, 380.0), ("KOH3", "KOA1", "Testkorv 250g", 99, 99, "st", 1.0, 99.0)])
        db.execute("UPDATE fx_orders SET our_ref='Felicia Nilsson' WHERE doc='KOH1'")
        db.commit()
        st, hs = K("GET", "/api/kampanjorder/historik?kund=KO2")
        HO = {o["doc"]: o for o in (hs or {}).get("orders", [])}
        chk["historik: kunden ser bara sina egna order, nyast först, även om adressen pekar på en annan kund"] = st == 200 and list(HO) == ["KOH2", "KOH4", "KOH1"] and hs["customer"]["customer_number"] == "KO1" and hs["total"] == 3
        chk["historik: läge, er referens och rader visas; varuvärdet är utan emballage"] = HO["KOH1"]["status"] == "Fakturerad" and HO["KOH2"]["status"] == "Produktionsplanerad" and HO["KOH4"]["status"] == "Klar för fakturering" and HO["KOH1"]["your_ref"] == "Anna" and len(HO["KOH1"]["rows"]) == 2 and HO["KOH1"]["value"] == 960.0
        chk["historik: inga interna anteckningar eller andra fält lämnas ut"] = "INTERN" not in json.dumps(hs) and set(HO["KOH1"]) == {"doc", "order_date", "delivery_date", "status", "your_ref", "our_ref", "campaign", "value", "rows"}
        chk["historik: vår referens visas, kampanjorder (raden KORDER) märks och KORDER-raden visas inte som orderrad"] = HO["KOH1"]["our_ref"] == "Felicia Nilsson" and HO["KOH1"]["campaign"] is True and HO["KOH2"]["campaign"] is False and [r["article"] for r in HO["KOH1"]["rows"]] == ["KOA1", "600"] and hs["campaign_orders"] == 1 and hs["all"] == 3
        st, hc = K("GET", "/api/kampanjorder/historik?kampanj=1")
        chk["historik: filtret Kampanjorder visar bara kampanjordrarna"] = st == 200 and [o["doc"] for o in hc["orders"]] == ["KOH1"] and hc["total"] == 1
        Q = lambda q: K("GET", "/api/kampanjorder/historik?" + q)[1]
        q1, q2, q3, q4, q5, q6 = Q("q=korv"), Q("q=TESTSKINKA"), Q("q=250%20koa1"), Q("q=korder"), Q("q=finnsinte"), Q("kampanj=1&q=skinka")
        chk["historik: sök på produkt hittar bara egna order med varan (namn eller artikelnummer, flera ord, oavsett versaler) och märker raden"] = [o["doc"] for o in q1["orders"]] == ["KOH1"] and q1["total"] == 1 and [r["hit"] for r in q1["orders"][0]["rows"]] == [True, False] and [(x["article"], x["orders"], x["qty"], x["last_price"]) for x in q1["products"]] == [("KOA1", 1, 10, 96.0)] and [o["doc"] for o in q2["orders"]] == ["KOH2"] and [o["doc"] for o in q3["orders"]] == ["KOH1"]
        chk["historik: sök ger tomt när inget matchar, kampanjmärkningen går inte att söka på, och sök + kampanjfilter gäller samtidigt"] = q4["orders"] == [] and q5["total"] == 0 and q6["orders"] == [] and [o["doc"] for o in Q("kampanj=1&q=korv")["orders"]] == ["KOH1"]
        db.execute("CREATE TABLE IF NOT EXISTS fx_wayofdelivery (code TEXT PRIMARY KEY, description TEXT NOT NULL DEFAULT '', fetched_at TEXT)")
        db.execute("INSERT OR REPLACE INTO fx_wayofdelivery(code, description) VALUES('EU','EGEN UTKÖRNING')"); db.execute("UPDATE fx_articles SET raw=? WHERE article_number='KOA1'", (json.dumps({"Weight": 250}),))
        db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, delivered, unit, price, total) VALUES('KOH1','054','HÄSTINNANLÅR CA 2500G',3,2.88,'kg',229.0,659.52)")
        db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, delivered, unit, price, total) VALUES('KOH1','525','Selma har exp. din order idag !',0,0,'per',0,0)")
        db.execute("UPDATE fx_order_rows SET delivered=9 WHERE doc='KOH1' AND article_number='KOA1'"); db.commit()
        st, fs = K("GET", "/api/kampanjorder/foljesedel/KOH1")
        chk["följesedel: annan kunds order och okänd order ger 404"] = [K("GET", "/api/kampanjorder/foljesedel/KOH3")[0], K("GET", "/api/kampanjorder/foljesedel/FINNSINTE")[0]] == [404, 404]
        chk["följesedel: leverantör, mottagare, referenser, leveransdatum och leveransform som i Fortnox-mallen"] = st == 200 and fs["supplier"]["org"] == "556508-1428" and fs["receiver"] == ["TESTBUTIKEN KVANTUM", "Testgatan 1", "961 73 TESTKÖPING"] and fs["our_ref"] == "Felicia Nilsson" and fs["your_ref"] == "Anna" and fs["delivery_date"] == "2026-11-10" and fs["way"] == "EGEN UTKÖRNING"
        FR = [(r["article"], r["qty"], r["price"], r["packaging"]) for r in fs["rows"]]
        chk["följesedel: levererat antal och pris per rad, emballage märkt, KORDER-raden inte utskriven men ordern märkt som kampanj"] = FR == [("KOA1", 9, 96.0, False), ("600", 2, 50.0, True), ("054", 2.88, 229.0, False)] and fs["done"] is True and fs["campaign"] is True
        chk["följesedel: totalvikt = kg-rader + styck × artikelvikt, emballage räknas inte (9 × 0,25 + 2,88 = 5,13 kg)"] = fs["kg"] == 5.13 and fs["no_weight"] == 0
        chk["följesedel: varor och emballage summeras var för sig, exkl. moms (864 + 659,52 = 1 523,52 · emballage 100)"] = fs["goods"] == 1523.52 and fs["packaging"] == 100.0 and fs["sum"] == 1623.52
        chk["följesedel: moms och summa inkl. moms tas rakt ur Fortnox-ordern (inga egna momssatser)"] = fs["fx_vat"] == 194.82 and fs["fx_total"] == 1818.0 and fs["fx_net"] == 1623.52 and fs["vat_included"] is False
        chk["följesedel: textrad på ordern blir ett meddelande, inte en varurad"] = fs["messages"] == ["Selma har exp. din order idag !"]
        st, fs2 = K("GET", "/api/kampanjorder/foljesedel/KOH2")
        chk["följesedel: order som inte är klar visar beställt antal och säger det"] = st == 200 and fs2["done"] is False and fs2["rows"][0]["qty"] == 5
        chk["följesedel: mottagare = bara leveransadressen, en gång; namnet från leveransadressen, annars kundens namn; postadressen skrivs inte ut"] = fs2["receiver"] == ["TESTBUTIKEN KVANTUM AB", "Testgatan 1", "961 73 TESTKÖPING"] and "Postbox" not in json.dumps(fs, ensure_ascii=False) + json.dumps(fs2, ensure_ascii=False)
        kp.goto(f"{B}/foljesedel?order=KOH1"); kp.wait_for_timeout(1800); ft = kp.inner_text("#pages")
        ftl = ft.lower().replace("\u00a0", " ")
        chk["följesedel: sidan ritas för kunden – rubrik, mottagare, leverantör, vikt, rader, meddelande, summor med moms, telefon och ordermejl i sidfoten; beställt antal skrivs aldrig ut på en klar order"] = all(x in ftl for x in ("följesedel", "#koh1", "kampanjorder", "mottagare", "leverantör", "certifierad ip livsmedel", "5,13 kg", "96,00", "229,00", "levererat", "selma har exp", "0921-56086", "order@petterssonschark.se", "1 523,52", "summa exkl. moms", "1 623,52", "kundnummer", "moms", "194,82", "summa inkl. moms", "1 818,00")) and "intern" not in ftl and "mottaget av" not in ftl and "beställt" not in ftl and "info@petterssonschark.se" not in ftl and all("ordered" not in r for r in fs["rows"])
        fsrc = open(os.path.join(SRC, "static", "foljesedel.html"), encoding="utf-8").read()
        chk["följesedel: utskriften är tonersnål (inga fyllda ytor utom arket), har sidnumrering och ingen kvittensrad"] = "Sida ${i} av ${n}" in fsrc and "print-color-adjust:exact" not in fsrc and "Mottaget av" not in fsrc and fsrc.count("background:") <= 8 and "sida 1 av 1" in ftl
        # lång order: delas på flera A4-ark med rubrikrad, sidfot och sidnummer på varje, och ingenting hamnar utanför arket
        db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, not_completed, invoice_ref, delivery_state, rows_fetched, raw) VALUES('KOH5','KO1','x','2026-11-01','2026-11-20',0,0,'','',1,'{}')")
        db.executemany("INSERT INTO fx_order_rows(doc, article_number, description, ordered, delivered, unit, price, total) VALUES('KOH5',?,?,10,10,'st',25.5,255.0)", [(str(5000 + i), f"TESTPRODUKT NUMMER {i} MED ETT GANSKA LÅNGT NAMN 500 GR KP" + (" SOM BRYTS PÅ FLERA RADER I TABELLEN FÖR ATT TESTA HÖJDEN" if i % 9 == 0 else "")) for i in range(80)]); db.commit()
        kp.goto(f"{B}/foljesedel?order=KOH5"); kp.wait_for_timeout(2000)
        info = kp.evaluate("""()=>{const sh=[...document.querySelectorAll('.sheet')];return {n:sh.length, rows:sh.reduce((a,x)=>a+x.querySelectorAll('tbody tr').length,0), heads:sh.filter(x=>x.querySelector('thead')).length,
          foots:sh.map(x=>x.querySelector('.foot').innerText.replace(/\s+/g,' ')), over:sh.filter(x=>{const f=x.querySelector('.foot').getBoundingClientRect().top; return [...x.querySelectorAll('tbody tr, .below')].some(e=>e.getBoundingClientRect().bottom>f+1)}).length, sums:document.querySelectorAll('.sum').length}}""")
        chk["lång order (80 rader): delas på flera A4-ark, alla rader med, rubrikrad och sidfot med 'Sida x av y' på varje ark, inget skrivs över sidfoten, summan en gång"] = info["n"] >= 3 and info["rows"] == 80 and info["heads"] >= info["n"] - 1 and all(f"Sida {i + 1} av {info['n']}" in f and "0921-56086" in f for i, f in enumerate(info["foots"])) and info["over"] == 0 and info["sums"] == 1
        if info["over"] or info["rows"] != 80: print("ark:", info)
        pdf = kp.pdf(path="/tmp/foljesedel_lang.pdf", prefer_css_page_size=True, print_background=False)
        import re as _re
        chk["lång order: utskriften får lika många sidor som arken på skärmen"] = len(_re.findall(rb"/Type\s*/Page[^s]", pdf)) == info["n"]
        db.execute("DELETE FROM fx_order_rows WHERE doc='KOH5'"); db.execute("DELETE FROM fx_orders WHERE doc='KOH5'"); db.commit()
        kp.screenshot(path="/tmp/foljesedel.png", full_page=True)
        kp.goto(f"{B}/foljesedel?order=KOH2"); kp.wait_for_timeout(1500); ob = kp.inner_text("#pages").lower()
        chk["order under arbete visas som Orderbekräftelse, inte Följesedel, med beställt antal"] = "orderbekräftelse" in ob and "följesedel\n" not in ob and "beräknad vikt" in ob and "beställt" in ob and kp.title().startswith("Orderbekräftelse")
        kp.screenshot(path="/tmp/orderbekraftelse.png", full_page=True)
        kp.goto(f"{B}/bestallning"); kp.wait_for_timeout(1800); kp.locator('[data-tab="hist"]').click(); kp.wait_for_timeout(1200)
        kp.locator('tr[data-h="KOH1"]').click(); kp.wait_for_timeout(400)
        ht = kp.inner_text("body")
        chk["historik: fliken Orderhistorik visar orderna och raderna i kundens vy"] = "KOH1" in ht and "KOH2" in ht and "KOH3" not in ht and "Emballage back" in ht and "619,52" in ht
        chk["historik: sidan visar vår referens, etiketten Kampanj, filterknappen och länken Följesedel"] = "Felicia Nilsson" in ht and "Kampanj" in ht and "Kampanjorder (1)" in ht and kp.locator('a[data-slip][href="/foljesedel?order=KOH1"]').inner_text() == "Följesedel" and kp.locator('a[data-slip][href="/foljesedel?order=KOH2"]').inner_text() == "Orderbekräftelse"
        kp.screenshot(path="/tmp/kund_historik.png", full_page=True)
        kp.locator("#hq").fill("skinka"); kp.wait_for_timeout(1500); hq = kp.inner_text("#body")
        chk["historik: sökfältet filtrerar listan medan man skriver och visar den träffade raden direkt"] = "KOH2" in hq and "KOH1" not in hq and "Testskinka 500g" in hq and kp.locator(".prod").count() == 1 and kp.locator("tr.hitrow").count() == 1 and "Testskinka 500g" in kp.inner_text("tr.hitrow") and "Er referens".lower() in hq.lower() and "köpt" in kp.inner_text(".prod").lower() and "5 st" in kp.inner_text(".prod") and "76,00" in hq and kp.evaluate("document.activeElement.id") == "hq"
        kp.locator("#hq").fill(""); kp.wait_for_timeout(1500)
        chk["historik: tomt sökfält visar alla order igen"] = "KOH1" in kp.inner_text("#body") and "KOH2" in kp.inner_text("#body")
        # flera följesedlar/orderbekräftelser på en gång (Mattias 2026-12-08)
        kp.locator('[data-sel="KOH1"]').check(); kp.locator('[data-sel="KOH2"]').check(); kp.wait_for_timeout(200)
        sb = kp.inner_text("#selbar"); nob = kp.locator('[data-sel]').count()
        with kp.context.expect_page() as np_: kp.locator("#selprint").click()
        mp = np_.value; mp.wait_for_timeout(2500); mt = mp.inner_text("#pages").lower()
        chk["historik: order bockas för och skrivs ut tillsammans – följesedel och orderbekräftelse i samma utskrift, varje order på eget ark med egen sidnumrering"] = "2 markerade" in sb and nob == 3 and "order=KOH1,KOH2" in mp.url and mp.locator(".sheet").count() == 2 and "följesedel" in mt and "orderbekräftelse" in mt and mt.count("sida 1 av 1") == 2 and "2 order" in mp.inner_text("#info")
        mp.goto(f"{B}/foljesedel?order=KOH1,KOH3"); mp.wait_for_timeout(2000)
        chk["flera följesedlar: en annan kunds order i listan visas inte – bara felrad för den"] = mp.locator(".sheet").count() == 1 and mp.locator('.err[data-doc="KOH3"]').count() == 1 and "99" not in mp.inner_text(".err")
        mp.close(); kp.locator("#selclear").click(); kp.wait_for_timeout(300)
        db.execute("DELETE FROM fx_order_rows WHERE doc IN ('KOH1','KOH2','KOH3','KOH4')"); db.execute("DELETE FROM fx_orders WHERE doc IN ('KOH1','KOH2','KOH3','KOH4')"); db.commit()
        kp.goto(B + "/?app=1"); kp.wait_for_timeout(1500); u1 = kp.url; kp.goto(B + "/kampanj"); kp.wait_for_timeout(1200); u2 = kp.url; kp.goto(B + "/ledning"); kp.wait_for_timeout(1200); u3 = kp.url
        chk["kund: Portalens sidor skickar kunden till beställningssidan"] = all(u.split("?")[0].endswith("/bestallning") for u in (u1, u2, u3))
        ktxt0 = kp.inner_text("body")
        chk["kund: vecka utan kampanj visar ett enkelt besked utan prislistans namn"] = "KOTEST" not in ktxt0
        kp.goto(f"{B}/bestallning?vecka={wk}"); kp.wait_for_timeout(2000)
        ktxt = kp.inner_text("body")
        chk["kund: sidan visar egen butik och kampanj utan kundsök, prislista, meny eller länkar in i Portalen"] = "Testbutiken Kvantum" in ktxt and "Testkorv 250g" in ktxt and "Byt kund" not in ktxt and "Till appen" not in ktxt and "KOTEST" not in ktxt and "Logga ut" in ktxt and kp.locator("#psNavB").count() == 0 and "Kundens inloggningar" not in ktxt
        kp.screenshot(path="/tmp/kund_bestallning.png", full_page=True)
        st, ko_ = K("POST", "/api/kampanjorder", {"customer": "KO2", "week": wk, "token": "tok-kund-00001", "qty": {days[0]: {"KOA2": 7}}})
        mine = (ko_ or {}).get("orders", [{}])[0]
        chk["kund: order läggs på egen kund med vår referens B2B, er referens = personens namn"] = st == 201 and mine["customer_number"] == "KO1" and mine["our_ref"] == "B2B" and mine["your_ref"] == "Anna i kassan" and mine["total"] == 7 * 76
        db.execute("INSERT INTO camp_orders(token, customer_number, customer_name, week_monday, delivery_date, status, total) VALUES('tok-annan-kund','KO2','Butik utan lista',?,?,'sparad',0)", (mon.isoformat(), days[0])); db.commit()
        other = db.execute("SELECT id FROM camp_orders WHERE token='tok-annan-kund'").fetchone()[0]
        chk["kund: kan makulera egen order men inte en annan kunds"] = K("DELETE", f"/api/kampanjorder/{other}")[0] == 404 and K("DELETE", f"/api/kampanjorder/{mine['id']}")[0] == 200
        # spärr per konto (kundnummer går att gissa)
        k2 = b.new_context().new_page(); k2.goto(B + "/kund"); L2 = lambda pw: k2.evaluate(P, ["POST", "/api/login", {"username": "KO1-2", "password": pw}])[0]
        codes = [L2("fel-%d" % i) for i in range(5)] + [L2(a2["password"])]
        chk["kund: efter 5 fel spärras kontot i 15 minuter, även med rätt lösenord"] = codes == [401] * 5 + [429]
        # nytt lösenord från säljledaren avslutar kundens pågående inloggning
        uid = db.execute("SELECT id FROM users WHERE username='KO1'").fetchone()[0]
        st, rs = A("PUT", f"/api/kampanjorder/kundkonto/{uid}", {"reset": True})
        chk["kundkonto: nytt engångslösenord avslutar pågående inloggning"] = st == 200 and len(rs["password"]) == 12 and K("GET", "/api/me")[0] == 401
        st, _ = A("PUT", f"/api/kampanjorder/kundkonto/{uid}", {"active": False})
        chk["kundkonto: avstängd inloggning går inte att använda"] = st == 200 and K("POST", "/api/login", {"username": "KO1", "password": rs["password"]})[0] == 401
        pg.goto(f"{B}/bestallning?kund=KO1&vecka={wk}"); pg.wait_for_timeout(2000)
        st, am = A("PUT", f"/api/kampanjorder/kundkonto/{uid}", {"email": "butik@testbutiken.example"})
        chk["kundkonto: e-post per inloggning sparas av säljledaren"] = st == 200 and any(x["email"] == "butik@testbutiken.example" for x in am["accounts"])
        # Mattias 2026-12-07: sidan heter Beställ kampanjer, kunden byts på plats med smart sök, alla kommande kampanjer på ett ställe,
        # och kundens inloggningar ligger på en egen sida som bara säljledning/admin når
        body = pg.inner_text("body"); st, bd = A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")
        chk["sidan heter Beställ kampanjer och inloggningarna ligger inte längre här (bara en länk för den som får)"] = "Beställ kampanjer" in body and "Kundens inloggningar" not in body and pg.locator("#anew").count() == 0 and pg.locator("#acclink").count() == 1 and "accounts" not in bd and bd["can_accounts"] is True and "Kommande kampanjer" not in body
        upw = [w for w in bd["weeks"] if w["key"] == wk]
        chk["alla kampanjveckor: veckan finns med varor, kampanjpris, leveransdagar och lagda ordrar"] = len(upw) == 1 and {r["article"] for r in upw[0]["rows"]} == {"KOA1", "KOA2"} and all(r["net"] > 0 for r in upw[0]["rows"]) and len(upw[0]["days"]) == 2 and len(upw[0]["orders"]) >= 1
        st, b0 = A("GET", "/api/kampanjorder/underlag?kund=KO1")
        chk["alla kampanjveckor: utan vald vecka öppnas närmaste vecka som har en kampanj"] = st == 200 and (bool(b0["rows"]) or not b0["weeks"])
        # två kampanjveckor: båda fylls i på samma sida och skickas på en gång (Mattias 2026-12-07)
        mon2 = mon + timedelta(days=7); wk2 = "%d-%02d" % mon2.isocalendar()[:2]
        cid2 = db.execute("INSERT INTO camp(name,price_list,date_from,date_to,status,note) VALUES('Test v2','KOTEST',?,?,'publicerad','')", (mon2.isoformat(), (mon2 + timedelta(days=4)).isoformat())).lastrowid
        db.execute("INSERT INTO camp_rows(camp_id,article_number,discount_pct,sort) VALUES(?,?,?,1)", (cid2, "KOA2", 10)); db.commit()
        n_before = db.execute("SELECT COUNT(*) FROM camp_orders WHERE customer_number='KO1'").fetchone()[0]
        pg.goto(f"{B}/bestallning?kund=KO1"); pg.wait_for_timeout(2200)
        secs = pg.locator(".wkh").count(); nq = pg.locator("input.q").count()
        pg.locator(f'input.q[data-d="{days[1]}"][data-a="KOA2"]').fill("5"); d2 = mon2.isoformat()
        pg.locator(f'input.q[data-d="{d2}"][data-a="KOA2"]').fill("3"); pg.wait_for_timeout(300); st_txt = pg.inner_text("#sumtxt")
        pg.locator("#send").click(); pg.wait_for_timeout(700)
        if pg.locator("#up[open]").count(): pg.locator("#upno").click()
        pg.wait_for_timeout(3000)
        new = db.execute("SELECT week_monday, delivery_date, total FROM camp_orders WHERE customer_number='KO1' ORDER BY id DESC LIMIT ?", (max(0, db.execute("SELECT COUNT(*) FROM camp_orders WHERE customer_number='KO1'").fetchone()[0] - n_before),)).fetchall()
        chk["alla kampanjveckor på en sida: två veckor visas med var sin tabell, summan räknas över båda (5×76 + 3×72 = 596,00)"] = secs == 2 and nq == 6 and "596,00" in st_txt and "2 order" in st_txt
        chk["alla kampanjveckor: ett tryck lägger en order per vecka/leveransdag med rätt veckopris"] = sorted((r[0], r[1], r[2]) for r in new) == sorted([(mon.isoformat(), days[1], 380.0), (mon2.isoformat(), d2, 216.0)])
        if len(new) != 2: print("nya ordrar:", [tuple(r) for r in new], st_txt, pg.inner_text("#toast"))
        # fredagen (Mattias 2026-12-08): en kampanj går att beställa till från fredagen före t.o.m. fredagen i veckan – alla kundens leveransdagar.
        # Samma fredag står därför i två kampanjers tabeller, med var sin kampanjs varor och pris.
        db.execute("DELETE FROM fx_customers WHERE customer_number='KO3'")
        db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES('KO3','Fredagsbutiken','Testköping',1,'{}','KOTEST',?)", (json.dumps({"Comments": "DELIVERY_DAYS=Tor, Fre\r\nEMBALLAGE=KOEMB"}),))
        db.execute("DELETE FROM fx_articles WHERE article_number='KOEMB'"); db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES('KOEMB','SRS BACK','st',40.0,1,'','{}','{}')"); db.commit()
        st, f3 = A("GET", "/api/kampanjorder/underlag?kund=KO3"); W3 = {w["key"]: w for w in f3["weeks"]}
        fri = (mon + timedelta(days=4)).isoformat(); thu = (mon + timedelta(days=3)).isoformat(); d1 = [d["date"] for d in W3.get(wk, {}).get("days", [])]; d2 = [d["date"] for d in W3.get(wk2, {}).get("days", [])]
        chk["fredag: kampanjen går att beställa till torsdag och fredag i veckan (och fredagen före om den inte passerat); samma fredag finns också på nästa kampanj"] = st == 200 and d1[-2:] == [thu, fri] and all(x in ((mon - timedelta(days=3)).isoformat(), thu, fri) for x in d1) and d2[0] == fri and len(d2) == 3
        pg.goto(f"{B}/bestallning?kund=KO3"); pg.wait_for_timeout(2200)
        s1 = pg.locator(f'.wkh[data-w="{wk}"] + .ps-card'); s2 = pg.locator(f'.wkh[data-w="{wk2}"] + .ps-card')
        chk["fredag på sidan: alla rutor går att fylla i – varje kampanj har sina varor på alla sina leveransdagar"] = s1.locator("input.q").count() == 2 * len(d1) and s2.locator("input.q").count() == 3 and pg.locator("td.y.off").count() == 0 and s1.locator(f'input.q[data-d="{fri}"]').count() == 2 and s2.locator(f'input.q[data-d="{fri}"]').count() == 1
        s1.locator(f'input.q[data-d="{fri}"][data-a="KOA2"]').fill("2"); s2.locator(f'input.q[data-d="{fri}"][data-a="KOA2"]').fill("4"); pg.wait_for_timeout(300); fs_ = pg.inner_text("#sumtxt")
        pg.locator("#send").click(); pg.wait_for_timeout(700)
        if pg.locator("#up[open]").count(): pg.locator("#upno").click()
        pg.wait_for_timeout(3000)
        fo = sorted(tuple(r) for r in db.execute("SELECT week_monday, delivery_date, total FROM camp_orders WHERE customer_number='KO3'"))
        chk["fredag: samma fredag beställd på två kampanjer blir två order med var sin kampanjs pris (2×76 + 4×72 = 440,00)"] = "440,00" in fs_ and fo == sorted([(mon.isoformat(), fri, 152.0), (mon2.isoformat(), fri, 288.0)])
        if len(fo) != 2: print("fredag:", fo, fs_, pg.inner_text("#toast"))
        er = [tuple(r) for r in db.execute("SELECT r.article_number, r.qty, r.price, r.is_packaging, r.id FROM camp_order_rows r JOIN camp_orders o ON o.id=r.order_id WHERE o.customer_number='KO3' ORDER BY r.id")]
        chk["emballage på kampanjorder: kundens emballage (EMBALLAGE på kundkortet) läggs först på varje order, märkt, och räknas inte i ordervärdet"] = len(er) == 4 and er[0][:4] == ("KOEMB", 1, 40.0, 1) and er[1][0] == "KOA2" and er[2][:4] == ("KOEMB", 1, 40.0, 1) and "emballage" in pg.inner_text("body").lower()
        db.execute("DELETE FROM fx_articles WHERE article_number='KOEMB'")
        db.execute("DELETE FROM camp_order_rows WHERE order_id IN (SELECT id FROM camp_orders WHERE customer_number='KO3')"); db.execute("DELETE FROM camp_orders WHERE customer_number='KO3'"); db.execute("DELETE FROM fx_customers WHERE customer_number='KO3'")
        db.execute("DELETE FROM camp_rows WHERE camp_id=?", (cid2,)); db.execute("DELETE FROM camp WHERE id=?", (cid2,)); db.commit()
        pg.goto(f"{B}/bestallning?kund=KO1&vecka={wk}"); pg.wait_for_timeout(1800)
        url0 = pg.url; pg.locator("#change").click(); pg.wait_for_timeout(200)
        pg.locator("#cq").fill("utan lista"); pg.wait_for_timeout(700)
        hit = pg.locator("#hits .hit"); n_hit = hit.count(); same = pg.url == url0 and "Testkorv 250g" in pg.inner_text("#body")
        pg.locator("#cq").press("Enter"); pg.wait_for_timeout(1500)
        chk["byt kund: sökfält med förslag på samma sida (ingen ny sida), Enter väljer första förslaget"] = n_hit == 1 and same and "Butik utan lista" in pg.inner_text("#pick") and "kund=KO2" in pg.url and pg.locator("#cq").count() == 0
        pg.locator("#cname").click(); pg.wait_for_timeout(200); pg.locator("#cq").press("Escape"); pg.wait_for_timeout(200)
        chk["byt kund: Esc avbryter och kunden står kvar"] = "Butik utan lista" in pg.inner_text("#pick") and pg.locator("#cq").count() == 0
        pg.goto(f"{B}/admin/kundinloggningar"); pg.wait_for_timeout(1500); ov = pg.inner_text("body")
        chk["kundinloggningar: egen sida med alla kunder som har inloggning"] = "Kunder som har inloggning" in ov and "Testbutiken Kvantum" in ov and pg.locator('tr[data-c="KO1"]').count() == 1
        pg.locator('tr[data-c="KO1"]').click(); pg.wait_for_timeout(1200); at = pg.inner_text("body")
        chk["kundinloggningar: kundens inloggningar visas och nya kan skapas"] = "KO1-2" in at and pg.locator("#anew").count() == 1 and "butik@testbutiken.example" in pg.locator('[data-amail]').first.input_value()
        pg.locator("#aname").fill("Ny i charken"); pg.locator("#anew").click(); pg.wait_for_timeout(1200)
        chk["kundinloggningar: ny inloggning skapas och engångslösenordet visas en gång"] = pg.locator("#npu").inner_text() == "KO1-3" and len(pg.locator("#npp").inner_text()) == 12
        st, la = A("GET", "/api/kampanjorder/kundkonton?kund=KO1")
        nu = db.execute("SELECT id FROM users WHERE username='KO1-3'").fetchone()[0]; kc = b.new_context(); k3 = kc.new_page(); k3.goto(B + "/kund")
        l3 = k3.evaluate(P, ["POST", "/api/login", {"username": "KO1-3", "password": pg.locator("#npp").inner_text()}])[0]
        g1 = k3.evaluate(P, ["GET", "/api/kampanjorder/kundkonton", None])[0]; g2 = k3.evaluate(P, ["GET", "/api/kampanjorder/kundkonton?kund=KO1", None])[0]; g3 = k3.evaluate(P, ["POST", "/api/kampanjorder/kundkonto", {"customer": "KO1"}])[0]
        k3.goto(B + "/admin/kundinloggningar"); k3.wait_for_timeout(1200)
        chk["kundinloggningar: en inloggad kund når varken sidan eller funktionerna bakom den"] = l3 == 200 and g1 == 403 and g2 == 403 and g3 == 403 and "/kundinloggningar" not in k3.url and "Kunder som har inloggning" not in k3.inner_text("body") and st == 200 and len(la["accounts"]) == 3
        kc.close()
        # rensa testorder inför driftstart (Mattias 2026-12-08): bara admin, bara med ordet RENSA, allt sparas i arkiv
        n0 = db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0]; r0 = db.execute("SELECT COUNT(*) FROM camp_order_rows").fetchone()[0]; a0 = db.execute("SELECT COUNT(*) FROM camp_orders_removed").fetchone()[0]
        st, tp = A("GET", "/api/kampanjorder/testorder"); st1, _ = A("POST", "/api/kampanjorder/testorder/rensa", {"confirm": "ja"}); st2, _ = A("POST", "/api/kampanjorder/testorder/rensa", {"confirm": "RENSA", "fore": "inte ett datum"})
        chk["rensa testorder: förhandsvisningen räknar orderna och ändrar inget; fel bekräftelseord och fel datum avvisas"] = st == 200 and tp["orders"] == n0 and tp["test_mode"] is True and n0 >= 3 and st1 == 400 and st2 == 400 and db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == n0
        # ta bort en enstaka testorder; kund får inte; i drift (testläge av) går varken enstaka eller alla att ta bort
        one = db.execute("SELECT id FROM camp_orders ORDER BY id LIMIT 1").fetchone()[0]
        stc = K("POST", f"/api/kampanjorder/{one}/tabort", {})[0]; A("PUT", "/api/kampanjorder/testlage", {"on": False})
        off1 = A("POST", f"/api/kampanjorder/{one}/tabort", {})[0]; off2 = A("POST", "/api/kampanjorder/testorder/rensa", {"confirm": "RENSA"})[0]; off3 = A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")[1]["can_remove"]
        A("PUT", "/api/kampanjorder/testlage", {"on": True}); on3 = A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")[1]["can_remove"]
        st, rm = A("POST", f"/api/kampanjorder/{one}/tabort", {})
        chk["ta bort testorder: admin kan ta bort en enstaka order i testläge (sparas i arkivet); kund kan inte; i drift är det spärrat"] = stc in (401, 403) and off1 == 403 and off2 == 403 and off3 is False and on3 is True and st == 200 and db.execute("SELECT COUNT(*) FROM camp_orders WHERE id=?", (one,)).fetchone()[0] == 0 and db.execute("SELECT COUNT(*) FROM camp_orders_removed WHERE order_id=?", (one,)).fetchone()[0] == 1 and A("POST", f"/api/kampanjorder/{one}/tabort", {})[0] == 404
        n0 -= 1; a0 += 1
        st, t0 = A("POST", "/api/kampanjorder/testorder/rensa", {"confirm": "RENSA", "fore": "2000-01-01"})
        chk["rensa testorder: med datum rensas bara order lagda före det (här: inga)"] = st == 200 and t0["removed"] == 0 and t0["left"] == n0
        pg.goto(f"{B}/admin/kundinloggningar"); pg.wait_for_timeout(1800)
        dis = pg.locator("#cgo").is_disabled(); pg.locator("#cconf").fill("RENSA"); pg.wait_for_timeout(200); pg.locator("#cgo").click(); pg.wait_for_timeout(1500)
        arch = db.execute("SELECT data FROM camp_orders_removed ORDER BY id DESC LIMIT 1").fetchone()
        chk["rensa testorder: knappen kräver ordet RENSA; alla order och rader tas bort och sparas hela i arkivet"] = dis and db.execute("SELECT COUNT(*) FROM camp_orders").fetchone()[0] == 0 and db.execute("SELECT COUNT(*) FROM camp_order_rows").fetchone()[0] == 0 and db.execute("SELECT COUNT(*) FROM camp_orders_removed").fetchone()[0] == a0 + n0 and r0 > 0 and "rows" in json.loads(arch[0]) and "0 order" in pg.inner_text("#clr")
        st, nb = A("GET", f"/api/kampanjorder/underlag?kund=KO1&vecka={wk}")
        chk["rensa testorder: kampanjen, kunden och kundinloggningarna finns kvar; inga lagda order visas längre"] = st == 200 and len(nb["rows"]) == 2 and nb["orders"] == [] and db.execute("SELECT COUNT(*) FROM users WHERE customer_number='KO1'").fetchone()[0] >= 1 and db.execute("SELECT COUNT(*) FROM camp WHERE price_list='KOTEST'").fetchone()[0] >= 1
        chk["inga JS-fel i kundens vy"] = not kerr
        if kerr: print("JS-fel kund:", kerr[:3])
        db.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE customer_number IN ('KO1','KO2'))"); db.execute("DELETE FROM users WHERE customer_number IN ('KO1','KO2')")
        db.execute("DELETE FROM camp_orders WHERE token='tok-annan-kund'"); db.commit()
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
