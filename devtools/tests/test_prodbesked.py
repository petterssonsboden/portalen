"""Etapp 4: produktionsbesked (Mattias 2026-12-09) – mot testservern på port 8099 och MCP-verktyget produktionsbesked.
Besked per artikel och leveransvecka: mängd, preliminärt/bekräftat, sista dag för extra volym, hinder, vem och när; bokat, kvar och
över besked; felaktiga uppgifter nekas; säljare kan läsa men inte ändra; kopiera förra veckan; inaktuellt efter sju dagar; beskedsdagen är
en inställning och påminnelsen öppnas och stängs; säljplanen och kampanjkalkylen visar beskedet; sidan fungerar; MCP läser och ändrar inget."""
import hashlib, json, os, secrets, sqlite3, sys, tempfile
from datetime import date, datetime, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
W1 = T - timedelta(days=T.weekday()) + timedelta(weeks=1)
W2 = W1 + timedelta(weeks=1)
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for t, w in (("prod_commit", "article_number LIKE 'PB%'"), ("prod_commit_log", "article_number LIKE 'PB%'"), ("camp_rows", "article_number LIKE 'PB%'"),
             ("camp", "price_list='PBL'"), ("fx_order_rows", "doc LIKE 'PBO%'"), ("fx_orders", "doc LIKE 'PBO%'"), ("notifications", "dedup_key LIKE 'prodbesked:%'")):
    try:
        db.execute(f"DELETE FROM {t} WHERE {w}")
    except sqlite3.OperationalError:
        pass
for nr, name, unit, wgt in (("PB1", "PB TESTKORV 500G", "st", 500), ("PB2", "PB ANNAN 250G", "st", 250)):
    raw = json.dumps({"ArticleNumber": nr, "Description": name, "Weight": wgt})
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,?,50,1,?)", (nr, name, unit, raw))
db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES('PBC1','PB Butiken',1,'PBL','{}')")
cid = db.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('PB kampanj','PBL',?,?,'publicerad')", (W1.isoformat(), (W1 + timedelta(days=4)).isoformat())).lastrowid
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?,?,10)", (cid, "PB1"))
db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total) VALUES('PBO1','PBC1','PB Butiken',?,?,0,1500)", (T.isoformat(), (W1 + timedelta(days=2)).isoformat()))
db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES('PBO1','PB1','PB TESTKORV 500G',30,'st',50,1500)")
db.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total) VALUES('PBO2','PBC1','PB Butiken',?,?,1,500)", (T.isoformat(), (W1 + timedelta(days=2)).isoformat()))
db.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES('PBO2','PB1','PB TESTKORV 500G',10,'st',50,500)")   # makulerad: räknas inte
# fasta, höga id: servern cachar behörigheter per grupp- och användar-id, så ett återanvänt id från ett tidigare test får inte ge fel behörigheter
gs = 94501
db.execute("DELETE FROM perm_groups WHERE name='PB-sälj' AND id<>?", (gs,))
db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(?,'PB-sälj','[\"sale\"]',40)", (gs,))
salt = secrets.token_hex(16)
pw = f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Saljare12345', salt.encode(), 200_000).hex()}"
db.execute("DELETE FROM users WHERE username='pb_salj' AND id<>94501")
db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id) VALUES(94501,'pb_salj','PB Säljare','user',?,1,'2026-12-09',?)", (pw, gs))
db.commit()


def notif(c):
    return c.execute("SELECT status FROM notifications WHERE dedup_key=? ORDER BY id DESC LIMIT 1", (f"prodbesked:{W1.isoformat()}",)).fetchone()


with sync_playwright() as pw_:
    b = pw_.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 1400, "height": 900}); pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/prodbesked?vecka=1")
    r1 = next((r for r in d["rows"] if r["article"] == "PB1"), {}) if st == 200 else {}
    chk["nästa vecka: kampanjartikel med bokat (makulerat räknas inte) och inget besked"] = st == 200 and d["from"] == W1.isoformat() and r1.get("campaign") == "PBL −10 %" and r1.get("booked") == 30 and r1.get("commit") is None and "PB1" in d["campaign_missing"] and d["can_edit"]
    chk["beskedsdag torsdag från start"] = st == 200 and d["day"] == 3 and d["day_sv"] == "torsdag"
    V = W1.isoformat()
    bad = [A("PUT", "/api/prodbesked", x)[0] for x in (
        {"vecka": V, "artikel": "PB1", "antal": 100, "status": "kanske"},
        {"vecka": V, "artikel": "PB1", "antal": 100, "hinder": "väder"},
        {"vecka": V, "artikel": "PB1", "antal": -5},
        {"vecka": V, "artikel": "PB1", "antal": 100, "sista_dag": (W1 + timedelta(days=9)).isoformat()},
        {"vecka": V, "artikel": "FINNS-INTE", "antal": 100},
        {"vecka": "nånsin", "artikel": "PB1", "antal": 100})]
    chk["felaktig status, hinder, mängd, sista dag, artikel och vecka nekas"] = bad == [400] * 6
    st, _ = A("PUT", "/api/prodbesked", {"vecka": V, "artikel": "PB1", "antal": "100", "status": "bekraftad", "sista_dag": (W1 - timedelta(days=2)).isoformat(), "hinder": "kapacitet", "anteckning": "Rökeriet fullt fredag"})
    st2, d = A("GET", "/api/prodbesked?vecka=" + V)
    r1 = next((r for r in d["rows"] if r["article"] == "PB1"), {})
    c1 = r1.get("commit") or {}
    chk["besked sparas med status, sista dag, hinder, anteckning, vem och när"] = st == 200 and c1.get("antal") == 100 and c1.get("status") == "bekraftad" and c1.get("hinder") == "kapacitet" and c1.get("anteckning") == "Rökeriet fullt fredag" and c1.get("av") and c1.get("andrat") and not c1.get("inaktuellt")
    chk["kvar = besked − bokat (70)"] = r1.get("remaining") == 70 and r1.get("over") is False and "PB1" not in d["campaign_missing"]
    A("PUT", "/api/prodbesked", {"vecka": V, "artikel": "PB1", "antal": 20, "status": "bekraftad"})
    st, d = A("GET", "/api/prodbesked?vecka=" + V)
    r1 = next((r for r in d["rows"] if r["article"] == "PB1"), {})
    chk["bokat över beskedet markeras (kvar −10)"] = r1.get("remaining") == -10 and r1.get("over") is True
    st, lg = A("GET", "/api/prodbesked/logg?vecka=" + V)
    chk["ändringsloggen visar nytt och ändrat"] = st == 200 and len([x for x in lg["log"] if x["article_number"] == "PB1"]) == 2 and lg["log"][0]["what"].startswith("ändrat")
    st, cp = A("POST", "/api/prodbesked/kopiera", {"vecka": W2.isoformat()})
    st2, d2 = A("GET", "/api/prodbesked?vecka=" + W2.isoformat())
    r2 = next((r for r in d2["rows"] if r["article"] == "PB1"), {})
    chk["kopiera förra veckan ger preliminärt besked"] = st == 200 and cp["copied"] >= 1 and (r2.get("commit") or {}).get("status") == "preliminar" and (r2.get("commit") or {}).get("antal") == 20
    # påminnelse: beskedsdag måndag (alltid passerad) → kampanjartikel utan besked ger notis, besked stänger den
    st, s = A("PUT", "/api/prodbesked/installningar", {"dag": 0})
    A("DELETE", "/api/prodbesked", {"vecka": V, "artikel": "PB1"})
    nc = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
    n_open = notif(nc)
    A("PUT", "/api/prodbesked", {"vecka": V, "artikel": "PB1", "antal": 100, "status": "preliminar"})
    n_done = notif(nc)
    chk["beskedsdagen går att ändra; påminnelse öppnas när kampanjartikel saknar besked och stängs när det lämnas"] = st == 200 and s["day_sv"] == "måndag" and n_open and n_open[0] != "done" and n_done and n_done[0] == "done"
    A("PUT", "/api/prodbesked/installningar", {"dag": 3})
    nc.execute("UPDATE prod_commit SET updated_at=? WHERE article_number='PB1' AND week=?", ((datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d %H:%M:%S"), V)); nc.commit()
    st, d = A("GET", "/api/prodbesked?vecka=" + V)
    r1 = next((r for r in d["rows"] if r["article"] == "PB1"), {})
    chk["besked som inte ändrats på sju dagar märks inaktuellt"] = (r1.get("commit") or {}).get("inaktuellt") is True and "inaktuellt" in r1["commit"]["besked"] and "PB1" in d["campaign_missing"]
    nc.execute("UPDATE prod_commit SET updated_at=? WHERE article_number='PB1' AND week=?", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), V)); nc.commit(); nc.close()
    # kampanjkalkylen visar beskedet
    st, k = A("POST", "/api/kampanjkalkyl", {"kampanj": cid, "produktkostnad_per_enhet": 20, "normal_volym": 100})
    chk["kampanjkalkylen visar beskedet och varnar när det inte räcker till nollpunkten"] = st == 200 and k["produktionsbesked"]["finns"] and k["produktionsbesked"]["antal"] == 100 and any("räcker inte till nollpunkten" in w for w in k["varningar"]) and any(s.get("over_besked") for s in k["scenarier"])
    # sidan
    pg.goto(B + "/prodbesked?vecka=" + V); pg.wait_for_selector("#tbl table", timeout=15000)
    txt = pg.inner_text("#body")
    chk["sidan visar veckan, kampanjartikeln och beskedet"] = "PB TESTKORV" in txt and "Kampanj PBL" in txt and pg.locator("#bar select#day").count() == 1
    pg.fill("#fq", "PB2")
    pg.wait_for_timeout(200)
    has2 = pg.locator("#tbl tr", has_text="PB2").count()
    pg.fill("#fq", ""); pg.click("#add"); pg.wait_for_selector("dialog.dl[open]")
    pg.fill("dialog.dl input[name=artikel]", "PB2"); pg.fill("dialog.dl input[name=antal]", "40"); pg.select_option("dialog.dl select[name=status]", "bekraftad"); pg.select_option("dialog.dl select[name=hinder]", "ravara")
    with pg.expect_response(lambda r: r.url.endswith("/api/prodbesked") and r.request.method == "PUT", timeout=15000):
        pg.click("dialog.dl button[value=save]")
    pg.wait_for_timeout(300)
    st, d = A("GET", "/api/prodbesked?vecka=" + V)
    r2 = next((r for r in d["rows"] if r["article"] == "PB2"), {})
    chk["sökningen filtrerar (PB2 utan besked syns inte än)"] = has2 == 0
    chk["besked för annan artikel via dialogen"] = (r2.get("commit") or {}).get("antal") == 40 and r2["commit"]["hinder"] == "ravara"
    chk["menyn har Produktionsbesked och behörigheten finns"] = "/prodbesked" in open(os.path.join(SRC, "static", "ps-nav.js"), encoding="utf-8").read() and '"prod_commit"' in open(os.path.join(SRC, "server.py"), encoding="utf-8").read()
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    # säljare: läsa men inte ändra
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "pb_salj", "password": "Saljare12345"})
    s1, dd = A2("GET", "/api/prodbesked?vecka=" + V)
    s2, _ = A2("PUT", "/api/prodbesked", {"vecka": V, "artikel": "PB1", "antal": 5})
    s3, _ = A2("PUT", "/api/prodbesked/installningar", {"dag": 1})
    chk["säljare kan läsa men inte lämna besked eller ändra beskedsdag"] = s1 == 200 and dd["can_edit"] is False and s2 == 403 and s3 == 403
    b.close()
db.close()

# säljplanen och MCP på en kopia
sys.path.insert(0, SRC)
import prodbesked   # noqa: E402
tmp = tempfile.mkdtemp(prefix="pb_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close(); c.row_factory = sqlite3.Row
cm = prodbesked.commits(c)
lk = prodbesked.lookup(cm, "PB1", W1 + timedelta(days=3), "st")
lk2 = prodbesked.lookup(cm, "PB2", W2 + timedelta(days=1), "st")
chk["säljplanens uppslag: besked för leveransveckan, annars inget besked (inte noll)"] = lk["finns"] and lk["antal"] == 100 and lk["vecka"] == W1.isocalendar()[1] and lk2["besked"] == "inget besked" and not lk2["finns"]
src = open(os.path.join(SRC, "saljplan.py"), encoding="utf-8").read()
chk["säljplanen lägger beskedet på varje artikelförslag"] = 'p["produktionsbesked"] = prodbesked.lookup(' in src
c.close()
os.environ["LAGER_DB"] = DB
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
r = M.t_prod_commit({"vecka": W1.isoformat(), "bara_besked": True})
x = next((a for a in r["artiklar"] if a["artikel"] == "PB1"), {})
chk["MCP: besked, bokat, kvar och kampanj per artikel"] = x.get("besked", {}).get("antal") == 100 and x.get("bokat") == 30 and x.get("kvar_efter_bokat") == 70 and x.get("kampanj") and r["vecka"] == W1.isocalendar()[1]
r2 = M.t_prod_commit({"vecka": W1.isoformat(), "artikel": "PB2"})
chk["MCP: filter på artikel"] = [a["artikel"] for a in r2["artiklar"]] == ["PB2"]
import mcp   # noqa: E402
chk["MCP: verktyget finns i området Produktion"] = "produktionsbesked" in M.TOOLS and mcp.TOOL_AREAS.get("produktionsbesked") == "produktion" and "produktion" in mcp.AREAS
chk["MCP: databasen är oförändrad"] = before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
