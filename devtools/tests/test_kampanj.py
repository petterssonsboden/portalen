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
insikter._mark_articles = lambda c, a, b: set()
chk["saknas artikeln KORDER sägs det, inget räknas"] = kampanj.build(c, T)["has_mark"] is False
src = open(os.path.join(SRC, "kampanj.py"), encoding="utf-8").read()
chk["ingen AI, inget Fortnox-anrop, inga skrivningar"] = not any(x in src for x in ("_ai_call", "urlopen", "INSERT", "UPDATE", "DELETE"))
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
        chk["sidan går att öppna utan JS-fel"] = "Kampanjuppföljning" in txt and ("Kampanjveckor" in txt or "KORDER" in txt) and not errs
        chk["menyn finns på sidan"] = pg.locator("#psNavB").count() == 1
        if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    print("UI-test:", repr(e)[:300]); chk["sidan går att öppna"] = False
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad: print({k: w[k] for k in ("orders", "customers", "value", "kg", "by_list", "by_placer", "missing")}, w["articles"])
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
