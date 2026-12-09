"""Shoppen (Mattias 2026-12-09): hela sortimentet som en webbshop, egen knapp, favoriter, kundvagn, merförsäljning och kassan via
direktordern. Testdata påhittad, servern på 8099 (admin/Admin12345). Inget skrivs till Fortnox."""
import json, os, sqlite3, sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, SRC)
B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
chk = {}; T = date.today(); D = lambda n: (T - timedelta(days=n)).isoformat()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
def clean():
    db.execute("DELETE FROM do_rows WHERE order_id IN (SELECT id FROM do_orders WHERE customer_number IN ('SH1','SH2'))"); db.execute("DELETE FROM do_orders WHERE customer_number IN ('SH1','SH2')")
    db.execute("DELETE FROM fx_order_rows WHERE doc LIKE 'SHO%'"); db.execute("DELETE FROM fx_orders WHERE doc LIKE 'SHO%'"); db.execute("DELETE FROM shop_fav WHERE customer_number IN ('SH1','SH2')")
    db.execute("DELETE FROM fx_prices WHERE price_list='SHL'"); db.execute("DELETE FROM fx_articles WHERE article_number LIKE 'SHA%'")
    db.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE customer_number IN ('SH1','SH2'))"); db.execute("DELETE FROM users WHERE customer_number IN ('SH1','SH2')")
    db.execute("DELETE FROM fx_customers WHERE customer_number IN ('SH1','SH2')"); db.commit()
clean()
for nr, nm, un, note, sp in (("SHA1", "SHOPKORV 120G KP", "st", "CATEGORY=KORV:ÖLKORV KP\nPACK_SIZE=9", None), ("SHA2", "SHOPSKINKA 140G", "st", "CATEGORY=CHARK:SKIVAT", None),
                              ("SHA3", "SHOPPÅLÄGG UTAN GRUPP", "kg", "", None), ("SHA4", "SHOPVARA UTAN PRIS", "st", "CATEGORY=KORV", None), ("SHA9", "SHOPBACK EMBALLAGE", "st", "", 5.0)):
    db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES(?,?,?,?,1,'','{}',?)", (nr, nm, un, sp, json.dumps({"Note": note})))
for a, p in (("SHA1", 24.9), ("SHA2", 19.7), ("SHA3", 149.0)):
    db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('SHL',?,0,?)", (a, p))
for cn, nm in (("SH1", "ICA SHOPSTAD"), ("SH2", "ICA ANDRA SHOPSTAD")):
    db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,detail) VALUES(?,?,'Shopstad',1,'{}','SHL',?)", (cn, nm, json.dumps({"Comments": "DELIVERY_DAYS=Mån, Tis, Ons, Tor, Fre\nEMBALLAGE=SHA9"})))
k = 0
def order(cn, d, arts):
    global k; k += 1
    db.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,total) VALUES(?,?,?,?,?,0,1)", (f"SHO{k}", cn, cn, d, d))
    for a in arts: db.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,unit,price,total) VALUES(?,?,?,1,'st',1,1)", (f"SHO{k}", a, a))
order("SH2", D(10), ["SHA1", "SHA2"]); order("SH2", D(20), ["SHA1", "SHA2"]); order("SH2", D(30), ["SHA1"])
order("SH1", D(5), ["SHA3"]); order("SH1", D(15), ["SHA3"])
db.commit()
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, s = A("GET", "/api/shoppen/sortiment?kund=SH1"); I = {x["article"]: x for x in s["items"]}
    chk["sortiment: kundens priser, grupp och undergrupp ur CATEGORY, antal i back; vara utan pris, märkningsrader och kundens emballage (EMBALLAGE på kundkortet) visas inte"] = st == 200 and I["SHA1"]["price"] == 24.9 and I["SHA1"]["group"] == "KORV" and I["SHA1"]["sub"] == "ÖLKORV" \
        and I["SHA1"]["pack"] == 9 and I["SHA2"]["group"] == "CHARK" and I["SHA3"]["group"] == "ÖVRIGT" and "SHA4" not in I and not ({"KORDER", "OORDER"} & set(I)) and I["SHA3"]["bought"] == 2 and "SHA9" not in I
    st, _ = A("POST", "/api/shoppen/favorit", {"customer": "SH1", "article": "SHA2", "on": True})
    chk["favorit: sparas per kund"] = st == 200 and {x["article"]: x for x in A("GET", "/api/shoppen/sortiment?kund=SH1")[1]["items"]}["SHA2"]["fav"] is True and {x["article"]: x for x in A("GET", "/api/shoppen/sortiment?kund=SH2")[1]["items"]}["SHA2"]["fav"] is False
    st, t = A("GET", "/api/shoppen/forslag?kund=SH1&vagn=SHA1")
    chk["merförsäljning: andra köper också (SHA2 ligger med SHA1 på 2 order), ni brukar köpa (SHA3 2 gånger), inget som redan ligger i vagnen"] = st == 200 and [x["article"] for x in t["also"]][:1] == ["SHA2"] \
        and "SHA3" in [x["article"] for x in t["usual"]] and "SHA1" not in [x["article"] for x in t["also"] + t["usual"]] and "2 gånger" in t["also"][0]["why"]
    # sidan: personal
    pg.goto(B + "/shoppen?kund=SH1"); pg.wait_for_selector("#tb tr[data-a='SHA1']")
    tx = pg.inner_text("#list")
    chk["sidan: grupper med undergrupp som rubriker och LÖSVIKT/pris/back på raderna"] = "KORV" in tx and "ÖLKORV" in tx and "CHARK" in tx and "24,90/st" in tx
    pg.click("#tb tr[data-a='SHA1'] [data-p]"); pg.click("#tb tr[data-a='SHA1'] [data-p]")
    chk["+ lägger en back i taget (2 × 9 = 18) och kundvagnen summerar"] = pg.input_value("#tb tr[data-a='SHA1'] [data-q]") == "18" and "448,20 kr" in pg.inner_text("#bar")
    pg.click("#tb tr[data-a='SHA1'] [data-m]")
    chk["− tar bort en back"] = pg.input_value("#tb tr[data-a='SHA1'] [data-q]") == "9"
    pg.click("[data-f='fav']")
    chk["filtret Favoriter visar bara hjärtmärkta"] = pg.locator("#tb tr[data-a]").count() == 1 and pg.locator("#tb tr[data-a='SHA2']").count() == 1
    pg.click("[data-f='alla']"); pg.wait_for_selector("#tb tr[data-a='SHA1']")
    pg.screenshot(path="/tmp/shoppen.png")
    pg.click("#checkout"); pg.wait_for_selector("#tips .tip", timeout=15000); pg.screenshot(path="/tmp/shoppen_vagn.png")
    tt = pg.inner_text("#tips")
    chk["kundvagnen visar merförsäljning som i en webbshop"] = "Andra köper också" in tt and "SHOPSKINKA" in tt and "Ni brukar köpa" in tt
    pg.click("#tips [data-add='SHA2']"); pg.wait_for_timeout(200)
    chk["förslaget läggs i kundvagnen med en knapp"] = "2 varor" in pg.inner_text("#bar")
    pg.click("#dgo"); pg.wait_for_selector("#rows [data-f=qty]", timeout=15000); pg.wait_for_timeout(1500)
    arts = pg.eval_on_selector_all("#rows tr [data-f=article]", "e => e.map(x => x.value)")
    chk["kassan: kundvagnen hamnar på direktordern"] = "SHA1" in arts and "SHA2" in arts
    with pg.expect_response(lambda x: x.url.endswith("/api/direktorder") and x.request.method == "POST"):
        pg.click("#save")
    pg.wait_for_timeout(600)
    rows = db.execute("SELECT r.article_number, r.qty, r.price FROM do_rows r JOIN do_orders o ON o.id=r.order_id WHERE o.customer_number='SH1' ORDER BY r.article_number").fetchall()
    chk["ordern sparas som direktorder med kundens priser (9 × 24,90 och 1 × 19,70)"] = ("SHA1", 9.0, 24.9) in rows and ("SHA2", 1.0, 19.7) in rows
    pg.goto(B + "/bestallning?kund=SH1"); pg.wait_for_timeout(2500)
    chk["knappen Shoppen finns bredvid de andra; säljarna ser Direktorder"] = pg.locator("#tabshop").count() == 1 and "Direktorder" in pg.inner_text(".ps-chips")
    # kundinloggning
    st, acc = A("POST", "/api/kampanjorder/kundkonto", {"customer": "SH1", "name": "Testkund"})
    kc = b.new_context(viewport={"width": 1300, "height": 900}); kp = kc.new_page(); kerr = []; kp.on("pageerror", lambda e: kerr.append(str(e)))
    kp.goto(B + "/kund"); K = lambda m, u, body=None: kp.evaluate(P, [m, u, body])
    K("POST", "/api/login", {"username": "SH1", "password": acc["password"]}); K("POST", "/api/me/password", {"old": acc["password"], "new": "Shoppen-korv-2026"})
    st, ks = K("GET", "/api/shoppen/sortiment?kund=SH2")
    chk["kund: ser alltid sin egen butik, oavsett adress"] = st == 200 and ks["customer"]["customer_number"] == "SH1" and ks["customer_mode"] is True
    K("POST", "/api/shoppen/favorit", {"customer": "SH2", "article": "SHA1", "on": True})
    chk["kund: favorit hamnar på den egna butiken, aldrig en annan"] = db.execute("SELECT COUNT(*) FROM shop_fav WHERE customer_number='SH2'").fetchone()[0] == 0 and db.execute("SELECT COUNT(*) FROM shop_fav WHERE customer_number='SH1' AND article_number='SHA1'").fetchone()[0] == 1
    kp.goto(B + "/shoppen"); kp.wait_for_selector("#tb tr[data-a='SHA1']")
    chk["kund: sidan fungerar utan JS-fel"] = not kerr and "Shoppen" in kp.inner_text("body")
    kt = kp.inner_text(".ps-chips")
    chk["kund: knapparna heter Manuell order (Direktorder ser bara säljarna)"] = "Manuell order" in kt and "Direktorder" not in kt
    kp.goto(B + "/direktorder"); kp.wait_for_timeout(2500)
    chk["kund: sidan för manuell order heter Manuell order"] = kp.inner_text(".ps-head h1") == "Manuell order" and "Direktorder" not in kp.inner_text(".ps-chips")
    kc.close()
    chk["personal: inga JS-fel"] = not errs
    if errs: print(errs[:3])
    b.close()
clean()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
