"""Lösvikt/paketerat per artikel och prislistebockar på kampanjraden (Mattias 2026-12-09) – mot testservern på port 8099.
Listan: val för hand går före TYP= i Fortnox, som går före regeln; valet visas i kampanjlistan; att ta bort valet ger regeln igen;
anteckningen som ska föras över till Fortnox visas; inget skrivs till Fortnox. Bockarna: artikeln läggs i en annan prislistas kampanj samma
vecka med samma villkor och förslag brutto räknat mot den prislistans pris; bocken tas bort; pris saknas nekas; fliken och bockarna fungerar."""
import hashlib, json, os, secrets, sqlite3, sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
MON = T - timedelta(days=T.weekday()) + timedelta(weeks=5)
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for t, w in (("camp_rows", "article_number LIKE 'AK%'"), ("camp", "price_list IN ('AKA','AKB','AKC')"), ("fx_prices", "price_list IN ('AKA','AKB','AKC')"),
             ("art_kind", "article_number LIKE 'AK%'"), ("fx_cinvoice_rows", "doc LIKE 'AKF%'"), ("fx_cinvoices", "doc LIKE 'AKF%'"), ("fx_customers", "customer_number LIKE 'AKC%'")):
    try:
        db.execute(f"DELETE FROM {t} WHERE {w}")
    except sqlite3.OperationalError:
        pass
arts = (("AK1", "AK RÖKT SIDFLÄSK CA 400 GR KP", "kg", ""), ("AK2", "AK RÖKT SKINKA SKIVAD CA 500G", "kg", ""), ("AK3", "AK FALUKORV 800G", "st", "TYP=LÖSVIKT\nPACK_SIZE=10"))
for nr, d, u, note in arts:
    raw = json.dumps({"ArticleNumber": nr, "Description": d, "Note": note})
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw, detail) VALUES(?,?,?,50,1,?,?)", (nr, d, u, raw, raw))
for pl, p in (("AKA", 40), ("AKB", 60)):
    for nr, *_ in arts:
        db.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES(?,?,0,?)", (pl, nr, p))
for i, pl in enumerate(("AKA", "AKA", "AKA", "AKB", "AKB", "AKB", "AKC", "AKC", "AKC")):
    db.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES(?,?,1,?,'{}')", (f"AKC{i}", f"AK kund {i}", pl))
for i, (nr, kr) in enumerate((("AK1", 900), ("AK2", 800), ("AK3", 700))):
    db.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, net, total, cancelled, rows_fetched) VALUES(?,?,?,?,?,?,0,1)", (f"AKF{i}", "AKC0", "AK", (T - timedelta(days=10)).isoformat(), kr, kr))
    db.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, total) VALUES(?,?,?,?,?,?)", (f"AKF{i}", nr, nr, 10, kr / 10, kr))
salt = secrets.token_hex(16)
db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(94801,'AK-sälj','[\"sale\"]',44)")
db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id) VALUES(94801,'ak_salj','AK Sälj','user',?,1,'2026-12-09',94801)",
           (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Saljare12345', salt.encode(), 200_000).hex()}",))
db.commit()
fx_before = db.execute("SELECT raw, detail FROM fx_articles WHERE article_number LIKE 'AK%' ORDER BY article_number").fetchall()
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1500, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/artikeltyp")
    R = {r["article"]: r for r in d["rows"]} if st == 200 else {}
    chk["listan: regeln (KP → paketerat, 500 g → paketerat) och TYP=LÖSVIKT i Fortnox går före regeln (800 g)"] = (R.get("AK1", {}).get("kind") == "kp" and R.get("AK2", {}).get("kind") == "kp"
        and R.get("AK3", {}).get("kind") == "lv" and R["AK3"]["fortnox"] == "lv" and R["AK3"]["rule"] == "kp")
    st, _ = A("PUT", "/api/artikeltyp", {"items": [{"article": "AK2", "kind": "lv"}, {"article": "AK3", "kind": "kp"}]})
    st2, d = A("GET", "/api/artikeltyp"); R = {r["article"]: r for r in d["rows"]}
    chk["val för hand går före Fortnox och regeln; anteckningen som ska föras över visas"] = (st == 200 and R["AK2"]["kind"] == "lv" and R["AK2"]["own"] == "lv" and R["AK2"]["note"] == "TYP=LÖSVIKT"
        and R["AK2"]["note_missing"] and R["AK3"]["kind"] == "kp" and R["AK3"]["note"] == "TYP=PAKETERAT" and R["AK2"]["by"])
    bad = [A("PUT", "/api/artikeltyp", x)[0] for x in ({"items": []}, {"items": [{"article": "AK1", "kind": "x"}]}, {"items": [{"article": "FINNS-INTE", "kind": "lv"}]})]
    chk["felaktiga val nekas (400)"] = bad == [400] * 3
    # kampanjraden visar valet
    st, r1 = A("PUT", "/api/kampanjer/rad", {"lista": "AKA", "monday": MON.isoformat(), "article": "AK2", "discount_pct": 10, "min_order": 6, "per_back": 6, "message": "Testtext"})
    chk["kampanjlistan visar valet från listan (AK2 lösvikt)"] = st == 200 and r1["row"]["deli"] is True and r1["row"]["lists"] == ["AKA"]
    A("PUT", "/api/artikeltyp", {"items": [{"article": "AK2", "kind": None}]})
    st, r1b = A("PUT", "/api/kampanjer/rad", {"lista": "AKA", "monday": MON.isoformat(), "article": "AK2", "message": "Testtext"})
    chk["borttaget val: regeln gäller igen (paketerat)"] = st == 200 and r1b["row"]["deli"] is False
    # prislistebockar
    st, v = A("GET", f"/api/kampanjer/veckor?lista=AKA&fran={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}&till={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}")
    chk["bockarna: prislistor med minst tre aktiva kunder visas"] = st == 200 and {"AKA", "AKB", "AKC"} <= set(v["row_lists"]) and v["weeks"][0]["rows"][0]["lists"] == ["AKA"]
    st, _ = A("PUT", "/api/kampanjer/rad/prislista", {"lista": "AKA", "monday": MON.isoformat(), "article": "AK2", "prislista": "AKB", "on": True})
    st2, vb = A("GET", f"/api/kampanjer/veckor?lista=AKB&fran={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}&till={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}")
    rb = (vb["weeks"][0]["rows"] or [{}])[0]
    chk["bock: samma artikel och villkor läggs i den andra prislistan samma vecka, brutto räknat mot dess pris"] = (st == 200 and rb.get("article") == "AK2" and rb.get("discount_pct") == 10 and rb.get("min_order") == 6
        and rb.get("message") == "Testtext" and rb.get("rec_price") == round(60 * 0.9 / 0.78 * 1.12) and sorted(rb.get("lists", [])) == ["AKA", "AKB"])
    db.execute("DELETE FROM fx_prices WHERE price_list='AKC' AND article_number='AK2'"); db.commit()
    st, e = A("PUT", "/api/kampanjer/rad/prislista", {"lista": "AKA", "monday": MON.isoformat(), "article": "AK2", "prislista": "AKC", "on": True})
    chk["prislista utan pris för artikeln nekas"] = st == 400 and "pris" in e["error"]
    # sidan: bocka ur AKB
    pg.goto(B + "/kampanj"); pg.wait_for_timeout(1500); pg.click("[data-tab=reg]"); pg.wait_for_timeout(1200)
    pg.select_option("#fLista", "AKA"); pg.wait_for_timeout(900)
    W = f"{MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}"
    pg.fill("#fFran", W); pg.press("#fFran", "Tab"); pg.wait_for_timeout(900); pg.fill("#fTill", W); pg.press("#fTill", "Tab"); pg.wait_for_timeout(1200)
    cb = pg.locator(f'.wk[data-m="{MON.isoformat()}"] tr[data-a="AK2"] input[data-pl="AKB"]')
    shown = cb.count() == 1 and cb.is_checked() and pg.locator(f'.wk[data-m="{MON.isoformat()}"] tr[data-a="AK2"] input[data-pl="AKA"]').is_disabled()
    cb.uncheck(); pg.wait_for_timeout(900)
    _, vb2 = A("GET", f"/api/kampanjer/veckor?lista=AKB&fran={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}&till={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}")
    chk["sidan: bockarna syns på raden, och att bocka ur tar bort artikeln från den prislistan"] = shown and vb2["weeks"][0]["rows"] == []
    # fliken
    pg.goto(B + "/?app=1"); pg.wait_for_function("()=>typeof state !== \"undefined\" && !!state.me", timeout=15000); pg.wait_for_timeout(400)
    pg.evaluate("()=>showView('fortnox')"); pg.wait_for_selector("#fxTabs [data-fx=artkind]:not(.hidden)", timeout=15000)
    pg.click("#fxTabs [data-fx=artkind]"); pg.wait_for_selector("#akBody tr[data-a=AK1]", timeout=15000)
    pg.select_option("#akBody tr[data-a=AK1] select[data-k]", "lv"); pg.wait_for_timeout(900)
    st, d = A("GET", "/api/artikeltyp"); R = {r["article"]: r for r in d["rows"]}
    chk["fliken Lösvikt/paketerat: valet sparas från listan"] = R["AK1"]["own"] == "lv"
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "ak_salj", "password": "Saljare12345"})
    chk["utan behörighet: listan och bockarna nekas"] = A2("PUT", "/api/artikeltyp", {"items": [{"article": "AK1", "kind": "kp"}]})[0] == 403 and \
        A2("PUT", "/api/kampanjer/rad/prislista", {"lista": "AKA", "monday": MON.isoformat(), "article": "AK2", "prislista": "AKB", "on": True})[0] == 403
    b.close()
chk["inget skrivs till Fortnox-artiklarna"] = fx_before == db.execute("SELECT raw, detail FROM fx_articles WHERE article_number LIKE 'AK%' ORDER BY article_number").fetchall()
db.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
