"""Etapp 3: kampanjkalkyl (Mattias 2026-12-09) – mot testservern på port 8099 och MCP-verktyget kampanjkalkyl.
Påhittat recept med kända priser: produktkostnad med receptpris och lagerpris, antagandet om arbete per kg ersätter receptets
arbetsschablon, normal volym ur fakturerad försäljning (pågående vecka räknas inte), nollpunkt, varning när kampanjpriset ger förlust,
kampanj ur registret, valt recept och inskriven kostnad, sidan räknar och visar nollpunkten, kostnader bara med behörigheten Lönsamhet,
och ingenting sparas."""
import hashlib, json, os, sqlite3, sys, tempfile
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
MON = T - timedelta(days=T.weekday())
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
cat = db.execute("SELECT MIN(id) FROM categories").fetchone()[0]
grp = db.execute("SELECT MIN(id) FROM r_ingredient_groups").fetchone()[0]
for t, w in (("r_lines", "recipe_id IN (SELECT id FROM r_recipes WHERE name LIKE 'KK test%')"), ("r_recipe_fx", "article_number LIKE 'KK%'"),
             ("r_recipes", "name LIKE 'KK test%'"), ("r_ingredients", "name LIKE 'KK råvara%'"), ("items", "name LIKE 'KK råvara%'"),
             ("fx_cinvoice_rows", "doc LIKE 'KKF%'"), ("fx_cinvoices", "doc LIKE 'KKF%'"), ("fx_prices", "price_list='KKL'"), ("camp_rows", "article_number LIKE 'KK%'"),
             ("camp", "price_list='KKL'")):
    db.execute(f"DELETE FROM {t} WHERE {w}")
ia = db.execute("INSERT INTO items(category_id, name, unit, price, recipe_price, active, kg_per_unit) VALUES(?,?,?,?,?,1,1)", (cat, "KK råvara A", "kg", 50, 40)).lastrowid
ib = db.execute("INSERT INTO items(category_id, name, unit, price, active, kg_per_unit) VALUES(?,?,?,?,1,1)", (cat, "KK råvara B", "kg", 20)).lastrowid
ga = db.execute("INSERT INTO r_ingredients(name, group_id, item_id, item_factor) VALUES('KK råvara A',?,?,1)", (grp, ia)).lastrowid
gb = db.execute("INSERT INTO r_ingredients(name, group_id, item_id, item_factor) VALUES('KK råvara B',?,?,1)", (grp, ib)).lastrowid
rid = db.execute("INSERT INTO r_recipes(name, reduction, work_cost, pack_cost, casing_cost, active, archived, created_at, updated_at) VALUES('KK testkorv',0,5,1,2,1,0,'2026-12-09','2026-12-09')").lastrowid
rid2 = db.execute("INSERT INTO r_recipes(name, reduction, work_cost, pack_cost, casing_cost, active, archived, created_at, updated_at) VALUES('KK test fristående',0,0,0,0,1,0,'2026-12-09','2026-12-09')").lastrowid
for r_, g, w in ((rid, ga, 6), (rid, gb, 4), (rid2, gb, 10)):
    db.execute("INSERT INTO r_lines(recipe_id, ingredient_id, weight) VALUES(?,?,?)", (r_, g, w))
db.execute("INSERT OR REPLACE INTO r_recipe_fx(recipe_id, article_number, kg, kg_set) VALUES(?,?,0.5,1)", (rid, "KK1"))
for nr, name, w in (("KK1", "KK TESTKORV 500G", 500), ("KK2", "KK OKOPPLAD 250G", 250)):
    raw = json.dumps({"ArticleNumber": nr, "Description": name, "Weight": w})
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,'st',70,1,?)", (nr, name, raw))
    db.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES('KKL',?,0,60)", (nr,))
db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES('KKC1','KK Butiken',1,'KKL','{}')")
for i in range(1, 9):   # åtta hela veckor bakåt: 20 st i veckan
    d = (MON - timedelta(weeks=i) + timedelta(days=1)).isoformat()
    db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, cancelled, rows_fetched) VALUES(?,?,?,?,?,?,0,1)", (f"KKF{i}", "KKC1", "KK Butiken", d, 1200, 1500))
    db.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, total) VALUES(?,?,?,?,?,?)", (f"KKF{i}", "KK1", "KK TESTKORV 500G", 20, 60, 1200))
db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, cancelled, rows_fetched) VALUES('KKF0','KKC1','KK Butiken',?,6000,7500,0,1)", (MON.isoformat(),))
db.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, total) VALUES('KKF0','KK1','KK TESTKORV 500G',100,60,6000)")   # pågående vecka: räknas inte
cf = MON + timedelta(weeks=2)
cid = db.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('KK kampanj','KKL',?,?,'publicerad')", (cf.isoformat(), (cf + timedelta(days=4)).isoformat())).lastrowid
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?,?,20)", (cid, "KK1"))
db.commit()

# Förväntat: råvara per kg 0,6×40 + 0,4×20 = 32 (receptpris) eller 0,6×50 + 0,4×20 = 38 (lagerpris); + tarm 2 + förpackning 1 + arbete 26,27.
# Per st (0,5 kg): 30,635 resp. 33,635. Ordinarie 60, kampanj 48 (−20 %), normal 20 st, demo 500.
# Nollpunkt (receptpris): (20 × 29,365 + 500) / 17,365 = 62,64 st.
C_REC, C_LAG = (32 + 2 + 1 + 26.27) * 0.5, (38 + 2 + 1 + 26.27) * 0.5
BE = (20 * (60 - C_REC) + 500) / (48 - C_REC)
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, m = A("GET", "/api/kampanjkalkyl")
    chk["underlaget listar kampanjen, recepten och antagandet 26,27 kr/kg"] = st == 200 and any(x["id"] == cid for x in m["campaigns"]) and any(x["id"] == rid2 for x in m["recipes"]) and m["work_per_kg"] == 26.27
    st, d = A("POST", "/api/kampanjkalkyl", {"kampanj": cid, "demo_kr": 500})
    pc = d.get("produktkostnad", {}) if st == 200 else {}
    chk["kampanjen ger artikel, prislista, ordinarie pris och kampanjpris (−20 %)"] = st == 200 and d["artikel"] == "KK1" and d["prislista"] == "KKL" and d["ordinarie_pris"] == 60 and d["kampanjpris"] == 48
    chk["produktkostnad med receptpris: råvara + tarm + förpackning + arbete 26,27 kr/kg"] = abs(pc.get("per_enhet", 0) - round(C_REC, 2)) < 0.006 and pc["parts"]["arbete_indirekt"] == round(26.27 * 0.5, 4)
    chk["receptets arbetsschablon ersätts av antagandet (räknas en gång)"] = any("ersatt av antagandet" in n for n in pc.get("notes", []))
    chk["normal volym = snitt de åtta hela veckorna, pågående vecka räknas inte"] = st == 200 and d["normal_volym"] == 20.0
    chk["nollpunkt: volym för samma bidrag som utan kampanj"] = st == 200 and d["nollpunkt"] and abs(d["nollpunkt"]["volym"] - round(BE, 1)) < 0.06 and abs(d["nollpunkt"]["extra_kg"] - round((BE - 20) * 0.5, 1)) < 0.06
    s1 = next((s for s in d.get("scenarier", []) if s["faktor"] == 1.0), {})
    s3 = next((s for s in d.get("scenarier", []) if s["faktor"] == 3.0), {})
    chk["standardscenarier 1–3 × normal: samma volym kostar rabatten + demo, 3× (under nollpunkten) varnar"] = (s1.get("skillnad_mot_normal") == round(20 * (48 - C_REC) - 500 - 20 * (60 - C_REC))
        and s1.get("varning") and s3.get("bidrag_per_extra_kg", 1) < 0 and s3.get("varning"))
    st, dv = A("POST", "/api/kampanjkalkyl", {"kampanj": cid, "demo_kr": 500, "volymer": "40 80"})
    v80 = next((s for s in dv.get("scenarier", []) if s["volym"] == 80), {})
    chk["egna volymer: 80 st (över nollpunkten) ger positivt bidrag per extra kg utan varning"] = st == 200 and [s["volym"] for s in dv["scenarier"]] == [40, 80] and v80.get("bidrag_per_extra_kg", 0) > 0 and not v80.get("varning")
    st, dl = A("POST", "/api/kampanjkalkyl", {"kampanj": cid, "demo_kr": 500, "ravarupris": "lager"})
    chk["produktkostnad med lagerpris på råvarorna"] = st == 200 and abs(dl["produktkostnad"]["per_enhet"] - round(C_LAG, 2)) < 0.006 and any("skiljer sig" in n for n in dl["produktkostnad"]["notes"])
    st, dn = A("POST", "/api/kampanjkalkyl", {"artikel": "KK1", "prislista": "KKL", "kampanjpris": 30, "normal_volym": 20})
    chk["kampanjpris under kostnad: ingen nollpunkt och tydlig varning"] = st == 200 and dn["nollpunkt"] is None and any("förlust" in w for w in dn["varningar"]) and all(s.get("varning") for s in dn["scenarier"])
    st, dk = A("POST", "/api/kampanjkalkyl", {"artikel": "KK2", "prislista": "KKL", "rabatt_pct": 10, "normal_volym": 40})
    chk["artikel utan recept eller lagerpris: ingen kostnad hittas på"] = st == 200 and not dk.get("normalfall") and any("Ingen produktkostnad" in w for w in dk["varningar"])
    st, dr = A("POST", "/api/kampanjkalkyl", {"artikel": "KK2", "prislista": "KKL", "rabatt_pct": 10, "normal_volym": 40, "recept_id": rid2})
    chk["valt recept räknas med vikten ur Fortnox (20 kr/kg råvara + 26,27, 0,25 kg)"] = st == 200 and abs(dr["produktkostnad"]["per_enhet"] - round((20 + 26.27) * 0.25, 2)) < 0.006 and any("valt i kalkylen" in n for n in dr["produktkostnad"]["notes"])
    st, dm = A("POST", "/api/kampanjkalkyl", {"artikel": "KK2", "prislista": "KKL", "rabatt_pct": 10, "normal_volym": 40, "produktkostnad_per_enhet": 25})
    chk["inskriven produktkostnad märks och varnas"] = st == 200 and dm["produktkostnad"]["per_enhet"] == 25 and any("för hand" in w for w in dm["varningar"])
    bad = [A("POST", "/api/kampanjkalkyl", x)[0] for x in ({}, {"artikel": "FINNS-INTE", "rabatt_pct": 5}, {"artikel": "KK1", "prislista": "KKL"}, {"artikel": "KK1", "rabatt_pct": "mycket"})]
    chk["felaktiga uppgifter ger tydligt fel (400)"] = bad == [400] * 4
    # sidan
    pg.goto(B + f"/kampanjkalkyl?kampanj={cid}")
    pg.wait_for_selector("#out .be", timeout=15000)
    txt = pg.inner_text("#out")
    chk["sidan räknar kampanjen och visar nollpunkt, tabell och lagerprisjämförelse"] = "Kampanjen måste sälja" in txt and pg.locator("#out table.t tr").count() >= 6 and "lagerpris på råvarorna" in txt
    chk["menyn och kampanjsidan länkar till kalkylen"] = "Kampanjkalkyl" in open(os.path.join(SRC, "static", "ps-nav.js"), encoding="utf-8").read() and "/kampanjkalkyl" in open(os.path.join(SRC, "static", "kampanj.html"), encoding="utf-8").read()
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    b.close()
db.close()
sys.path.insert(0, SRC)
import kampanjkalk   # noqa: E402
chk["webbanropen kräver behörigheten Lönsamhet"] = all(r[3] == "profit" for r in kampanjkalk.ROUTES)

# MCP-verktyget på en kopia av testdatabasen
tmp = tempfile.mkdtemp(prefix="kk_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close()
gp = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('KK-lönsamhet','[\"profit\"]',30)").lastrowid
c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES('kk_chef','KK Chef','user','x',1,'2026-12-09',?,'kkchef@test.se')", (gp,))
gs = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('KK-sälj','[\"sale\"]',31)").lastrowid
c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES('kk_salj','KK Säljare','user','x',1,'2026-12-09',?,'kksalj@test.se')", (gs,))
c.commit(); c.close()
os.environ["LAGER_DB"] = DB
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
M._who.user = "kkchef@test.se"
r = M.t_campaign_calc({"kampanj": cid, "demo_kr": 500})
chk["MCP: kalkylen med kostnad, nollpunkt och källa för den med Lönsamhet"] = abs(r["produktkostnad"]["per_enhet"] - round(C_REC, 2)) < 0.006 and r["nollpunkt"] and "kalla" in r
M._who.user = "kksalj@test.se"
r2 = M.t_campaign_calc({"kampanj": cid, "demo_kr": 500})
chk["MCP: säljare utan Lönsamhet ser pris och volym men ingen kostnad"] = r2.get("kostnad_dold") and "produktkostnad" not in r2 and "normalfall" not in r2 and r2["kampanjpris"] == 48 and r2["scenarier"]
M._who.user = ""
r3 = M.t_campaign_calc({"kampanj": cid})
chk["MCP: nyckelanslutning utan person ser ingen kostnad"] = r3.get("kostnad_dold") is True
chk["MCP: verktyget finns i tjänsten och i Portalens lista (område kampanjer)"] = "kampanjkalkyl" in M.TOOLS and __import__("mcp").TOOL_AREAS.get("kampanjkalkyl") == "kampanjer"
chk["MCP: databasen är oförändrad"] = before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
