"""Koppla recepten (Fortnox → Koppla recepten, Mattias 2026-12-09) – mot testservern på port 8099.
Säljande artiklar listas med försäljning; förslag ur benämningen och från en redan kopplad artikel med samma namn; säkra förslag kopplas på
en gång; en ny koppling ersätter artikelns gamla; kg per enhet går att skriva in; koppling tas bort; fel nekas; behörighet rec_edit krävs;
kopplingen syns i receptets Fortnox-koppling och ger kostnad i kampanjkalkylen; fliken fungerar utan skriptfel."""
import hashlib, json, os, secrets, sqlite3, sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for t, w in (("r_lines", "recipe_id IN (SELECT id FROM r_recipes WHERE name LIKE 'RLtest%' OR name LIKE 'Zebrakorv%' OR name LIKE 'Gnukorv%')"), ("r_recipe_fx", "article_number LIKE 'RL%'"), ("r_recipes", "name LIKE 'RLtest%' OR name LIKE 'Zebrakorv%' OR name LIKE 'Gnukorv%'"),
             ("fx_cinvoice_rows", "doc LIKE 'RLF%'"), ("fx_cinvoices", "doc LIKE 'RLF%'")):
    db.execute(f"DELETE FROM {t} WHERE {w}")
ids = {}
for name in ("Zebrakorv 2026", "Zebrakorv 2019-04-01", "Gnukorv Rökt 2026", "RLtest dold"):
    ids[name] = db.execute("INSERT INTO r_recipes(name, active, archived, hidden, created_at, updated_at) VALUES(?,1,0,?,?,?)",
                           (name, 1 if "dold" in name else 0, "2026-12-09", "2026-12-09" if "2026" in name else "2019-04-01")).lastrowid
arts = (("RL1", "ZEBRAKORV 500 GR KP", "st", 500), ("RL2", "ZEBRAKORV 500G X 8 ST", "st", None), ("RL3", "GNUKORV RÖKT CA 400G", "st", 400),
        ("RL4", "HELT ANNAN PRODUKT 1KG", "st", 1000), ("RL5", "ZEBRAKORV 500 GR KP", "st", 500))
for nr, d, u, w in arts:
    raw = json.dumps({"ArticleNumber": nr, "Description": d, **({"Weight": w} if w else {})})
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,?,50,1,?)", (nr, d, u, raw))
db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES('RLC','RL Butiken',1,'RLL','{}')")
for i, (nr, kr) in enumerate((("RL1", 9000), ("RL2", 5000), ("RL3", 3000), ("RL4", 1000))):
    d = (T - timedelta(days=20 + i)).isoformat()
    db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, cancelled, rows_fetched) VALUES(?,?,?,?,?,?,0,1)", (f"RLF{i}", "RLC", "RL Butiken", d, kr, kr * 1.12))
    db.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, total) VALUES(?,?,?,?,?,?)", (f"RLF{i}", nr, nr, 100, kr / 100, kr))
# RL5 har samma namn som RL1 men ingen försäljning och kopplas till receptet: ger "samma benämning"-förslag till RL1? Nej – RL1 kopplas
# inte här. RL5 används för att visa att en redan kopplad artikel med samma namn ger säkert förslag.
db.execute("INSERT INTO r_recipe_fx(recipe_id, article_number, kg, kg_set) VALUES(?,?,1,0)", (ids["Gnukorv Rökt 2026"], "RL5"))
db.execute("DELETE FROM r_ingredients WHERE name='RL råvara'")
ing = db.execute("INSERT INTO r_ingredients(name, group_id, price) VALUES('RL råvara', (SELECT MIN(id) FROM r_ingredient_groups), 50)").lastrowid
db.execute("INSERT INTO r_lines(recipe_id, ingredient_id, weight) VALUES(?,?,10)", (ids["Gnukorv Rökt 2026"], ing))   # felkopplad med flit
db.commit()
cid = None
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/rec/fx-links")
    R = {r["article"]: r for r in d["rows"]} if st == 200 else {}
    chk["säljande artiklar listas med försäljning, osålda okopplade inte"] = st == 200 and R.get("RL1", {}).get("sales_kr") == 9000 and "RL4" in R and "RL5" in R and R["RL5"]["links"]
    s1 = R.get("RL1", {}).get("suggestion") or {}
    chk["förslag från redan kopplad artikel med samma benämning (RL5) – säkert"] = s1.get("recipe_id") == ids["Gnukorv Rökt 2026"] and s1.get("sure") and "RL5" in s1.get("why", "")
    A("POST", "/api/rec/fx-links", {"links": [{"article": "RL5", "recipe_id": None}]})
    st, d = A("GET", "/api/rec/fx-links"); R = {r["article"]: r for r in d["rows"]}
    s1, s2, s3 = (R["RL1"].get("suggestion") or {}), (R["RL2"].get("suggestion") or {}), (R["RL3"].get("suggestion") or {})
    chk["borttagen koppling: osåld artikel försvinner ur listan"] = "RL5" not in R
    chk["förslag ur benämningen: nyaste receptversionen väljs (Zebrakorv 2026)"] = s1.get("recipe_id") == ids["Zebrakorv 2026"] and s2.get("recipe_id") == ids["Zebrakorv 2026"] and s3.get("recipe_id") == ids["Gnukorv Rökt 2026"]
    chk["inget förslag när namnet inte liknar något recept"] = R["RL4"]["suggestion"] is None
    chk["dolda recept föreslås inte och listas bara för administratör"] = all((R[a].get("suggestion") or {}).get("recipe_id") != ids["RLtest dold"] for a in R) and any(r["id"] == ids["RLtest dold"] for r in d["recipes"])
    bad = [A("POST", "/api/rec/fx-links", x)[0] for x in ({"links": []}, {"links": [{"article": "FINNS-INTE", "recipe_id": ids["Zebrakorv 2026"]}]},
           {"links": [{"article": "RL1", "recipe_id": 99999999}]}, {"links": [{"article": "RL1", "recipe_id": ids["Zebrakorv 2026"], "kg": -1}]})]
    chk["felaktiga kopplingar nekas (400)"] = bad == [400] * 4
    # fliken
    pg.goto(B + "/?app=1"); pg.wait_for_function("()=>typeof state !== \"undefined\" && !!state.me", timeout=15000); pg.wait_for_timeout(500)
    pg.evaluate("()=>showView('fortnox')"); pg.wait_for_selector("#fxTabs [data-fx=reclink]:not(.hidden)", timeout=15000)
    pg.click("#fxTabs [data-fx=reclink]"); pg.wait_for_selector("#rlBody tr[data-a=RL1]", timeout=15000)
    nsure = pg.inner_text("#rlSure")
    chk["fliken Koppla recepten visar artiklar, förslag och knappen för säkra förslag"] = pg.locator("#rlBody tr[data-a=RL1] [data-sg]").count() == 1 and "Koppla alla säkra förslag" in nsure
    pg.click("#rlBody tr[data-a=RL3] [data-sg]"); pg.wait_for_timeout(900)
    st, d = A("GET", "/api/rec/fx-links"); R = {r["article"]: r for r in d["rows"]}
    chk["klick på förslaget kopplar (RL3 → Gnukorv Rökt 2026)"] = [l["recipe_id"] for l in R["RL3"]["links"]] == [ids["Gnukorv Rökt 2026"]]
    pg.select_option("#rlF", "all")
    inp = pg.locator("#rlBody tr[data-a=RL4] input[data-rec]")
    inp.fill(f"Zebrakorv 2019-04-01 (#{ids['Zebrakorv 2019-04-01']})"); inp.dispatch_event("change"); pg.wait_for_timeout(900)
    st, d = A("GET", "/api/rec/fx-links"); R = {r["article"]: r for r in d["rows"]}
    chk["recept väljs ur listan i fältet"] = [l["recipe_id"] for l in R["RL4"]["links"]] == [ids["Zebrakorv 2019-04-01"]]
    st, _ = A("POST", "/api/rec/fx-links", {"links": [{"article": "RL4", "recipe_id": ids["Gnukorv Rökt 2026"], "kg": 0.95}]})
    st, d = A("GET", "/api/rec/fx-links"); R = {r["article"]: r for r in d["rows"]}
    l4 = R["RL4"]["links"]
    chk["ny koppling ersätter artikelns gamla och kg per enhet sparas"] = len(l4) == 1 and l4[0]["recipe_id"] == ids["Gnukorv Rökt 2026"] and l4[0]["kg"] == 0.95 and l4[0]["kg_set"]
    chk["vikt ur Fortnox används när ingen skrivs in (RL3 0,4 kg)"] = R["RL3"]["links"][0]["kg_used"] == 0.4 and not R["RL3"]["links"][0]["kg_set"]
    pg.evaluate("()=>{window.confirm=()=>true}")
    pg.click("#fxTabs [data-fx=reclink]"); pg.wait_for_selector("#rlBody tr[data-a=RL1]", timeout=15000)   # läs om listan efter ändringen ovan
    pg.click("#rlSure"); pg.wait_for_timeout(1200)
    st, d = A("GET", "/api/rec/fx-links"); R = {r["article"]: r for r in d["rows"]}
    chk["Koppla alla säkra förslag kopplar RL1 och RL2 till Zebrakorv 2026"] = all(R[a]["links"] and R[a]["links"][0]["recipe_id"] == ids["Zebrakorv 2026"] for a in ("RL1", "RL2"))
    st, rec = A("GET", f"/api/rec/recipes/{ids['Zebrakorv 2026']}")
    fxl = (rec or {}).get("fx") or (rec or {}).get("fx_links") or (rec or {}).get("fortnox") or []
    chk["kopplingen syns på receptet"] = st == 200 and "RL1" in json.dumps(fxl)
    st, k = A("POST", "/api/kampanjkalkyl", {"artikel": "RL3", "prislista": "RLL", "rabatt_pct": 10, "normal_volym": 10})
    chk["kampanjkalkylen hittar receptet för den kopplade artikeln"] = st == 200 and (k.get("produktkostnad") or {}).get("source") == "recept"
    # Koppla lagret: lagerpris uppdateras mot receptpriset (Mattias 2026-12-09 "så att vi har rätt priser i lagret")
    db.execute("DELETE FROM items WHERE name='RL lagervara'")
    iid = db.execute("INSERT INTO items(category_id, name, unit, price, recipe_price, active) VALUES((SELECT MIN(id) FROM categories),'RL lagervara','kg',50,42.5,1)").lastrowid
    db.commit()
    pg.click("#fxTabs [data-fx=link]"); pg.wait_for_selector("#flSrc", timeout=15000)
    pg.select_option("#flSrc", "recipe"); pg.select_option("#flF", "diff"); pg.fill("#flQ", "RL lagervara"); pg.dispatch_event("#flQ", "input"); pg.wait_for_timeout(300)
    row = pg.locator(f"#flBody tr[data-it='{iid}']")
    shown = row.count() == 1 and "receptpris" in pg.inner_text("#flSP").lower() and pg.input_value("#flTgt") == "stock"
    row.locator("[data-sel]").check(); pg.click("#flApply"); pg.wait_for_timeout(1200)
    newp = db.execute("SELECT price FROM items WHERE id=?", (iid,)).fetchone()[0]
    chk["Koppla lagret: lagerpriset uppdateras till receptpriset"] = shown and abs(newp - 42.5) < 0.001
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    # behörighet
    g = 94601
    db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(?,'RL-sälj','[\"sale\"]',41)", (g,))
    salt = secrets.token_hex(16)
    db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id) VALUES(94601,'rl_salj','RL Säljare','user',?,1,'2026-12-09',?)",
               (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Saljare12345', salt.encode(), 200_000).hex()}", g))
    db.commit()
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "rl_salj", "password": "Saljare12345"})
    g2 = 94602
    db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(?,'RL-recept','[\"rec_edit\", \"rec_view\"]',42)", (g2,))
    db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id) VALUES(94602,'rl_rec','RL Recept','user',?,1,'2026-12-09',?)",
               (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Saljare12345', salt.encode(), 200_000).hex()}", g2))
    db.commit()
    p3 = b.new_context().new_page(); e3 = []; p3.on("pageerror", lambda e: e3.append(str(e)))
    p3.goto(B + "/?app=1"); A3 = lambda m, u, body=None: p3.evaluate(P, [m, u, body])
    A3("POST", "/api/login", {"username": "rl_rec", "password": "Saljare12345"})
    p3.goto(B + "/?app=1"); p3.wait_for_function("()=>typeof state !== \"undefined\" && !!state.me", timeout=15000); p3.wait_for_timeout(500)
    p3.evaluate("()=>showView('fortnox')"); p3.wait_for_selector("#rlBody tr", timeout=15000)
    vis = p3.evaluate("()=>[...document.querySelectorAll('#fxTabs button:not(.hidden)')].map(b=>b.dataset.fx)")
    chk["med bara Recept: ändra visas Fortnox-sidan med bara fliken Koppla recepten"] = vis == ["reclink"] and A3("GET", "/api/fortnox/articles")[0] == 403 and not e3
    chk["utan behörigheten Recept: ändra nekas"] = A2("GET", "/api/rec/fx-links")[0] == 403 and A2("POST", "/api/rec/fx-links", {"links": [{"article": "RL1", "recipe_id": None}]})[0] == 403
    b.close()
db.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
