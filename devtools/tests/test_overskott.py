"""Överskott (Mattias 2026-12-09): egen ordertyp med egen knapp bredvid Beställ kampanjer, Orderhistorik och Direktorder.
Lägsta pris eller högsta rabatt som säljaren inte får gå under, kundpris när kunden beställer själv, antal som räknas ned, märkningsraden
OORDER på ordern. Testdata påhittad, servern på 8099 (admin/Admin12345). Inget skrivs till Fortnox."""
import json, os, sqlite3, sys, time
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, SRC)
B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
chk = {}; T = date.today(); VU = (T + timedelta(days=10)).isoformat()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
def clean():
    db.execute("DELETE FROM do_rows WHERE order_id IN (SELECT id FROM do_orders WHERE customer_number IN ('OV1','OV2'))"); db.execute("DELETE FROM do_orders WHERE customer_number IN ('OV1','OV2')")
    db.execute("DELETE FROM ovs_log WHERE offer_id IN (SELECT id FROM ovs_offers WHERE article_number LIKE 'OVA%')"); db.execute("DELETE FROM ovs_offers WHERE article_number LIKE 'OVA%'")
    db.execute("DELETE FROM fx_prices WHERE price_list IN ('OVL','OVX')"); db.execute("DELETE FROM fx_articles WHERE article_number LIKE 'OVA%' OR article_number='OORDER'")
    db.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE customer_number IN ('OV1','OV2'))"); db.execute("DELETE FROM users WHERE customer_number IN ('OV1','OV2')")
    db.execute("DELETE FROM fx_customers WHERE customer_number IN ('OV1','OV2')"); db.commit()
clean()
db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES('OVA1','TESTKORV ÖVERSKOTT 500G','st',90,1,'','{}','{}')")
db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES('OVA2','VANLIG TESTVARA','st',50,1,'','{}','{}')")
for pl, a, p in (("OVL", "OVA1", 100.0), ("OVX", "OVA1", 120.0), ("OVL", "OVA2", 50.0)):
    db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES(?,?,0,?)", (pl, a, p))
for cn, nm, pl in (("OV1", "ICA ÖVERSKOTTSTAD", "OVL"), ("OV2", "COOP ÖVERSKOTTSTAD", "OVX")):
    db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES(?,?,'Teststad',1,'{}',?,?)", (cn, nm, pl, json.dumps({"Comments": "DELIVERY_DAYS=Mån, Tis, Ons, Tor, Fre"})))
db.commit()

with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, M = A("GET", "/api/overskott")
    chk["märkningsartikeln OORDER som saknas i Fortnox-registret flaggas"] = st == 200 and M["mark"] == "OORDER" and M["mark_exists"] is False and "OVL" in M["price_lists"]
    oa = {"article_number": "OVA1", "qty": "10", "best_before": (T + timedelta(days=14)).isoformat(), "valid_until": VU, "floor_kind": "pris", "floor_value": "60", "cust_value": "70", "lists": "OVL", "message": "Kort datum"}
    bad = [A("POST", "/api/overskott", {**oa, **x})[0] for x in ({"cust_value": "55"}, {"floor_kind": "rabatt", "floor_value": "20", "cust_value": "25"}, {"qty": "0"}, {"article_number": "FINNS"},
           {"valid_until": (T - timedelta(days=1)).isoformat()}, {"lists": "OKAND"}, {"message": "ring 070-123 45 67"}, {"floor_kind": "rabatt", "floor_value": "100", "cust_value": "0"})]
    chk["regler: kundpris under lägsta pris, kundrabatt över högsta, antal 0, okänd artikel, passerad dag, okänd kedja, kontaktuppgift, rabatt 100 % nekas"] = bad == [400] * 8
    st, ra = A("POST", "/api/overskott", oa); A_ID = ra["id"]
    st2, rb = A("POST", "/api/overskott", {**oa, "floor_kind": "rabatt", "floor_value": "30", "cust_value": "20", "lists": "", "customers": "OV2"}); B_ID = rb["id"]
    st, k1 = A("GET", "/api/overskott/kund?kund=OV1"); st2, k2 = A("GET", "/api/overskott/kund?kund=OV2")
    o1 = {x["offer"]: x for x in k1["offers"]}; o2 = {x["offer"]: x for x in k2["offers"]}
    chk["urval: kedjan OVL ser överskott A (kundpris 70, lägst 60), inte B som bara gäller kund OV2"] = A_ID in o1 and B_ID not in o1 and o1[A_ID]["price"] == 70 and o1[A_ID]["floor"] == 60 and o1[A_ID]["left"] == 10 and o1[A_ID]["list_price"] == 100
    chk["rabattgräns räknas på kundens pris (120 kr): kundpris −20 % = 96, lägst −30 % = 84"] = B_ID in o2 and A_ID not in o2 and o2[B_ID]["price"] == 96 and o2[B_ID]["floor"] == 84
    bs = A("GET", "/api/direktorder/underlag?kund=OV1")[1]; DD = bs["next_days"][0]
    chk["direktorderns underlag har kundens överskott"] = [x["offer"] for x in bs["offers"]] == [A_ID]
    body = lambda tok, rows: {"customer": "OV1", "delivery_date": DD, "token": "ovs-test-" + tok, "rows": rows}
    bad = [A("POST", "/api/direktorder", body("b1", [{"article": "OVA1", "qty": 2, "offer": A_ID, "price": "55"}]))[0], A("POST", "/api/direktorder", body("b2", [{"article": "OVA1", "qty": 11, "offer": A_ID, "price": 65}]))[0],
           A("POST", "/api/direktorder", body("b3", [{"article": "OVA1", "qty": 1, "offer": B_ID, "price": 90}]))[0], A("POST", "/api/direktorder", body("b4", [{"article": "OVA2", "qty": 1, "offer": A_ID, "price": 65}]))[0],
           A("POST", "/api/direktorder", body("b5", [{"article": "OORDER", "qty": 1}]))[0]]
    chk["direktorder: under lägsta pris, fler än som finns, fel kund, fel artikel och OORDER som egen rad nekas"] = bad == [400] * 5
    st, r1 = A("POST", "/api/direktorder", body("ok1", [{"article": "OVA1", "qty": 4, "offer": A_ID, "price": "65"}, {"article": "OVA2", "qty": 2}])); od = r1["order"]; R = {r["article_number"]: r for r in od["rows"]}
    chk["order: säljarens pris 65 (över lägsta), märkningsraden OORDER med pris 0, ordervärdet 4×65 + 2×50 = 360"] = st == 201 and R["OVA1"]["price"] == 65 and R["OVA1"]["offer_id"] == A_ID and R["OORDER"]["price"] == 0 \
        and R["OORDER"]["description"] == "Överskottsorder" and od["total"] == 360 and od["surplus"] is True and R["OVA2"]["offer_id"] is None
    st, k1 = A("GET", "/api/overskott/kund?kund=OV1")
    chk["antalet räknas ned (10 − 4 = 6 kvar)"] = {x["offer"]: x for x in k1["offers"]}[A_ID]["left"] == 6
    chk["det går inte att sälja mer än som finns kvar (7 av 6)"] = A("POST", "/api/direktorder", body("ok2", [{"article": "OVA1", "qty": 7, "offer": A_ID, "price": 70}]))[0] == 400
    A("DELETE", f"/api/direktorder/{od['id']}")
    chk["makulerad order lämnar tillbaka antalet (10 kvar)"] = {x["offer"]: x for x in A("GET", "/api/overskott/kund?kund=OV1")[1]["offers"]}[A_ID]["left"] == 10
    st, ov = A("PUT", f"/api/overskott/{A_ID}", {"qty": "12"}); L = {x["id"]: x for x in A("GET", "/api/overskott")[1]["offers"]}
    chk["översikt: antal, sålt, kvar, order och logg"] = st == 200 and L[A_ID]["qty"] == 12 and L[A_ID]["sold"] == 0 and L[A_ID]["left"] == 12 and len(L[A_ID]["orders"]) == 1 and len(A("GET", f"/api/overskott/{A_ID}/logg")[1]["log"]) == 2
    # ---- kundinloggning
    st, acc = A("POST", "/api/kampanjorder/kundkonto", {"customer": "OV1", "name": "Testkund"})
    kc = b.new_context(viewport={"width": 1300, "height": 900}); kp = kc.new_page(); kerr = []; kp.on("pageerror", lambda e: kerr.append(str(e))); kp.on("dialog", lambda d: d.accept())
    kp.goto(B + "/kund"); K = lambda m, u, body=None: kp.evaluate(P, [m, u, body])
    K("POST", "/api/login", {"username": "OV1", "password": acc["password"]}); K("POST", "/api/me/password", {"old": acc["password"], "new": "Overskott-korv-2026"})
    st, kk = K("GET", "/api/overskott/kund?kund=OV2")
    chk["kund: ser bara sin egen butiks överskott, utan prisgränser"] = st == 200 and [x["offer"] for x in kk["offers"]] == [A_ID] and "floor" not in kk["offers"][0] and kk["offers"][0]["price"] == 70
    st, kr = K("POST", "/api/direktorder", {"delivery_date": DD, "token": "ovs-kund-1", "rows": [{"article": "OVA1", "qty": 2, "offer": A_ID, "price": 1}]})
    chk["kund: beställer till kundpriset (70) oavsett vad som skickas, med OORDER-raden"] = st == 201 and {r["article_number"]: r for r in kr["order"]["rows"]}["OVA1"]["price"] == 70 and any(r["article_number"] == "OORDER" for r in kr["order"]["rows"])
    chk["kund: når inte administrationen"] = [K("GET", "/api/overskott")[0], K("POST", "/api/overskott", oa)[0]] == [403, 403]
    kp.goto(B + "/bestallning"); kp.wait_for_timeout(2500)
    chk["kund: knappen Överskott (1) står bredvid Beställ kampanjer, Orderhistorik och Direktorder"] = kp.locator("#tabovs", has_text="Överskott (1)").count() == 1
    kp.click("#tabovs"); kp.wait_for_selector("[data-offer]", timeout=15000)
    t = kp.inner_text("body")
    chk["kund: överskottsfliken visar överskotten som kort med pris, kvar och bäst före, utan lägsta pris – ingen orderbild förrän man valt"] = "Överskott – begränsat antal" in t and "TESTKORV ÖVERSKOTT 500G" in t and "10 st kvar" in t and "70,00 kr" in t and "lägst" not in t and kp.locator("#rows").count() == 0
    chk["kund: inga JS-fel"] = not kerr
    kc.close()
    # ---- personalens sidor
    pg.goto(B + f"/direktorder?kund=OV1&flik=overskott"); pg.wait_for_selector("[data-offer]", timeout=15000)
    chk["personal: överskottsfliken visar korten med lägsta pris och ingen orderbild förrän ett överskott är valt"] = "lägsta pris 60,00 kr" in pg.inner_text("body") and pg.locator("#rows").count() == 0 and pg.inner_text(".ps-head h1") == "Överskott"
    pg.screenshot(path="/tmp/ovs_landing.png")
    pg.click(f"[data-offer='{A_ID}']"); pg.wait_for_selector("#rows [data-f=oprice]")
    pg.fill("#rows [data-f=qty]", "3"); pg.locator("#rows [data-f=qty]").dispatch_event("change"); pg.wait_for_timeout(300)
    pg.fill("#rows [data-f=oprice]", "50"); pg.locator("#rows [data-f=oprice]").dispatch_event("change"); pg.wait_for_timeout(300)
    chk["personal: pris under lägsta markeras rött"] = pg.locator("#rows [data-f=oprice].bad").count() == 1
    pg.fill("#rows [data-f=oprice]", "62"); pg.locator("#rows [data-f=oprice]").dispatch_event("change"); pg.wait_for_timeout(300)
    with pg.expect_response(lambda x: x.url.endswith("/api/direktorder") and x.request.method == "POST"):
        pg.click("#save")
    pg.wait_for_timeout(800)
    last = db.execute("SELECT r.qty, r.price FROM do_rows r JOIN do_orders o ON o.id=r.order_id WHERE o.customer_number='OV1' AND r.offer_id=? AND o.status<>'makulerad' ORDER BY r.id DESC LIMIT 1", (A_ID,)).fetchone()
    chk["personal: sparar överskottsordern med säljarens pris (3 × 62)"] = last == (3.0, 62.0)
    pg.goto(B + "/overskott"); pg.wait_for_selector("tr[data-o]")
    # som kampanjlistorna: ny rad med artikelnummer, skriv i rutorna, bocka i Aktiv
    pg.fill("#tb .add", "OVA2"); pg.locator("#tb .add").dispatch_event("change"); pg.wait_for_timeout(1500)
    nid = db.execute("SELECT id, status, qty, floor_kind FROM ovs_offers WHERE article_number='OVA2'").fetchone()
    chk["tabell: ett artikelnummer ger en rad (inte två)"] = db.execute("SELECT COUNT(*) FROM ovs_offers WHERE article_number='OVA2'").fetchone()[0] == 1
    chk["tabell: ny rad med artikelnummer blir ett utkast med förifyllda värden"] = nid is not None and nid[1] == "utkast" and nid[3] == "pris" and nid[2] >= 1
    chk["utkast syns inte för kunden"] = all(x["article"] != "OVA2" for x in A("GET", "/api/overskott/kund?kund=OV1")[1]["offers"])
    row = f"#tb tr[data-o='{nid[0]}']"
    for f, v in (("qty", "8"), ("floor_value", "30"), ("cust_value", "40")):
        with pg.expect_response(lambda x: "/api/overskott/" in x.url and x.request.method == "PUT"):
            pg.fill(f"{row} [data-f={f}]", v); pg.locator(f"{row} [data-f={f}]").dispatch_event("change")
        pg.wait_for_timeout(400)
    with pg.expect_response(lambda x: "/api/overskott/" in x.url and x.request.method == "PUT"):
        pg.locator(f"{row} [data-pl='OVL']").check()
    pg.wait_for_timeout(400)
    with pg.expect_response(lambda x: "/api/overskott/" in x.url and x.request.method == "PUT"):
        pg.locator(f"{row} [data-act]").check()
    pg.wait_for_timeout(600)
    pg.screenshot(path="/tmp/ovs_tabell.png")
    r2 = db.execute("SELECT qty, floor_value, cust_value, lists, status FROM ovs_offers WHERE id=?", (nid[0],)).fetchone()
    chk["tabell: rutorna sparas direkt (antal, gräns, kundpris, kedja, aktiv)"] = r2 == (8.0, 30.0, 40.0, "OVL", "aktiv")
    chk["aktiv rad syns för kunden med kundpriset"] = any(x["article"] == "OVA2" and x["price"] == 40 for x in A("GET", "/api/overskott/kund?kund=OV1")[1]["offers"])
    with pg.expect_response(lambda x: "/api/overskott/" in x.url and x.request.method == "PUT"):
        pg.fill(f"{row} [data-f=cust_value]", "20"); pg.locator(f"{row} [data-f=cust_value]").dispatch_event("change")
    pg.wait_for_timeout(400)
    chk["tabell: kundpris under lägsta pris nekas och markeras"] = db.execute("SELECT cust_value FROM ovs_offers WHERE id=?", (nid[0],)).fetchone()[0] == 40 and pg.locator(f"{row} [data-f=cust_value].bad").count() == 1
    pg.click(f"{row} [data-del]"); pg.wait_for_timeout(1200)
    chk["tabell: rad utan order kan tas bort"] = db.execute("SELECT COUNT(*) FROM ovs_offers WHERE id=?", (nid[0],)).fetchone()[0] == 0
    chk["rad med order kan inte tas bort"] = A("DELETE", f"/api/overskott/{A_ID}")[0] == 400
    pg.locator(f"#tb tr[data-o='{A_ID}'] [data-more]").click(); pg.wait_for_selector("#of")
    t = pg.inner_text("#of")
    chk["administration: listan och dialogen visar order på överskottet"] = "Order (3)" in t and "ICA ÖVERSKOTTSTAD" in t
    chk["personal: inga JS-fel"] = not errs
    if errs or kerr: print(errs[:3], kerr[:3])
    # behörighet: sälj läser men lägger inte upp
    tag = str(int(time.time()) % 1000000)
    g = A("POST", "/api/permgroups", {"name": "Överskottstest sälj " + tag, "perms": ["sale"]})[1]["id"]
    A("POST", "/api/users", {"username": "ovtest" + tag, "display_name": "Ov Test", "password": "Ovtest12345", "group_ids": [g]})
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "ovtest" + tag, "password": "Ovtest12345"}); A2("POST", "/api/me/password", {"old": "Ovtest12345", "new": "Ovtest123456"})
    chk["behörighet: sälj ser överskotten men lägger inte upp eller ändrar"] = A2("GET", "/api/overskott")[0] == 200 and A2("POST", "/api/overskott", oa)[0] == 403 and A2("PUT", f"/api/overskott/{A_ID}", {"qty": 1})[0] == 403
    b.close()
clean()
src = open(os.path.join(SRC, "overskott.py"), encoding="utf-8").read()
chk["fortnox: modulen innehåller inga Fortnox-anrop"] = not any(x in src for x in ("import fortnox", "api_post", "fortnox._http"))
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
