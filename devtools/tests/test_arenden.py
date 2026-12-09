"""Etapp 6: reklamationer och leveransavvikelser (Mattias 2026-12-09) – mot testservern på port 8099 och MCP-verktyget arenden.
Obligatoriska fält nekas när de saknas; livsmedelssäkerhet ger notis till Kvalitet och till personen i case_food_notify; stängning kräver
åtgärd och stänger notiserna; passerat uppföljningsdatum ger påminnelse till ägaren som stängs när datumet flyttas; filter; kreditfakturor
efter ärendet visas; kunddialogen i ringlistan visar öppna ärenden; säljplanen och ringlistan får ärendet; sidan fungerar; behörighet;
MCP visar rätt ärenden, tar bort kontaktuppgifter och ändrar ingenting."""
import hashlib, os, secrets, sqlite3, sys, tempfile
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
D = lambda n: (T + timedelta(days=n)).isoformat()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for t, w in (("crm_case_log", "case_id IN (SELECT id FROM crm_case WHERE customer_number LIKE 'AR%')"), ("crm_case", "customer_number LIKE 'AR%'"),
             ("fx_cinvoices", "doc LIKE 'ARF%'"), ("notifications", "dedup_key LIKE 'case:%'")):
    try:
        db.execute(f"DELETE FROM {t} WHERE {w}")
    except sqlite3.OperationalError:
        pass
db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES('AA1','AA1 TESTKORV','st',30,1,'{}')")
for cn, n in (("AR1", "Ärendebutiken"), ("AR2", "Andra ärendebutiken")):
    db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES(?,?,1,'ICA','{}')", (cn, n))
db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, credit, cancelled, rows_fetched) VALUES('ARF1','AR1','Ärendebutiken',?,-200,-224,1,0,1)", (D(0),))
db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, credit, cancelled, rows_fetched) VALUES('ARF0','AR1','Ärendebutiken',?,-100,-112,1,0,1)", (D(-30),))
db.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('case_food_notify', 'ar_vd')")
salt = secrets.token_hex(16)
pw = lambda p: f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', p.encode(), salt.encode(), 200_000).hex()}"
for gid, name, perms in ((95001, "AR-sälj", '["sale"]'), (95002, "AR-lager", '["stock_view"]'), (95003, "AR-kvalitet", '["quality_admin"]')):
    db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(?,?,?,46)", (gid, name, perms))
for uid, un, dn, gid, mail in ((95001, "ar_salj", "AR Säljare", 95001, "arsalj@test.se"), (95002, "ar_lager", "AR Lager", 95002, None), (95003, "ar_vd", "AR VD", 95003, None)):
    db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES(?,?,?,'user',?,1,'2026-12-09',?,?)", (uid, un, dn, pw("Hemligt12345"), gid, mail))
if not db.execute("SELECT 1 FROM crm_sellers WHERE name='AR Säljare'").fetchone():
    db.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('AR Säljare',95001,'AR Säljare',1,'2026-12-09')")
db.commit()


def notif(key):
    r = db.execute("SELECT status, perm, owner, priority FROM notifications WHERE dedup_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
    return r


with sync_playwright() as pwr:
    b = pwr.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, meta = A("GET", "/api/arenden/meta")
    me = meta["me"]
    base = {"customer_number": "AR1", "kind": "reklamation", "reason": "kvalitet", "description": "Grå kant på skivorna. Ring 070-123 45 67.", "waiting_for": "kreditering",
            "owner_id": 95001, "follow_up": D(3), "article_number": "AA1", "batch": "BF 2026-12-20", "food_safety": True}
    bad = [A("POST", "/api/arenden", {**base, **x})[0] for x in ({"customer_number": "FINNS"}, {"reason": "humör"}, {"description": " "}, {"waiting_for": ""},
           {"owner_id": 999999}, {"follow_up": D(-1)}, {"follow_up": ""}, {"article_number": "FINNS"})]
    chk["saknade eller felaktiga obligatoriska fält nekas (8 fall)"] = bad == [400] * 8
    st, r1 = A("POST", "/api/arenden", base)
    cid = r1["id"]
    fq, fv = notif(f"case:food:{cid}"), notif(f"case:food:{cid}:ar_vd")
    chk["livsmedelssäkerhet: notis till Kvalitet och till VD, hög prioritet"] = st == 200 and fq and fq[0] != "done" and fq[1] == "quality_admin" and fq[3] == "high" and fv and fv[2] == "ar_vd"
    st, r2 = A("POST", "/api/arenden", {**base, "customer_number": "AR2", "kind": "avvikelse", "reason": "forsenad", "waiting_for": "besked", "food_safety": False, "owner_id": me, "article_number": "", "batch": ""})
    cid2 = r2["id"]
    chk["vanlig avvikelse ger ingen livsmedelsnotis"] = notif(f"case:food:{cid2}") is None
    st, L = A("GET", "/api/arenden?kund=AR1")
    x = L["cases"][0]
    chk["listan visar ärendet med ägare, väntar på och kreditfakturor efter ärendets datum (inte före)"] = x["owner"] == "AR Säljare" and x["waiting_sv"] == "Kreditering" and [c["doc"] for c in x["credits"]] == ["ARF1"] and x["status"] == "oppet"
    # passerad uppföljning
    st, _ = A("PUT", f"/api/arenden/{cid2}", {"follow_up": D(-2), "note": "Kunden svarar inte"})
    nd = notif(f"case:due:{cid2}")
    st2, L2 = A("GET", "/api/arenden?status=forsenade")
    chk["passerat uppföljningsdatum: påminnelse till ägaren, filtret försenade"] = st == 200 and nd and nd[0] != "done" and nd[2] == "admin" and [c["id"] for c in L2["cases"] if c["customer_number"].startswith("AR")] == [cid2]
    A("PUT", f"/api/arenden/{cid2}", {"follow_up": D(5), "status": "vantar"})
    chk["nytt uppföljningsdatum stänger påminnelsen; status väntar på kund"] = notif(f"case:due:{cid2}")[0] == "done" and A("GET", "/api/arenden?status=vantar")[1]["cases"][0]["id"] == cid2
    st, e = A("PUT", f"/api/arenden/{cid}", {"status": "atgardat"})
    chk["stängning utan åtgärd nekas"] = st == 400
    st, _ = A("PUT", f"/api/arenden/{cid}", {"status": "atgardat", "resolution": "Krediterat 200 kr, batchen kontrollerad"})
    st2, L3 = A("GET", "/api/arenden?kund=AR1")
    chk["stängning med åtgärd: stängd, och livsmedelsnotiserna stängs"] = L3["cases"][0]["status"] == "atgardat" and L3["cases"][0]["closed_at"] and notif(f"case:food:{cid}")[0] == "done" and notif(f"case:food:{cid}:ar_vd")[0] == "done"
    st, lg = A("GET", f"/api/arenden/{cid}/logg")
    chk["allt loggas"] = len(lg["log"]) == 2 and "status: Öppet → Åtgärdat" in lg["log"][0]["what"]
    st, ac = A("GET", "/api/aktiviteter/kund/AR2")
    chk["kunddialogen (ringlistan, kundsidan) visar öppna ärenden"] = st == 200 and [c["id"] for c in ac["cases"]] == [cid2]
    # sidan
    pg.goto(B + f"/arenden?kund=AR1"); pg.wait_for_selector("dialog.dl[open] #ef", timeout=15000)
    chk["sidan öppnar nytt ärende med kunden ifylld från kundkortet"] = "Ärendebutiken" in pg.input_value("#eK")
    pg.select_option("#ef [name=reason]", "hallbarhet")
    food_auto = pg.is_checked("#ef [name=food_safety]")
    pg.fill("#ef [name=description]", "Kort datum på leveransen")
    pg.select_option("#ef [name=waiting_for]", "ersattning")
    with pg.expect_response(lambda r: r.url.endswith("/api/arenden") and r.request.method == "POST", timeout=15000):
        pg.click("#ef button[value=save]")
    pg.wait_for_timeout(600)
    n_ar1 = len(A("GET", "/api/arenden?kund=AR1")[1]["cases"])
    chk["nytt ärende via sidan; orsak hållbarhet bockar i livsmedelssäkerhet"] = food_auto and n_ar1 == 2
    pg.goto(B + "/arenden"); pg.wait_for_selector("#tbl table", timeout=15000)
    chk["sidan listar öppna ärenden"] = pg.locator("#tbl tr[data-id]").count() >= 2 and "Ärendebutiken" in pg.inner_text("#tbl")
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "ar_lager", "password": "Hemligt12345"})
    chk["utan säljbehörighet nekas ärendena"] = A2("GET", "/api/arenden")[0] == 403 and A2("POST", "/api/arenden", base)[0] == 403
    p3 = b.new_context().new_page(); p3.goto(B + "/?app=1"); A3 = lambda m, u, body=None: p3.evaluate(P, [m, u, body])
    A3("POST", "/api/login", {"username": "ar_vd", "password": "Hemligt12345"})
    chk["Kvalitet kan läsa, söka kund och registrera"] = A3("GET", "/api/arenden")[0] == 200 and A3("GET", "/api/arenden/kunder?q=ärende")[0] == 200 and A3("POST", "/api/arenden", {**base, "food_safety": False})[0] == 200
    b.close()
db.close()
src = open(os.path.join(SRC, "saljplan.py"), encoding="utf-8").read() + open(os.path.join(SRC, "static", "ringlista.html"), encoding="utf-8").read()
chk["säljplanen och ringlistan får öppna ärenden (uppföljning före erbjudanden, märkning)"] = "Följ upp ärendet före nya erbjudanden" in src and "Öppet ärende" in src

tmp = tempfile.mkdtemp(prefix="ar_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close()
sys.path.insert(0, SRC)
import arenden   # noqa: E402
c.row_factory = sqlite3.Row
oc = arenden.open_by_customer(c)
chk["öppna ärenden per kund (underlag till ringlistan och säljplanen)"] = "AR2" in oc and "AR1" in oc and all(x["status"] != "atgardat" for x in oc["AR1"])
c.close()
os.environ["LAGER_DB"] = DB
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
M._who.user = "arsalj@test.se"
r = M.t_cases({"status": "alla"})
mine = {x["id"] for x in r["arenden"]}
chk["MCP: säljaren ser ärenden där hen är ägare men inte andras; kontaktuppgifter borttagna"] = cid in mine and cid2 not in mine and "070" not in next(x for x in r["arenden"] if x["id"] == cid)["beskrivning"]
chk["MCP: verktyget finns (område försäljning) och databasen är oförändrad"] = "arenden" in M.TOOLS and __import__("mcp").TOOL_AREAS.get("arenden") == "forsaljning" and before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
