"""Etapp 7a/7b: marknadsplan, tester och godkänd produkttext (Mattias 2026-12-09) – mot testservern på port 8099 och MCP-verktyget marknadsplan.
Aktiviteter läggs in med validering; kampanjer ur registret syns i kalendern; uppföljning räknar försäljning under perioden mot lika
lång period före, filtrerat på artikel, kedja och län, nya listningar och kostnad per extra kg; ändringar loggas; behörighet (sälj
läser, Marknadsplan ändrar); sidan fungerar; MCP visar planen med utfall, tar bort kontaktuppgifter och ändrar ingenting."""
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
for t, w in (("mkt_log", "activity_id IN (SELECT id FROM mkt_activity WHERE title LIKE 'MK %')"), ("mkt_activity", "title LIKE 'MK %'"), ("crm_listing", "customer_number LIKE 'MK%'"),
             ("mkt_test", "title LIKE 'MK %'"), ("mkt_text_log", "article_number LIKE 'MK%'"), ("mkt_text", "article_number LIKE 'MK%'"), ("fx_order_rows", "doc LIKE 'MKO%'"), ("fx_orders", "doc LIKE 'MKO%'"), ("camp_rows", "camp_id IN (SELECT id FROM camp WHERE name LIKE 'MK %')"), ("camp", "name LIKE 'MK %'")):
    try:
        db.execute(f"DELETE FROM {t} WHERE {w}")
    except sqlite3.OperationalError:
        pass
for nr in ("MK1", "MK2"):
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,'kg',100,1,'{}')", (nr, nr + " TESTKORV"))
for cn, n, pl, z in (("MKA", "Marknadsbutiken Boden", "MKKEDJA", "96133"), ("MKB", "Marknadsbutiken Umeå", "MKKEDJA", "90326"), ("MKC", "Annan kedja Boden", "MKANNAN", "96133")):
    db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, zip, raw) VALUES(?,?,1,?,?,'{}')", (cn, n, pl, z))
k = 0
def order(cn, art, d, kg):
    global k
    k += 1
    doc = f"MKO{k}"
    db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total) VALUES(?,?,?,?,?,0,?)", (doc, cn, cn, d, d, kg * 100))
    db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,?,'kg',100,?)", (doc, art, art, kg, kg * 100))
# aktivitetsperiod D(-7)..D(-1) (7 dagar), jämförelse D(-14)..D(-8)
order("MKA", "MK1", D(-12), 10); order("MKA", "MK1", D(-5), 30)     # Norrbotten, kedjan: 10 -> 30 kg
order("MKB", "MK1", D(-5), 50)                                       # Västerbotten: ska inte räknas när länet är Norrbotten
order("MKC", "MK1", D(-5), 70)                                       # annan kedja: ska inte räknas
order("MKA", "MK2", D(-5), 90)
order("MKC", "MK1", D(-12), 50)                                      # jämförelsebutik i testet: 50 -> 70 kg (+40 %)                                       # annan artikel: ska inte räknas
db.execute("INSERT INTO crm_listing(customer_number, article_number, status, listed_on, created_at) VALUES('MKA','MK1','listad',?,?)", (D(-4), D(-4)))
cid = db.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('MK Vecka', 'MKKEDJA', ?, ?, 'publicerad')", (D(14), D(20))).lastrowid
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?, 'MK2', 3)", (cid,))
salt = secrets.token_hex(16)
pw = lambda p: f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', p.encode(), salt.encode(), 200_000).hex()}"
for gid, name, perms in ((95101, "MK-sälj", '["sale"]'), (95102, "MK-lager", '["stock_view"]'), (95103, "MK-marknad", '["mkt_plan"]')):
    db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(?,?,?,47)", (gid, name, perms))
for uid, un, dn, gid, mail in ((95101, "mk_salj", "MK Säljare", 95101, "mksalj@test.se"), (95102, "mk_lager", "MK Lager", 95102, None), (95103, "mk_mark", "MK Marknad", 95103, None)):
    db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES(?,?,?,'user',?,1,'2026-12-09',?,?)", (uid, un, dn, pw("Hemligt12345"), gid, mail))
db.commit()

with sync_playwright() as pwr:
    b = pwr.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, meta = A("GET", "/api/marknad/meta")
    chk["meta: typer, kanaler (butik, sociala medier, nyhetsbrev, B2B-portalen, annat), län och kedjor"] = st == 200 and list(meta["channels"]) == ["butik", "sociala", "nyhetsbrev", "b2b", "annat"] \
        and "demo" in meta["kinds"] and "Norrbotten" in meta["counties"] and "MKKEDJA" in meta["price_lists"] and meta["can_edit"]
    base = {"kind": "demo", "title": "MK Demo Boden", "date_from": D(-7), "date_to": D(-1), "articles": "MK1", "price_list": "MKKEDJA", "county": "Norrbotten",
            "channel": "butik", "owner_id": 95101, "cost": "2 000", "status": "genomford", "note": "Ring 070-123 45 67"}
    bad = [A("POST", "/api/marknad", {**base, **x})[0] for x in ({"kind": "fest"}, {"title": " "}, {"date_to": D(-30)}, {"articles": "FINNS"}, {"channel": "tv"},
           {"county": "Mars"}, {"cost": "-5"}, {"owner_id": 999999})]
    chk["felaktiga fält nekas (8 fall)"] = bad == [400] * 8
    st, r = A("POST", "/api/marknad", base)
    aid = r["id"]
    st2, r2 = A("POST", "/api/marknad", {**base, "title": "MK Lansering", "kind": "lansering", "date_from": D(30), "date_to": D(40), "cost": "", "status": "planerad"})
    st, L = A("GET", f"/api/marknad?fran={D(-10)}&till={D(45)}")
    mine = [x for x in L["items"] if x["title"].startswith("MK")]
    chk["kalendern visar egna aktiviteter och publicerade kampanjer ur registret, sorterat på datum"] = st == 200 and [x["source"] for x in mine] == ["aktivitet", "kampanj", "aktivitet"] \
        and mine[1]["title"] == "MK Vecka – MKKEDJA" and mine[1]["article_list"][0]["name"] == "MK2 TESTKORV" and mine[0]["owner"] == "MK Säljare" and mine[0]["cost"] == 2000
    st, o = A("GET", f"/api/marknad/{aid}/utfall")
    chk["uppföljning: bara artikeln i kedjan och länet, perioden mot lika lång period före (30 mot 10 kg)"] = st == 200 and o["kg"] == 30 and o["jmf_kg"] == 10 and o["forandring_kg"] == 20 \
        and o["kr"] == 3000 and o["jmf_kr"] == 1000 and o["jamforelse"] == f"{D(-14)}–{D(-8)}"
    chk["uppföljning: nya listningar och kostnad per extra kg (2000 / 20 = 100)"] = o["nya_listningar"] == 1 and o["kostnad_per_extra_kg"] == 100
    st, o2 = A("GET", f"/api/marknad/{r2['id']}/utfall")
    chk["aktivitet som inte börjat räknas inte"] = o2.get("status") == "inte påbörjad"
    st, ok = A("GET", f"/api/marknad/k{cid}/utfall")
    chk["kampanj ur registret kan följas upp"] = st == 200 and ok.get("status") == "inte påbörjad"
    st, _ = A("PUT", f"/api/marknad/{aid}", {"county": "", "cost": 4000})
    st, o3 = A("GET", f"/api/marknad/{aid}/utfall")
    chk["utan län räknas hela kedjan (30+50 mot 10 kg)"] = o3["kg"] == 80 and o3["kostnad_per_extra_kg"] == 57.14
    st, lg = A("GET", f"/api/marknad/{aid}/logg")
    chk["ändringar loggas med vem och vad"] = len(lg["log"]) == 2 and "county: Norrbotten → " in lg["log"][0]["what"] and lg["log"][0]["who"]
    # ---- 7b: tester
    tb = {"title": "MK Demotest", "hypothesis": "Demo ökar MK1 i Boden", "articles": "MK1", "date_from": D(-7), "date_to": D(-1), "test_customers": "MKA", "control_customers": "MKC", "owner_id": 95101}
    bad = [A("POST", "/api/marknad/tester", {**tb, **x})[0] for x in ({"hypothesis": ""}, {"control_customers": ""}, {"control_customers": "MKA"}, {"articles": "", "product_group": ""},
           {"test_customers": "FINNS"}, {"status": "avslutad"})]
    chk["test: hypotes, butiker (inte samma i båda), urval nekas när de saknas; avslut kräver slutsats"] = bad == [400] * 6
    st, rt = A("POST", "/api/marknad/tester", tb)
    tid = rt["id"]
    st, tr = A("GET", f"/api/marknad/tester/{tid}/resultat")
    chk["testresultat: testbutik 10→30 kg (+200 %), jämförelse 50→70 kg (+40 %), effekt 160 procentenheter, extra 16 kg"] = st == 200 and tr["matt"] == "kg" \
        and tr["test"]["forandring_pct"] == 200 and tr["jamforelsegrupp"]["forandring_pct"] == 40 and tr["effekt_procentenheter"] == 160 and tr["extra"] == 16 \
        and any("Färre än tre" in w for w in tr["varningar"]) and [b["kund"] for b in tr["butiker"]] == ["MKA", "MKC"]
    st, _ = A("PUT", f"/api/marknad/tester/{tid}", {"status": "avslutad", "conclusion": "Demo gav tydlig ökning"})
    st2, tl = A("GET", "/api/marknad/tester")
    chk["test kan avslutas med slutsats och listas"] = st == 200 and next(x for x in tl["tests"] if x["id"] == tid)["status"] == "avslutad"
    # ---- 7b: produkttexter
    st0, _ = A("PUT", "/api/marknad/texter/MK1", {"text": "Ring 070-123 45 67"})
    st1, _ = A("PUT", "/api/marknad/texter/MK1", {"text": ""})
    st2, x1 = A("PUT", "/api/marknad/texter/MK1", {"text": "Lövträrökt korv från Boden.", "facts": "Svenskt kött"})
    st3, x2 = A("PUT", "/api/marknad/texter/MK1", {"approve": True})
    st4, x3 = A("PUT", "/api/marknad/texter/MK2", {"text": "Utkast utan godkännande"})
    chk["produkttext: kontaktuppgifter och tom text nekas; utkast och godkännande"] = (st0, st1) == (400, 400) and x1["status"] == "utkast" and x2["status"] == "godkand" and x3["status"] == "utkast"
    st, tx = A("GET", "/api/marknad/texter")
    t1 = next(x for x in tx["texts"] if x["article_number"] == "MK1")
    chk["godkänd text visar vem och när"] = t1["approved_by"] and t1["approved_at"] and t1["name"] == "MK1 TESTKORV"
    # sidan
    pg.goto(B + "/marknad"); pg.wait_for_selector(".it")
    chk["sidan visar veckor med aktiviteter och kampanjen"] = pg.locator(".it", has_text="MK Demo Boden").count() >= 1 and pg.locator(".it", has_text="MK Vecka").count() >= 1
    pg.locator(".it", has_text="MK Demo Boden").first.click(); pg.wait_for_selector("#res b", timeout=20000)
    chk["dialogen visar uppföljningen"] = "kr per extra kg" in pg.inner_text("#res")
    pg.fill("#ef [name=title]", "MK Demo Boden ändrad")
    with pg.expect_response(lambda x: "/api/marknad/" in x.url and x.request.method == "PUT"):
        pg.click("#ef button[value=save]")
    pg.wait_for_selector(".it:has-text('MK Demo Boden ändrad')")
    chk["ändra i dialogen sparar"] = db.execute("SELECT title FROM mkt_activity WHERE id=?", (aid,)).fetchone()[0] == "MK Demo Boden ändrad"
    pg.click("#tabs [data-v=test]"); pg.wait_for_selector("#vtest tr[data-t]")
    pg.locator("#vtest tr", has_text="MK Demotest").click(); pg.wait_for_selector("#tres b", timeout=20000)
    chk["sidan: fliken Tester visar resultatet per butik"] = all(w in pg.inner_text("#tres") for w in ("procentenheter", "Marknadsbutiken Boden", "Annan kedja Boden"))
    pg.click("#tf button[value=cancel]")
    pg.click("#tabs [data-v=text]"); pg.wait_for_selector("#vtext tr[data-a]")
    pg.locator("#vtext tr[data-a=MK1]").click(); pg.wait_for_selector("#xf")
    pg.fill("#xf [name=text]", "Lövträrökt korv från Boden. Ny formulering.")
    with pg.expect_response(lambda x: "/api/marknad/texter/" in x.url and x.request.method == "PUT"):
        pg.click("#xf button[value=save]")
    chk["sidan: ändrad text i fliken Produkttexter blir utkast igen"] = db.execute("SELECT status FROM mkt_text WHERE article_number='MK1'").fetchone()[0] == "utkast"
    pg.wait_for_selector("#vtext tr[data-a=MK1]"); pg.locator("#vtext tr[data-a=MK1]").click(); pg.wait_for_selector("#xf")
    with pg.expect_response(lambda x: "/api/marknad/texter/" in x.url and x.request.method == "PUT"):
        pg.click("#xf button[value=approve]")
    chk["sidan: Spara och godkänn"] = db.execute("SELECT status FROM mkt_text WHERE article_number='MK1'").fetchone()[0] == "godkand"
    chk["inga JavaScript-fel"] = not errs
    # behörighet
    res = {}
    for un in ("mk_salj", "mk_lager", "mk_mark"):
        cx = b.new_context(); p2 = cx.new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
        A2("POST", "/api/login", {"username": un, "password": "Hemligt12345"})
        res[un] = (A2("GET", "/api/marknad")[0], A2("POST", "/api/marknad", {**base, "title": "MK " + un})[0], A2("GET", "/api/marknad/meta")[1].get("can_edit") if un != "mk_lager" else None,
                   A2("PUT", "/api/marknad/texter/MK2", {"text": "x", "approve": un != "mk_mark"})[0], A2("GET", "/api/marknad/tester")[0])
        cx.close()
    chk["behörighet: sälj läser men ändrar inte, lager når inte, Marknadsplan ändrar"] = res["mk_salj"][:2] == (200, 403) and res["mk_salj"][2] is False \
        and res["mk_lager"][:2] == (403, 403) and res["mk_mark"][:2] == (200, 200) and res["mk_mark"][2] is True \
        and res["mk_salj"][3:] == (403, 200) and res["mk_lager"][4] == 403
    b.close()

src = open(os.path.join(SRC, "server.py")).read() + open(os.path.join(SRC, "static", "ps-nav.js")).read()
chk["behörigheten Marknadsplan och menyval finns"] = '"mkt_plan"' in src and '"/marknad"' in src

tmp = tempfile.mkdtemp(prefix="mk_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close(); c.close()
sys.path.insert(0, SRC)
os.environ["LAGER_DB"] = DB
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
M._who.user = "mksalj@test.se"
r = M.t_marketing({"fran": D(-10), "till": D(45)})
x = next((y for y in r["aktiviteter"] if y["rubrik"] == "MK Demo Boden ändrad"), None)
chk["MCP: planen med utfall, kampanjen och regler; kontaktuppgifter borttagna"] = x is not None and x["utfall"]["kg"] == 80 and "070" not in (x["anteckning"] or "") \
    and any(y["rubrik"] == "MK Vecka – MKKEDJA" for y in r["aktiviteter"]) and any("publicerar ingenting" in s for s in r["regler"])
mt = next((y for y in r["tester"] if y.get("rubrik") == "MK Demotest"), {})
chk["MCP: testet med hypotes, butiker, resultat och slutsats"] = mt.get("resultat", {}).get("effekt_procentenheter") == 160 and mt.get("slutsats") == "Demo gav tydlig ökning" and mt.get("testbutiker") == ["Marknadsbutiken Boden"]
tx = {y["artikel"]: y for y in r["godkanda_produkttexter"]}
chk["MCP: bara godkända produkttexter (MK1 godkänd, MK2 utkast syns inte)"] = "MK1" in tx and "MK2" not in tx and tx["MK1"]["sakuppgifter"] == "Svenskt kött"
chk["MCP: verktyget finns (område kampanjer) och databasen är oförändrad"] = "marknadsplan" in M.TOOLS and __import__("mcp").TOOL_AREAS.get("marknadsplan") == "kampanjer" \
    and before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
