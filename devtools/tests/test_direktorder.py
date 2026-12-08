"""Direktorder: personalen skriver in en order på en kund. Sparas i Portalen och mejlas till orderkontoret – skriver inte till Fortnox.
Testdata (påhittad) läggs direkt i testkopians databas (PS_TEST_DIR), servern på port 8099 (admin/Admin12345)."""
import json, os, sqlite3, sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, SRC)
B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
chk = {}; T = date.today(); D1 = (T + timedelta(days=2)).isoformat()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
def clean():
    db.execute("DELETE FROM do_rows WHERE order_id IN (SELECT id FROM do_orders WHERE customer_number IN ('DO1','DO2'))"); db.execute("DELETE FROM do_orders WHERE customer_number IN ('DO1','DO2')")
    db.execute("DELETE FROM fx_prices WHERE price_list='DOL'"); db.execute("DELETE FROM fx_articles WHERE article_number LIKE 'DA%'"); db.execute("DELETE FROM fx_customers WHERE customer_number IN ('DO1','DO2')")
    db.execute("DELETE FROM fx_cinvoice_rows WHERE doc='DOF1'"); db.execute("DELETE FROM fx_cinvoices WHERE doc='DOF1'"); db.execute("DELETE FROM settings WHERE key IN ('ko_test_mode','do_max_discount')")
    db.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE customer_number IN ('DO1','DO2'))"); db.execute("DELETE FROM users WHERE customer_number IN ('DO1','DO2')"); db.execute("DELETE FROM crm_sellers WHERE name='Dora Direkt'"); db.commit()
clean()
db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active) VALUES('KORDER','Korder','st',1)")
for nr, nm, un, sp, act, note in (("DA1", "FALUKORV 18% 700G X 9 ST", "st", 500.0, 1, "PACK_SIZE=9"), ("DA2", "FLATRÖKT SKINKA CA 500G", "kg", 120.0, 1, ""), ("DA3", "Bara artikelkortspris", "st", 77.0, 1, ""),
                              ("DA4", "Helt utan pris", "st", None, 1, ""), ("DA5", "Inaktiv vara", "st", 10.0, 0, "")):
    db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES(?,?,?,?,?,'','{}',?)", (nr, nm, un, sp, act, json.dumps({"Note": note})))
for a, q, p in (("DA1", 0, 415.8), ("DA1", 10, 400.0), ("DA2", 0, 99.0), ("DA5", 0, 9.0)):
    db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('DOL',?,?,?)", (a, q, p))
db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES('DO1','WILLYS TESTSTAD','Teststad',1,'{}','DOL',?)", (json.dumps({"Comments": "DELIVERY_DAYS=Mån, Tor"}),))
db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES('DO2','Inaktiv kund','Teststad',0,'{}','DOL',NULL)")
db.execute("INSERT INTO fx_cinvoices(doc, customer_number, invoice_date, cancelled) VALUES('DOF1','DO1','2026-11-01',0)")
db.executemany("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, vat) VALUES('DOF1',?,?,1,1,6)", [("DA1", "x"), ("DA2", "x")])
db.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Dora Direkt', NULL, 'Dora', 1, ?)", (T.isoformat(),)); db.commit()

with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, bs = A("GET", "/api/direktorder/underlag?kund=DO1")
    chk["underlag: kund, prislista, leveransdagar, vår referens och högsta rabatt"] = st == 200 and bs["customer"]["price_list"] == "DOL" and bs["customer"]["delivery_days"] == [0, 3] and bs["max_discount"] == 15 and bs["our_ref"] and bs["orders"] == [] and "Dora Direkt" in bs["refs"] and bs["refs"][0] == bs["our_ref"] and len(bs["next_days"]) == 10 and all(date.fromisoformat(x).weekday() in (0, 3) and x > T.isoformat() for x in bs["next_days"]) and bs["customer_mode"] is False
    st, ar = A("GET", "/api/direktorder/artiklar?kund=DO1&q=da"); AR = {x["article"]: x for x in ar["articles"]}
    chk["artikelsök: aktiva artiklar med kundens pris; pris ur artikelkortet märks; inaktiv och KORDER visas inte"] = st == 200 and AR["DA1"]["price"] == 415.8 and AR["DA1"]["price_source"] == "prislista" and AR["DA1"]["pack"] == 9 and AR["DA1"]["vat"] == 6 and AR["DA3"]["price"] == 77.0 and AR["DA3"]["price_source"] == "artikelkort" and AR["DA4"]["price"] is None and "DA5" not in AR and A("GET", "/api/direktorder/artiklar?kund=DO1&q=korder")[1]["articles"] == []
    chk["artikelsök: exakt artikelnummer kommer först"] = A("GET", "/api/direktorder/artiklar?kund=DO1&q=da2")[1]["articles"][0]["article"] == "DA2"
    body = {"customer": "DO1", "delivery_date": D1, "your_ref": "Kalle", "message": "Ring först", "token": "do-test-token-1", "rows": [{"article": "DA1", "qty": 2}, {"article": "DA2", "qty": "1,5", "discount_pct": 10}, {"article": "DA1X", "qty": ""}]}
    bad = lambda **kw: A("POST", "/api/direktorder", {**body, "token": "do-test-bad-" + str(len(kw)) + str(sorted(kw)[0]), **kw})
    chk["regler: okänd/inaktiv artikel, antal 0, rabatt över 15 %, pris saknas, datum bakåt, inaktiv kund och tom order avvisas"] = [bad(rows=[{"article": "FINNSINTE", "qty": 1}])[0], bad(rows=[{"article": "DA5", "qty": 1}])[0], bad(rows=[{"article": "DA1", "qty": 0}])[0],
        bad(rows=[{"article": "DA1", "qty": 1, "discount_pct": 16}])[0], bad(rows=[{"article": "DA4", "qty": 1}])[0], bad(delivery_date=(T - timedelta(days=1)).isoformat())[0], bad(customer="DO2")[0], bad(rows=[])[0], bad(rows=[{"article": "KORDER", "qty": 1}])[0]] == [400] * 9
    body["rows"] = body["rows"][:2]
    st, cr = A("POST", "/api/direktorder", body); o = (cr or {}).get("order", {}); R = {r["article_number"]: r for r in o.get("rows", [])}
    chk["order: sparas med pris räknat på servern (2 × 415,80 + 1,5 × 99 − 10 % = 965,25), referenser och moms när den är känd"] = st == 201 and o["total"] == 965.25 and R["DA1"]["price"] == 415.8 and R["DA2"]["price"] == 89.1 and R["DA2"]["list_price"] == 99.0 and R["DA2"]["discount_pct"] == 10 and o["your_ref"] == "Kalle" and o["our_ref"] and o["vat"] == round(965.25 * 0.06, 2) and o["discounted"] is True and o["status"] == "sparad"
    chk["order: i testmiljön går inget mejl till verkliga mottagare – felet sparas på ordern och visas"] = bool(cr["mail_error"]) and o["mail_at"] is None and cr["mail_to"]
    st, dup = A("POST", "/api/direktorder", body)
    chk["order: samma order skickad två gånger ger ingen dubblett"] = st == 200 and dup["duplicate"] is True and dup["order"]["id"] == o["id"] and db.execute("SELECT COUNT(*) FROM do_orders WHERE customer_number='DO1'").fetchone()[0] == 1
    st, t2 = A("POST", "/api/direktorder", {**body, "token": "do-test-token-2", "rows": [{"article": "DA1", "qty": 12}, {"article": "DA3", "qty": 1}]}); R2 = {r["article_number"]: r for r in t2["order"]["rows"]}
    chk["pris: prissteget för antalet används (12 st → 400,00); pris ur artikelkortet märks; okänd moms ger ingen momssumma"] = st == 201 and R2["DA1"]["price"] == 400.0 and R2["DA3"]["price_source"] == "artikelkort" and t2["order"]["vat"] is None
    st, t3 = A("POST", "/api/direktorder", {**body, "token": "do-test-token-3", "our_ref": "Dora Direkt", "rows": [{"article": "DA1", "qty": 1}]}); st4, t4 = A("POST", "/api/direktorder", {**body, "token": "do-test-token-4", "our_ref": "Någon Påhittad", "rows": [{"article": "DA1", "qty": 1}]})
    chk["vår referens: går att välja bland säljarna i säljarregistret; ett namn som inte finns där ersätts med den inloggade"] = st == 201 and t3["order"]["our_ref"] == "Dora Direkt" and st4 == 201 and t4["order"]["our_ref"] == bs["our_ref"]
    for x in (t3, t4): A("POST", f"/api/direktorder/{x['order']['id']}/tabort", {})
    st, ls = A("GET", "/api/direktorder?q=skinka"); st2, l2 = A("GET", "/api/direktorder?kund=DO1")
    chk["lista: sök på vara, kund eller ordernummer; kundens order nyast först"] = st == 200 and [x["id"] for x in ls["orders"]] == [o["id"]] and [x["id"] for x in l2["orders"]] == [t2["order"]["id"], o["id"]] and A("GET", f"/api/direktorder?q=d{o['id']}")[1]["total"] >= 1
    chk["fortnox: inget skrivs dit – modulen innehåller inga Fortnox-anrop"] = not any(x in open(os.path.join(SRC, "direktorder.py"), encoding="utf-8").read() for x in ("fortnox._http", "import fortnox", "api.fortnox", "_create_fortnox"))
    # sidan
    pg.goto(B + "/direktorder?kund=DO1"); pg.wait_for_timeout(1800); t = pg.inner_text("body")
    chk["sidan: kund, orderhuvud, tom rad och kundens senaste order med rader under"] = "DO1 – WILLYS TESTSTAD" in t and "Ny order" in t and pg.locator("#rows tr").count() == 1 and pg.locator("tr[data-do]").count() == 2 and pg.locator("tr.hitrow .hits > div").count() >= 4 and "Rabatt" in t
    a0 = pg.locator('#rows tr[data-i="0"] [data-f="article"]'); a0.fill("falu"); pg.wait_for_timeout(700); n_ac = pg.locator('#rows tr[data-i="0"] .acl div[data-j]').count(); a0.press("Enter"); pg.wait_for_timeout(500)
    pg.keyboard.type("3"); pg.keyboard.press("Enter"); pg.wait_for_timeout(700)
    a1 = pg.locator('#rows tr[data-i="1"] [data-f="article"]'); foc = pg.evaluate("document.activeElement.dataset.f + ':' + document.activeElement.closest('tr').dataset.i")
    a1.fill("DA2"); pg.wait_for_timeout(700); a1.press("Enter"); pg.wait_for_timeout(500); pg.keyboard.type("2"); pg.keyboard.press("Tab"); pg.wait_for_timeout(500)
    pg.locator('#rows tr[data-i="1"] [data-f="disc"]').fill("20"); pg.locator('#rows tr[data-i="1"] [data-f="disc"]').press("Tab"); pg.wait_for_timeout(400); badd = pg.locator("table.rows input.bad").count()
    pg.locator('#rows tr[data-i="1"] [data-f="disc"]').fill("5"); pg.locator('#rows tr[data-i="1"] [data-f="disc"]').press("Tab"); pg.wait_for_timeout(400); sm = pg.inner_text("#sumbar").replace("\xa0", " ").replace("\u202f", " ")
    chk["sidan: artikelsök med förslag, Enter väljer och går till antal, Enter i antal går till nästa rad; ny tom rad läggs till"] = n_ac == 1 and foc == "article:1" and pg.locator("#rows tr").count() == 3
    chk["sidan: för hög rabatt rödmarkeras; summan räknas (3 × 415,80 + 2 × 99 − 5 % = 1 435,50) med moms 6 %"] = badd == 1 and "1 435,50 kr" in sm and "moms 86,13" in sm and "1 521,63" in sm
    chips = pg.locator("#dchips [data-day]").count(); pg.locator("#dchips [data-day]").nth(1).click(); pg.wait_for_timeout(400); chip_ok = pg.locator("#deliv").input_value() == bs["next_days"][1] and "1 435,50" in pg.inner_text("#sumbar").replace("\xa0", " ")
    pg.locator("#oref").select_option("Dora Direkt")
    pg.locator("#yref").fill("Lisa"); pg.locator("#deliv").fill(D1); pg.locator("#deliv").dispatch_event("change"); pg.wait_for_timeout(500); note = "inte en av kundens leveransdagar" in pg.inner_text("body") or date.fromisoformat(D1).weekday() in (0, 3)
    pg.locator("#save").click(); pg.wait_for_timeout(2500)
    last = db.execute("SELECT id, total, your_ref, delivery_date, our_ref FROM do_orders WHERE customer_number='DO1' ORDER BY id DESC LIMIT 1").fetchone()
    chk["sidan: kundens leveransdagar som snabbval (raderna står kvar), Vår referens väljs i en lista och sparas på ordern"] = chips == 10 and chip_ok and last[4] == "Dora Direkt"
    chk["sidan: ordern sparas med rätt summa och referens, formuläret töms och ordern syns i listan; avvikande leveransdag påpekas"] = last[1] == 1435.5 and last[2] == "Lisa" and last[3] == D1 and note and pg.locator("#rows tr").count() == 1 and pg.locator(f'tr[data-do="{last[0]}"]').count() == 1
    pg.locator(f'[data-copy="{last[0]}"]').click(); pg.wait_for_timeout(1500)
    chk["sidan: Kopiera lägger samma varor i en ny order med dagens priser"] = pg.locator("#rows tr").count() == 3 and "1 435,50 kr" in pg.inner_text("#sumbar").replace("\xa0", " ").replace("\u202f", " ")
    pg.locator(f'[data-del="{last[0]}"]').click(); pg.wait_for_timeout(1500)
    chk["makulera: ordern makuleras (raderas inte) och de kopierade raderna står kvar"] = db.execute("SELECT status FROM do_orders WHERE id=?", (last[0],)).fetchone()[0] == "makulerad" and pg.locator("#rows tr").count() == 3 and A("DELETE", f"/api/direktorder/{last[0]}")[0] == 409
    # testläge: ta bort testorder, och rensningen inför driftstart tar även direktorder
    n0 = db.execute("SELECT COUNT(*) FROM do_orders").fetchone()[0]; A("PUT", "/api/kampanjorder/testlage", {"on": False}); off = A("POST", f"/api/direktorder/{last[0]}/tabort", {})[0]; A("PUT", "/api/kampanjorder/testlage", {"on": True})
    st, rm = A("POST", f"/api/direktorder/{last[0]}/tabort", {}); st2, tp = A("GET", "/api/kampanjorder/testorder")
    chk["testläge: administratören kan ta bort en testorder (sparas i arkivet); i drift är det spärrat; förhandsvisningen räknar direktorder"] = off == 403 and st == 200 and db.execute("SELECT COUNT(*) FROM do_orders").fetchone()[0] == n0 - 1 and db.execute("SELECT COUNT(*) FROM do_orders_removed WHERE order_id=?", (last[0],)).fetchone()[0] >= 1 and tp["direct_orders"] == n0 - 1
    # kundinloggning: direktorder på egen butik – bara egna leveransdagar, ingen rabatt, Vår referens B2B
    st, acc = A("POST", "/api/kampanjorder/kundkonto", {"customer": "DO1", "name": "Kalle i charken"})
    kc = b.new_context(viewport={"width": 1200, "height": 900}); kp = kc.new_page(); kerr = []; kp.on("pageerror", lambda e: kerr.append(str(e))); kp.on("dialog", lambda d: d.accept())
    kp.goto(B + "/kund"); K = lambda m, u, body=None: kp.evaluate(P, [m, u, body])
    K("POST", "/api/login", {"username": "DO1", "password": acc["password"]}); K("POST", "/api/me/password", {"old": acc["password"], "new": "Willys-korv-2026"})
    st, kb = K("GET", "/api/direktorder/underlag?kund=DO2"); nd = kb["next_days"]; bad_day = next((T + timedelta(days=i)).isoformat() for i in range(1, 9) if (T + timedelta(days=i)).weekday() not in (0, 3))
    chk["kund: ser alltid sin egen butik, ingen rabatt, inga säljarnamn eller mejladresser"] = st == 200 and kb["customer"]["customer_number"] == "DO1" and kb["customer_mode"] is True and kb["max_discount"] == 0 and kb["refs"] == [] and kb["mail_to"] == "" and kb["our_ref"] == "B2B" and "Dora" not in json.dumps(kb)
    kbody = lambda **kw: {"customer": "DO2", "delivery_date": nd[0], "token": "do-kund-token-" + str(len(kw)) + "".join(sorted(kw)), "rows": [{"article": "DA1", "qty": 2}], **kw}
    chk["kund: bara egna leveransdagar går att välja, rabatt går inte att ge"] = K("POST", "/api/direktorder", kbody(delivery_date=bad_day))[0] == 400 and K("POST", "/api/direktorder", kbody(delivery_date=T.isoformat()))[0] == 400 and K("POST", "/api/direktorder", kbody(rows=[{"article": "DA1", "qty": 2, "discount_pct": 5}]))[0] == 400
    st, ko_ = K("POST", "/api/direktorder", kbody(our_ref="Dora Direkt")); mine = (ko_ or {}).get("order", {})
    chk["kund: ordern läggs på egen kund med Vår referens B2B och er referens = personens namn; inga mejlfel visas för kunden"] = st == 201 and mine["customer_number"] == "DO1" and mine["our_ref"] == "B2B" and mine["your_ref"] == "Kalle i charken" and mine["total"] == 831.6 and ko_["mail_error"] == "" and ko_["mail_to"] == "" and mine["mail_error"] == ""
    other = db.execute("SELECT id FROM do_orders WHERE customer_number='DO1' AND our_ref<>'B2B' AND status='sparad' LIMIT 1").fetchone()
    db.execute("INSERT INTO do_orders(token, customer_number, customer_name, order_date, delivery_date, status, total) VALUES('do-annan-kund','DO2','Inaktiv kund',?,?,'sparad',0)", (T.isoformat(), D1)); db.commit(); oid2 = db.execute("SELECT id FROM do_orders WHERE token='do-annan-kund'").fetchone()[0]
    chk["kund: ser bara egna order, kan makulera egen men inte en annan kunds, och når inte borttagning, mejl eller andra funktioner"] = all(o["customer_number"] == "DO1" for o in K("GET", "/api/direktorder?kund=DO2")[1]["orders"]) and K("DELETE", f"/api/direktorder/{oid2}")[0] == 404 and K("DELETE", f"/api/direktorder/{mine['id']}")[0] == 200 \
        and [K("POST", f"/api/direktorder/{mine['id']}/tabort", {})[0], K("POST", f"/api/direktorder/{mine['id']}/mejl", {})[0], K("GET", "/api/prislista/listor")[0], K("GET", "/api/kampanjorder/kunder")[0]] == [403] * 4
    kp.goto(B + "/direktorder"); kp.wait_for_timeout(2000); kt = kp.inner_text("body")
    chk["kundens sida: egen butik, leveransdagar som knappar (inget fritt datum), ingen rabattkolumn, ingen meny, ingen kundsök, flikar till kampanjer och orderhistorik"] = "WILLYS TESTSTAD" in kt and kp.locator("#dchips [data-day]").count() == 10 and kp.locator("#deliv").is_disabled() and kp.locator("#cal [data-cal]:not([disabled])").count() == kp.locator("#cal button.cd.del:not([disabled])").count() > 0 and "Rabatt %" not in kt and kp.locator("#psNavB").count() == 0 and kp.locator("#cq").count() == 0 and kp.locator("#oref").count() == 0 and "Logga ut" in kt and "Till appen" not in kt and "Dora" not in kt and kp.locator('a.ps-chip[href="/bestallning"]').count() == 1
    ka = kp.locator('#rows tr[data-i="0"] [data-f="article"]'); ka.fill("DA2"); kp.wait_for_timeout(700); ka.press("Enter"); kp.wait_for_timeout(500); kp.keyboard.type("3"); kp.keyboard.press("Tab"); kp.wait_for_timeout(400)
    kp.locator("#dchips [data-day]").nth(2).click(); kp.wait_for_timeout(400); kp.locator("#save").click(); kp.wait_for_timeout(2500)
    kl = db.execute("SELECT total, delivery_date, our_ref FROM do_orders WHERE customer_number='DO1' ORDER BY id DESC LIMIT 1").fetchone()
    chk["kundens sida: order läggs med vald leveransdag (3 × 99 = 297,00) och syns i listan"] = tuple(kl) == (297.0, nd[2], "B2B") and "297,00" in kp.inner_text("body") and not kerr
    kp.screenshot(path="/tmp/direktorder_kund.png", full_page=True)
    pg.goto(B + "/bestallning?kund=DO1"); pg.wait_for_timeout(1800)
    chk["Beställ kampanjer har fliken Direktorder, och länken Orderhistorik från direktordern öppnar historiken"] = pg.locator('#tabdo[href="/direktorder?kund=DO1"]').count() == 1
    pg.goto(B + "/bestallning?kund=DO1&flik=historik"); pg.wait_for_timeout(2000)
    chk["flik=historik öppnar orderhistoriken direkt"] = pg.locator("#hq").count() == 1
    kc.close()
    # emballage först på ordern, referenser förifyllda, kalender med leveransdagar (Mattias 2026-12-08)
    db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES('DA7','SRS BACK','st',40.0,1,'','{}','{}')")
    db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES('DA8','BRUN PAPPERSPÅSE','st',3.0,1,'','{}','{}')")
    db.execute("UPDATE fx_customers SET detail=?, raw=? WHERE customer_number='DO1'", (json.dumps({"Comments": "DELIVERY_DAYS=Mån, Tor\r\nEMBALLAGE=DA7"}), json.dumps({"YourReference": "Butikschefen"})))
    db.execute("UPDATE crm_sellers SET user_id=(SELECT id FROM users WHERE username='admin') WHERE name='Dora Direkt'"); db.commit()
    ME = db.execute("SELECT name FROM crm_sellers WHERE user_id=(SELECT id FROM users WHERE username='admin') AND COALESCE(active,1)=1 ORDER BY id LIMIT 1").fetchone()[0]   # i hela sviten kan en tidigare säljare redan vara kopplad
    st, be = A("GET", "/api/direktorder/underlag?kund=DO1")
    chk["emballage: kundkortets EMBALLAGE är förvalt; er referens hämtas ur kundkortet; vår referens = den inloggades säljarnamn"] = st == 200 and be["packaging"]["article"] == "DA7" and be["packaging"]["source"] == "kundkort" and be["packaging"]["price"] == 40.0 and be["your_ref"] == "Butikschefen" and be["our_ref"] == ME and be["refs"][0] == ME
    st, eo = A("POST", "/api/direktorder", {"customer": "DO1", "delivery_date": D1, "token": "do-test-emb-1", "rows": [{"article": "DA7", "qty": 2, "discount_pct": 10}, {"article": "DA1", "qty": 1}]}); eo = eo["order"]
    chk["emballage: raden sparas märkt, får ingen rabatt och räknas inte i ordervärdet (415,80 + emballage 80,00 för sig)"] = st == 201 and eo["total"] == 415.8 and eo["packaging_sum"] == 80.0 and eo["rows"][0]["article_number"] == "DA7" and eo["rows"][0]["is_packaging"] == 1 and eo["rows"][0]["discount_pct"] == 0 and A("POST", "/api/direktorder", {"customer": "DO1", "delivery_date": D1, "token": "do-test-emb-2", "rows": [{"article": "DA7", "qty": 2}]})[0] == 400
    pg.goto(B + "/direktorder?kund=DO1"); pg.wait_for_timeout(2000)
    r0 = pg.locator('#rows tr[data-i="0"]').inner_text(); first = pg.locator('#rows tr[data-i="0"] [data-f="article"]').input_value()
    chk["sidan: emballaget står först på en ny order, er referens och vår referens är ifyllda"] = first == "DA7" and "Emballage" in r0 and pg.locator("#yref").input_value() == "Butikschefen" and pg.locator("#oref").input_value() == ME and pg.locator("#rows tr").count() == 2
    ndel = pg.locator("#cal button.cd.del:not([disabled])").count(); allcd = pg.locator("#cal [data-cal]:not([disabled])").count(); target = pg.locator("#cal button.cd.del:not([disabled])").nth(3).get_attribute("data-cal"); pg.locator(f'#cal [data-cal="{target}"]').click(); pg.wait_for_timeout(400)
    chk["kalender: kundens leveransdagar är markerade (bara måndagar och torsdagar), personalen kan välja alla dagar, klick väljer datum"] = ndel >= 8 and allcd > ndel and date.fromisoformat(target).weekday() in (0, 3) and pg.locator("#deliv").input_value() == target and pg.locator(f'#cal [data-cal="{target}"].on').count() == 1
    db.execute("UPDATE fx_customers SET detail=? WHERE customer_number='DO1'", (json.dumps({"Comments": "DELIVERY_DAYS=Mån, Tor"}),)); db.commit()
    chk["emballage: saknas EMBALLAGE på kundkortet används brun papperspåse"] = A("GET", "/api/direktorder/underlag?kund=DO1")[1]["packaging"]["article"] == "DA8" and A("GET", "/api/direktorder/underlag?kund=DO1")[1]["packaging"]["source"] == "standard"
    pg.screenshot(path="/tmp/direktorder.png", full_page=True)
    c2 = b.new_context().new_page(); c2.goto(B + "/?app=1")
    chk["utloggad: inga direktorder"] = [c2.evaluate(P, [m, u, None if m == "GET" else {}])[0] for m, u in (("GET", "/api/direktorder"), ("GET", "/api/direktorder/underlag?kund=DO1"), ("POST", "/api/direktorder"))] == [401] * 3
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    clean(); b.close()
bad_ = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad_ else "FEL")
raise SystemExit(1 if bad_ else 0)
