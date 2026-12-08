"""Säljinsikternas träffsäkerhet (te-backtest del 2) – enhetstest med egen minnesdatabas och fast datum, röktest av rutten och
kortet i Säljinsikter mot testservern på port 8099 (om den körs).
Kör: python devtools/tests/test_insikter_backtest.py   Rör aldrig den riktiga databasen eller Fortnox."""
import os, sys, sqlite3, inspect
from datetime import date, timedelta
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import insikter
insikter.srv = type("S", (), {"get_setting": staticmethod(lambda k, d="": d)})   # standardregler

c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
c.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, sales_price REAL);
CREATE TABLE fx_orders(doc TEXT, customer_number TEXT, customer_name TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, rows_fetched INTEGER DEFAULT 1);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, delivered REAL, ordered REAL, price REAL, total REAL);""")
c.executemany("INSERT INTO fx_articles VALUES(?,?,?)", [("1001", "Falukorv", 10), ("1002", "Prinskorv", 10), ("1003", "Rökt korv", 10), ("1004", "Leverpastej", 10)])
TODAY = date(2026, 12, 9)
T = TODAY - timedelta(days=90)          # en mätdag: 2026-09-10, utfallet räknas t.o.m. i dag
START = T - timedelta(days=250)
n = [0]
def order(cn, d, rows):
    n[0] += 1; doc = f"O{n[0]}"
    c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date) VALUES(?,?,?,?,?)", (doc, cn, "Butik " + cn, d.isoformat(), d.isoformat()))
    c.executemany("INSERT INTO fx_order_rows VALUES(?,?,?,?,?,?,?)", [(doc, a, "", 1, 1, v, v) for a, v in rows])
def weekly(cn, lo, hi, rows):
    d = lo
    while d <= hi:
        order(cn, d, rows); d += timedelta(days=7)
# K1, K2: köper Falukorv varje vecka men slutar 60 dagar före mätdagen, fortsätter med Prinskorv → "Slutat köpa" Falukorv
for k in ("K1", "K2"):
    weekly(k, START, T - timedelta(days=60), [("1001", 300)])
    weekly(k, START, TODAY, [("1002", 2000)])
order("K2", T + timedelta(days=10), [("1001", 300)])      # K2 köpte Falukorv igen → stämde inte
# K3, K4: beställer varje vecka men slutar 60 dagar före mätdagen → "Har slutat beställa"
for k in ("K3", "K4"):
    weekly(k, START, T - timedelta(days=60), [("1003", 1000)])
order("K4", T + timedelta(days=20), [("1003", 1000)])      # K4 kom tillbaka → stämde inte
# K5, K6: 1 000 kr/vecka, sedan 200 kr/vecka de sista 90 dagarna före mätdagen → "Minskar"
for k in ("K5", "K6"):
    weekly(k, START, T - timedelta(days=91), [("1004", 1000)])
    weekly(k, T - timedelta(days=89), T, [("1004", 200)])
weekly("K5", T + timedelta(days=1), TODAY, [("1004", 200)])    # låg kvar lågt → stämde
weekly("K6", T + timedelta(days=1), TODAY, [("1004", 1000)])   # tillbaka på samma nivå → stämde inte
c.commit()

chk = {}
before = dict(insikter._cache)
bt = insikter.backtest(c, points=1, today=TODAY)
S, L = bt["summary"], bt["latest"]
chk["en mätdag 90 dagar bakåt, utfall t.o.m. i dag"] = [p["date"] for p in bt["points"]] == [T.isoformat()] and L["to"] == TODAY.isoformat()
chk["Slutat köpa: K1 och K2 flaggade, K1 stämde, K2 köpte igen"] = S["stopped"]["flagged"] == 2 and S["stopped"]["right"] == 1 and S["stopped"]["pct"] == 50 \
    and {x["customer_number"]: x["right"] for x in L["stopped"]} == {"K1": True, "K2": False} \
    and [x["next"] for x in L["stopped"] if x["customer_number"] == "K2"] == [(T + timedelta(days=10)).isoformat()]
chk["Har slutat beställa: K3 stämde, K4 kom tillbaka"] = S["lost"]["flagged"] == 2 and S["lost"]["right"] == 1 \
    and {x["customer_number"]: x["right"] for x in L["lost"]} == {"K3": True, "K4": False}
chk["Minskar: K5 låg kvar under 70 % (stämde), K6 tillbaka (stämde inte)"] = S["declining"]["flagged"] == 2 and S["declining"]["right"] == 1 \
    and {x["customer_number"]: x["right"] for x in L["declining"]} == {"K5": True, "K6": False}
chk["jämförelsegrupp: Prinskorv hos K1/K2 och Leverpastej hos K5/K6 – alla köptes igen (0 %)"] = S["stopped"]["base_n"] == 4 and S["stopped"]["base_pct"] == 0
chk["jämförelsegrupp: aktiva kunder K1, K2, K5, K6 – alla beställde igen (0 %)"] = S["lost"]["base_n"] == 4 and S["lost"]["base_pct"] == 0
chk["mätdagens analys ser inget efter mätdagen (K2:s återköp syns inte som köp före)"] = all(x["next"] is None or x["next"] > T.isoformat() for x in L["stopped"])
bt2 = insikter.backtest(c, points=3, today=TODAY)
chk["flera mätdagar: äldst först, var 30:e dag"] = [p["date"] for p in bt2["points"]] == [(T - timedelta(days=60)).isoformat(), (T - timedelta(days=30)).isoformat(), T.isoformat()]
chk["mätdag med under 180 dagars historik räknas inte"] = insikter.backtest(c, points=1, today=START + timedelta(days=200))["points"] == []
c0 = sqlite3.connect(":memory:"); c0.row_factory = sqlite3.Row
c0.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, sales_price REAL);
CREATE TABLE fx_orders(doc TEXT, customer_number TEXT, customer_name TEXT, order_date TEXT, delivery_date TEXT, cancelled INTEGER DEFAULT 0, rows_fetched INTEGER DEFAULT 1);
CREATE TABLE fx_order_rows(doc TEXT, article_number TEXT, description TEXT, delivered REAL, ordered REAL, price REAL, total REAL);""")
e0 = insikter.backtest(c0, points=2, today=TODAY)
chk["tom databas: tomt svar, inget fel"] = e0["points"] == [] and e0["summary"]["stopped"]["pct"] is None and e0["latest"] is None
chk["vanliga analysens cache rörs inte"] = insikter._cache == before
a_now = insikter.analyse(c, today=TODAY)
chk["vanliga analysen fungerar som förut (K3 har slutat beställa i dag)"] = "K3" in {x["customer_number"] for x in a_now["lost"]}
src = inspect.getsource(insikter.backtest) + inspect.getsource(insikter.api_backtest)
chk["bara läsning: ingen AI, inget Fortnox-anrop, inga skrivningar"] = not any(x in src for x in ("_ai_call", "fortnox", "urlopen", "INSERT", "UPDATE", "DELETE", "commit"))
chk["rutten kräver behörigheten sale och har beskrivning"] = ("GET", r"/api/insikter/traffsakerhet", insikter.api_backtest, "sale") in insikter.ROUTES and bool(insikter.api_backtest.__doc__)

try:
    import urllib.request
    urllib.request.urlopen("http://127.0.0.1:8099/", timeout=2)
    live = True
except Exception:
    live = False
if live:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    with sync_playwright() as pw:
        b = pw.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1")
        st, _ = pg.evaluate(P, ["GET", "/api/insikter/traffsakerhet", None])
        chk["utan inloggning: 401"] = st == 401
        pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        st, j = pg.evaluate(P, ["GET", "/api/insikter/traffsakerhet?matdagar=x", None])
        chk["ogiltigt antal mätdagar: 400"] = st == 400
        st, j = pg.evaluate(P, ["GET", "/api/insikter/traffsakerhet", None])
        chk["rutten svarar med sammanfattning"] = st == 200 and set(j["summary"]) == {"stopped", "lost", "declining"}
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(1500)
        pg.evaluate("showView('insights')"); pg.wait_for_timeout(2500)
        pg.click("[data-bt]"); pg.wait_for_timeout(3000)
        t = pg.inner_text("#inBt")
        chk["Säljinsikter: kortet Stämmer flaggorna? visar resultat eller förklarar kort historik"] = "Stämmer flaggorna?" in t and ("Jämförelse" in t or "För kort orderhistorik" in t)
        os.makedirs("/tmp/shots", exist_ok=True)
        pg.locator("#inBt").screenshot(path="/tmp/shots/insikter_traff.png")
        chk["inga skriptfel på sidan"] = not errs
        b.close()

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
