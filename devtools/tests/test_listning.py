"""Etapp 5: listningar och återköp (Mattias 2026-12-09) – mot testservern på port 8099, säljplanens förslag och MCP-verktyget listningar.
Första order räknas från listningsdagen och köp före listningen hålls isär; läget aktiv / sen med återköp / ingen första order räknas
ur ordrarna (makulerade räknas inte, Portalens egna ordrar räknas); bocken i Registrera säljkontakt registrerar en bekräftad listning av
den erbjudna artikeln; felaktiga uppgifter nekas; statusändring loggas; säljplanen föreslår listade artiklar först; MCP visar säljarens
egna listningar och ändrar ingenting; sidan fungerar."""
import hashlib, json, os, secrets, sqlite3, sys, tempfile, types
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
D = lambda n: (T - timedelta(days=n)).isoformat()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for t, w in (("crm_listing", "customer_number LIKE 'LN%'"), ("crm_activity", "customer_number LIKE 'LN%'"), ("fx_order_rows", "doc LIKE 'LNO%'"), ("fx_orders", "doc LIKE 'LNO%'")):
    try:
        db.execute(f"DELETE FROM {t} WHERE {w}")
    except sqlite3.OperationalError:
        pass
for nr in ("LA1", "LA2", "LA3", "LA4"):
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,'st',30,1,'{}')", (nr, nr + " TESTKORV"))
for cn, n in (("LN1", "Listbutiken"), ("LN2", "Andra butiken")):
    db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES(?,?,1,'ICA','{}')", (cn, n))
k = [0]
def order(cn, art, d, canc=0):
    k[0] += 1; doc = f"LNO{k[0]}"
    db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total) VALUES(?,?,?,?,?,?,100)", (doc, cn, cn, d, d, canc))
    db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,5,'st',20,100)", (doc, art, art))
order("LN1", "LA1", D(60))                              # före listningen
for n in (25, 15, 5):
    order("LN1", "LA1", D(n))                           # efter listningen 30 dagar sedan: första order + 2 återköp, intervall 10
order("LN1", "LA2", D(10), canc=1)                      # makulerad: räknas inte
order("LN1", "LA3", D(35))                              # en order, 35 dagar sedan: sen med återköp
salt = secrets.token_hex(16)
db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(94901,'LN-sälj','[\"sale\"]',45)")
db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES(94901,'ln_salj','LN Säljare','user',?,1,'2026-12-09',94901,'lnsalj@test.se')",
           (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Saljare12345', salt.encode(), 200_000).hex()}",))
if not db.execute("SELECT 1 FROM crm_sellers WHERE name='LN Säljare'").fetchone():
    db.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('LN Säljare',94901,'LN Säljare',1,'2026-12-09')")
db.commit()
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    res = [A("POST", "/api/listningar", x) for x in (
        {"customer_number": "LN1", "article": "LA1", "status": "listad", "listed_on": D(30)},
        {"customer_number": "LN1", "article": "LA2", "status": "listad", "listed_on": D(20)},
        {"customer_number": "LN1", "article": "LA3", "status": "listad", "listed_on": D(40), "note": "Nås på 070-123 45 67"},
        {"customer_number": "LN2", "article": "LA1", "status": "erbjuden"})]
    chk["listningar registreras"] = [r[0] for r in res] == [200] * 4
    bad = [A("POST", "/api/listningar", x)[0] for x in ({"customer_number": "LN1", "article": "LA1", "status": "kanske"}, {"customer_number": "FINNS", "article": "LA1"},
           {"customer_number": "LN1", "article": "FINNS"}, {"customer_number": "LN1", "article": "LA4", "listed_on": D(-10)})]
    chk["felaktig status, kund, artikel och framtida datum nekas"] = bad == [400] * 4
    st, d = A("GET", "/api/listningar")
    R = {(r["customer_number"], r["article_number"]): r for r in d["rows"]}
    x1, x2, x3 = R[("LN1", "LA1")], R[("LN1", "LA2")], R[("LN1", "LA3")]
    chk["första order räknas från listningsdagen, köp före hålls isär"] = x1["first_order"] == D(25) and x1["bought_before"] and x1["last_before"] == D(60)
    chk["återköp, intervall och läge aktiv (2 återköp, 10 dagar)"] = x1["reorders"] == 2 and x1["interval"] == 10 and x1["state"] == "aktiv" and x1["last_order"] == D(5)
    chk["ingen första order på 20 dagar – sen (makulerad order räknas inte)"] = x2["state"] == "forsta_sen" and x2["first_order"] is None and x2["days_since"] == 20
    chk["sen med återköp: 35 dagar sedan enda ordern (standardintervall 21)"] = x3["state"] == "sen" and x3["interval"] == 21
    chk["erbjuden listning har inget läge"] = R[("LN2", "LA1")]["state"] is None and R[("LN2", "LA1")]["status_sv"] == "Erbjuden"
    st, d2 = A("GET", "/api/listningar?status=uppfoljning")
    chk["filtret behöver uppföljning visar sena"] = {(r["customer_number"], r["article_number"]) for r in d2["rows"] if r["customer_number"].startswith("LN")} == {("LN1", "LA2"), ("LN1", "LA3")}
    st, _ = A("PUT", f"/api/listningar/{R[('LN2', 'LA1')]['id']}", {"status": "listad"})
    st2, lg = A("GET", f"/api/listningar/{R[('LN2', 'LA1')]['id']}/logg")
    st3, d3 = A("GET", "/api/listningar?kund=LN2")
    chk["statusändring sparas med datum i dag och loggas"] = st == 200 and d3["rows"][0]["listed_on"] == T.isoformat() and "Erbjuden → Bekräftad listning" in lg["log"][0]["what"]
    # säljkontaktens bock
    st, e1 = A("POST", "/api/aktiviteter", {"customer_number": "LN2", "kind": "samtal", "outcome": "order", "offered": "kampanj v.50", "listed": True})
    st2, r2 = A("POST", "/api/aktiviteter", {"customer_number": "LN2", "kind": "samtal", "outcome": "order", "offered": "LA4 Testkorv, kampanj v.50", "listed": True})
    st3, d4 = A("GET", "/api/listningar?kund=LN2")
    la4 = next((r for r in d4["rows"] if r["article_number"] == "LA4"), {})
    chk["bocken i säljkontakten registrerar listning av den erbjudna artikeln, kopplad till kontakten"] = st == 400 and st2 == 200 and la4.get("status") == "listad" and la4.get("activity_id") == r2["id"] and la4.get("listed_on") == T.isoformat()
    n_act = db.execute("SELECT COUNT(*) FROM crm_activity WHERE customer_number='LN2'").fetchone()[0]
    chk["utan artikelnummer nekas kontakten och inget sparas halvt"] = n_act == 1
    st, ac = A("GET", "/api/aktiviteter/kund/LN1")
    chk["kunddialogen visar kundens listningar"] = st == 200 and {x["article_number"] for x in ac["listings"]} == {"LA1", "LA2", "LA3"}
    # sidan
    pg.goto(B + "/listningar"); pg.wait_for_selector("#tbl table", timeout=15000)
    pg.fill("#fq", "Listbutiken"); pg.dispatch_event("#fq", "input"); pg.wait_for_timeout(300)
    txt = pg.inner_text("#tbl")
    chk["sidan visar listningar med läge, första order och köp före listningen"] = "Sen med återköp" in txt and "Ingen första order – sen" in txt and "köpte artikeln före listningen" in txt
    pg.click("#bar [data-f=uppfoljning]"); pg.wait_for_timeout(200)
    chk["sidans filter Behöver uppföljning"] = pg.locator("#tbl tr[data-id]").count() == 2
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
    pg.evaluate("""()=>{ if(!window.psAct){ const s=document.createElement('script'); s.src='/static/aktivitet.js'; document.head.appendChild(s); } }""")
    pg.wait_for_function("!!window.psAct", timeout=10000)
    pg.evaluate("()=>{ window._r = window.psAct.open({customer_number:'LN1', customer:'Listbutiken'}); }")
    pg.wait_for_selector("dialog.pa[open] [data-listed]", timeout=10000)
    chk["dialogen har bocken och visar listningarna"] = "Listningar hos kunden" in pg.inner_text("dialog.pa[open]")
    pg.click("dialog.pa [data-pax] >> nth=0")
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "ln_salj", "password": "Saljare12345"})
    chk["säljare kan läsa och registrera"] = A2("GET", "/api/listningar")[0] == 200 and A2("POST", "/api/listningar", {"customer_number": "LN2", "article": "LA3", "status": "prospekt"})[0] == 200
    b.close()
db.close()

# säljplanens förslag
sys.path.insert(0, SRC)
import saljplan   # noqa: E402
arts = {a: {"description": a + " TESTKORV", "unit": "st", "sales_price": 30} for a in ("LA1", "LA2", "LA3", "LA9")}
pricer = types.SimpleNamespace(price=lambda a, q, sp: (sp, "prislista"))
hist = {"LN1": {"LA9": {"interval": 7, "days_since": 9, "orders": 10, "last": D(9), "last_qty": 5, "unit": "st", "last_price": 30, "median_qty": 5, "name": "LA9"}}}
lst = [{"article_number": "LA2", "state": "forsta_sen", "listed_on": D(20), "days_since": 20}, {"article_number": "LA3", "state": "sen", "listed_on": D(40), "last_order": D(35), "days_since": 35, "interval": 21},
       {"article_number": "LA1", "state": "aktiv", "listed_on": D(30)}]
pp = saljplan.proposals(None, "LN1", hist, [], set(), [], pricer, {}, arts, lst)
chk["säljplanen: listning utan första order först, sedan sent återköp, före vanlig påfyllnad; aktiv listning föreslås inte"] = \
    [p["artikelnummer"] for p in pp] == ["LA2", "LA3", "LA9"] and pp[0]["typ"] == "listning" and pp[1]["typ"] == "återköp" and all(p["tillgang"] for p in pp)

# MCP
tmp = tempfile.mkdtemp(prefix="ln_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close()
c.execute("UPDATE crm_listing SET seller='LN Säljare' WHERE customer_number='LN1' AND article_number='LA3'"); c.commit(); c.close()
os.environ["LAGER_DB"] = DB
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
M._who.user = "lnsalj@test.se"
r = M.t_listings({})
mine = {(x["kundnummer"], x["artikel"]) for x in r["listningar"]}
chk["MCP: säljaren ser sina listningar, inte andras; kontaktuppgifter tas bort"] = ("LN1", "LA3") in mine and ("LN1", "LA1") not in mine and \
    "070" not in (next(x for x in r["listningar"] if x["artikel"] == "LA3")["anteckning"] or "")
try:
    M.t_listings({"saljare": "Någon Annan"}); chk["MCP: säljare kan inte se annan säljares listningar"] = False
except ValueError:
    chk["MCP: säljare kan inte se annan säljares listningar"] = True
chk["MCP: verktyget finns (område försäljning) och databasen är oförändrad"] = "listningar" in M.TOOLS and __import__("mcp").TOOL_AREAS.get("listningar") == "forsaljning" and \
    before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
