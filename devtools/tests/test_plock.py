"""Test av Plocklistan (plock.py + static/plocklista.html) mot en isolerad kopia med påhittade ordrar.
Kör: python devtools/tests/test_plock.py  (kräver playwright). Rör aldrig Fortnox – Fortnox-anrop är avstängda i utvecklingsmiljön."""
import json, os, re, shutil, sqlite3, subprocess, sys, time
from datetime import date, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-plock", 8118
B = f"http://127.0.0.1:{PORT}"
T = date.today()
DAY = (T + timedelta(days=1)).isoformat()


def seed(db):
    c = sqlite3.connect(db)
    for code, desc in (("EGEN", "Egen utkörning"), ("TC", "Tempcon")):
        c.execute("CREATE TABLE IF NOT EXISTS fx_wayofdelivery (code TEXT PRIMARY KEY, description TEXT NOT NULL DEFAULT '', fetched_at TEXT)")
        c.execute("INSERT OR REPLACE INTO fx_wayofdelivery(code, description) VALUES(?,?)", (code, desc))
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, raw) VALUES('A','Falukorv','st',?)", (json.dumps({"Weight": 800}),))
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, raw) VALUES('B','Bacon','kg','{}')")
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, raw) VALUES('C','Isterband','st','{}')")
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, raw) VALUES('KORDER','Korder','st','{}')")
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active,detail) VALUES('1','Butik Ett','',1,?)", (json.dumps({"WayOfDelivery": "TC"}),))
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES('2','Butik Två','',1)")
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES('3','Butik <Tre>','',1)")

    def order(doc, cn, name, deliv, rows, way=None, cancelled=0, fetched=1, inv=""):
        raw = {"WayOfDelivery": way} if way else {}
        c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,rows_fetched,total,our_ref,invoice_ref,raw) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (doc, cn, name, T.isoformat(), deliv, cancelled, fetched, 9999, "AE", inv, json.dumps(raw)))
        for a, t, q, u, dq in rows:
            c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total,unit) VALUES(?,?,?,?,?,?,?,?)",
                      (doc, a, t, q, dq, 10.0 if q else None, (q or 0) * 10.0, u))

    order("9001", "1", "Butik Ett", DAY, [("A", "Falukorv", 10, "st", 0), ("B", "Bacon", 2.5, "kg", 0), ("600", "Emballage back", 3, "st", 0),
                                          ("KORDER", "Korder", 1, "st", 0), ("", "Kunden hämtar själv kl 6", 0, "", 0)])          # Tempcon via kundkortet
    order("9002", "2", "Butik Två", DAY, [("A", "Falukorv", 5, "st", 4), ("C", "Isterband", 7, "st", 0)], way="EGEN", inv="5001")  # fakturerad, levererat 4
    order("9003", "3", "Butik <Tre>", DAY, [("A", "Falukorv", 3, "st", 0)], way="EGEN")
    order("9004", "2", "Butik Två", DAY, [("A", "Falukorv", 99, "st", 0)], way="EGEN", cancelled=1)                             # makulerad – inte med
    order("9005", "3", "Butik <Tre>", DAY, [], way="EGEN", fetched=0)                                                          # rader saknas i kopian
    order("9006", "1", "Butik Ett", (T + timedelta(days=2)).isoformat(), [("A", "Falukorv", 50, "st", 0)], way="TC")            # annan dag
    c.commit(); c.close()


def main():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "backup", "logs"))
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    log = open("/tmp/fork-plock.log", "w")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, PS_ENV="utveckling"))
    ok = True
    try:
        m = None
        for _ in range(40):
            time.sleep(.5)
            m = re.search(r"Lösenord:\s+(\S+)", open("/tmp/fork-plock.log", encoding="utf-8").read())
            if m:
                break
        at = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apitest.py"), encoding="utf-8").read().replace("127.0.0.1:8099", f"127.0.0.1:{PORT}")
        open("/tmp/fork-plock-apitest.py", "w", encoding="utf-8").write(at)
        subprocess.run([sys.executable, "/tmp/fork-plock-apitest.py", m.group(1)], capture_output=True, text=True)
        seed(os.path.join(DST, "lager.db"))
        from playwright.sync_api import sync_playwright
        J = """async([u,m,b])=>{const r=await fetch(u,{method:m||'GET',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});return [r.status, await r.json().catch(()=>null)]}"""
        with sync_playwright() as p:
            br = p.chromium.launch(); errs = []
            anon = br.new_page(); anon.goto(B + "/")
            chk = {"utan inloggning: 401": anon.evaluate(J, ["/api/plocklista?datum=" + DAY])[0] == 401}
            pg = br.new_page(viewport={"width": 1300, "height": 1500}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); pg.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            st, d = pg.evaluate(J, ["/api/plocklista?datum=" + DAY])
            ways = {g["way"]: g for g in d["groups"]}
            docs = {o["doc"]: o for g in d["groups"] for o in g["orders"]}
            tot = {t["article"]: t for t in d["totals"]}
            o1 = docs.get("9001", {"rows": [], "messages": []})
            chk.update({
                "svarar 200": st == 200,
                "tre order, makulerad och annan dag inte med": sorted(docs) == ["9001", "9002", "9003"],
                "leveranssätt ur ordern, annars kundkortet": set(ways) == {"Egen utkörning", "Tempcon"} and docs["9001"]["way"] == "Tempcon",
                "order utan rader listas för sig": [o["doc"] for o in d["missing_rows"]] == ["9005"],
                "KORDER plockas inte": all(r["article"] != "KORDER" for r in o1["rows"]),
                "textrad blir meddelande": o1["messages"] == ["Kunden hämtar själv kl 6"],
                "emballage märkt och utanför summan": any(r["article"] == "600" and r["packaging"] for r in o1["rows"]) and "600" not in tot,
                "summa per artikel (Falukorv 10+5+3)": tot.get("A", {}).get("qty") == 18 and tot["A"]["orders"] == 3,
                "vikt: 18 × 0,8 kg": tot["A"]["kg"] == 14.4 and tot["B"]["kg"] == 2.5 and tot["C"]["kg"] is None,
                "summa per leveranssätt": {t["article"]: t["qty"] for t in ways["Egen utkörning"]["totals"]} == {"A": 8, "C": 7},
                "fakturerad märkt, levererat avvikande visas": docs["9002"]["invoiced"] and next(r for r in docs["9002"]["rows"] if r["article"] == "A")["delivered"] == 4,
                "inga priser i svaret": "price" not in json.dumps(d),
                "källa med": "source" in d and "data_at" in d["source"],
                "fel datum stoppas": pg.evaluate(J, ["/api/plocklista?datum=2026-13-45"])[0] == 400 and pg.evaluate(J, ["/api/plocklista?datum=x'--"])[0] == 400,
                "tom dag fungerar": pg.evaluate(J, ["/api/plocklista?datum=2001-01-01"])[1]["orders"] == 0,
            })
            # sidan
            pg.goto(B + f"/plocklista?datum={DAY}"); pg.wait_for_timeout(1500)
            body = pg.inner_text("body")
            chk["sidan: order och leveranssätt visas"] = "Butik Ett" in body and "Butik <Tre>" in body and "Egen utkörning" in body and "Tempcon" in body
            chk["sidan: säger att det är kopian"] = "Ur Portalens kopia av ordrarna" in body
            chk["sidan: saknade rader varnas"] = pg.is_visible("#missing") and "9005" in pg.inner_text("#missing")
            chk["sidan: följesedel-länk"] = pg.query_selector("a[href='/foljesedel?order=9001']") is not None
            pg.screenshot(path="/tmp/plock_order.png", full_page=True)
            pg.click("#vSum"); pg.wait_for_timeout(300)
            chk["sidan: summa per artikel"] = "Hela dagen" in pg.inner_text("body") and "visa=summa" in pg.url
            pg.screenshot(path="/tmp/plock_sum.png", full_page=True)
            pg.select_option("#way", "Tempcon"); pg.wait_for_timeout(200)
            chk["sidan: filter leveranssätt"] = "Egen utkörning" not in pg.inner_text("#body") and not pg.is_visible("#missing")
            pg.emulate_media(media="print"); pg.screenshot(path="/tmp/plock_print.png", full_page=True); pg.emulate_media(media="screen")
            # Fortnox nere: varningen syns på plocklistan (samma text som statusraden)
            down = pg.evaluate(J, ["/api/plocklista?datum=" + DAY])[1]["source"]
            chk["Fortnox ej kopplat: ingen falsk varning"] = down.get("down") in (None, "")
            chk["Fortnox nås: ingen ögonblicksbild"] = pg.evaluate(J, ["/api/plocklista?datum=" + DAY])[1].get("snapshot") is False \
                and pg.evaluate(J, ["/api/plocklista/avstamning"])[1]["items"] == []
            mob = br.new_page(viewport={"width": 390, "height": 844}); mob.on("pageerror", lambda e: errs.append(str(e)))
            mob.goto(B + "/"); mob.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            mob.goto(B + f"/plocklista?datum={DAY}"); mob.wait_for_timeout(1200)
            chk["mobil: ingen sidledsrullning"] = mob.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if not chk["mobil: ingen sidledsrullning"]:
                print("bredast:", mob.evaluate("[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,5).map(e=>e.tagName+'.'+e.className)"))
            mob.screenshot(path="/tmp/plock_mobil.png", full_page=False)
            an2 = br.new_page(); an2.goto(B + f"/plocklista?datum={DAY}"); an2.wait_for_timeout(1000)
            chk["utloggad sida: säger logga in"] = "Inloggningen har gått ut" in an2.inner_text("body")
            for k, v in chk.items():
                print(("  ✓ " if v else "  ✗ ") + k)
            ok &= all(chk.values())
            print("JS-fel:", errs); ok &= not errs
            br.close()
        # Fortnox nere: samma varning som statusraden, och åldern på kopian
        srv.terminate(); srv.wait(10)
        from datetime import datetime
        ago = lambda **kw: (datetime.now() - timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")
        c = sqlite3.connect(os.path.join(DST, "lager.db"))
        for k, v in dict(fx_client_id="test", fx_tenant_id="test-tenant", fx_down_since=ago(minutes=25), fx_down_count="3",
                         fx_down_reason="Kunde inte nå Fortnox (testserver)", fx_data_ok=ago(hours=3, minutes=5)).items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        c.commit(); c.close()
        log = open("/tmp/fork-plock.log", "a")
        srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, PS_ENV="utveckling"))
        time.sleep(4)
        with sync_playwright() as p:
            br = p.chromium.launch(); errs = []
            pg = br.new_page(viewport={"width": 1300, "height": 900}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); pg.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            src = pg.evaluate(J, ["/api/plocklista?datum=" + DAY])[1]["source"]
            fx = {"API: varningen med": str(src.get("down") or "").startswith("Fortnox nås inte sedan") and "testserver" not in json.dumps(src),
                  "API: kopians ålder": src.get("age") == "3 tim"}
            pg.goto(B + f"/plocklista?datum={DAY}"); pg.wait_for_timeout(1500)
            fx["sidan: röd varning på plocklistan"] = pg.is_visible("#srcDown") and "Fortnox nås inte sedan" in pg.inner_text("#srcDown")
            fx["sidan: plocklistan visas ändå"] = "Butik Ett" in pg.inner_text("#body")
            pg.screenshot(path="/tmp/plock_fxdown.png", full_page=False)
            # Avstämning efter avbrott (fd-reconcile): plocklistan som visades sparas, avstämningen väntar på Fortnox
            rec = pg.evaluate(J, ["/api/plocklista/avstamning"])
            items = rec[1]["items"] if rec[0] == 200 else []
            fx["avstämning: ögonblicksbild sparad under avbrottet"] = len(items) == 1 and items[0]["day"] == DAY and items[0]["orders"] == 4
            fx["avstämning: väntar medan Fortnox är nere"] = bool(items) and items[0]["state"] == "waiting" and "nås fortfarande inte" in items[0]["text"]
            fx["avstämning: orderkön sägs inte finnas än"] = "godkännande" in rec[1].get("queue_note", "")
            fx["avstämning: ingen bild för dag långt bort"] = pg.evaluate(J, ["/api/plocklista?datum=2001-01-01"])[1].get("snapshot") is False
            pg.goto(B + f"/plocklista?datum={DAY}"); pg.wait_for_timeout(1500)
            fx["sidan: avstämningen visas (väntar)"] = pg.is_visible("#rec") and "Väntar på Fortnox" in pg.inner_text("#rec") and not pg.query_selector("[data-done]")
            for k, v in fx.items():
                print(("  ✓ " if v else "  ✗ ") + k)
            ok &= all(fx.values()) and not errs
            br.close()
        # Fortnox svarar igen och ordrarna har hämtats: jämför med plocklistan från avbrottet
        srv.terminate(); srv.wait(10)
        time.sleep(1.2)
        c = sqlite3.connect(os.path.join(DST, "lager.db"))
        nsnap_before = c.execute("SELECT COUNT(*) FROM fd_pick_snap").fetchone()[0]
        for k, v in dict(fx_down_since="", fx_down_count="0", fx_down_reason="", fx_ord_last_sync=ago(seconds=0)).items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,rows_fetched,total,our_ref,invoice_ref,raw) "
                  "VALUES('9007','2','Butik Två',?,?,0,1,100,'B2B','','{\"WayOfDelivery\": \"EGEN\"}')", (T.isoformat(), DAY))
        c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total,unit) VALUES('9007','C','Isterband',4,0,10,40,'st')")
        c.execute("UPDATE fx_order_rows SET ordered=6 WHERE doc='9003' AND article_number='A'")       # ändrad
        c.execute("UPDATE fx_orders SET cancelled=1 WHERE doc='9002'")                                  # makulerad
        c.execute("UPDATE fx_orders SET delivery_date=? WHERE doc='9001'", ((T + timedelta(days=2)).isoformat(),))  # flyttad
        c.execute("UPDATE fx_orders SET rows_fetched=1 WHERE doc='9005'")                                # raderna har kommit
        c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total,unit) VALUES('9005','B','Bacon',1.5,0,10,15,'kg')")
        c.commit(); c.close()
        log = open("/tmp/fork-plock.log", "a")
        srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, PS_ENV="utveckling"))
        time.sleep(4)
        with sync_playwright() as p:
            br = p.chromium.launch(); errs = []
            pg = br.new_page(viewport={"width": 1300, "height": 1100}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); pg.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            st, d = pg.evaluate(J, ["/api/plocklista?datum=" + DAY])
            it = (pg.evaluate(J, ["/api/plocklista/avstamning"])[1]["items"] or [{}])[0]
            ch = {x["doc"]: x for x in it.get("changes", [])}
            rc = {"efter avbrottet: ingen ny bild när Fortnox nås": d.get("snapshot") is False and nsnap_before == 1,
                  "efter avbrottet: skillnader hittas": it.get("state") == "changes",
                  "ny order": ch.get("9007", {}).get("kind") == "new",
                  "ändrad rad (3 → 6)": ch.get("9003", {}).get("kind") == "changed" and ch["9003"]["diff"] == [{"article": "A", "name": "Falukorv", "unit": "st", "before": 3, "now": 6}],
                  "makulerad": ch.get("9002", {}).get("kind") == "cancelled",
                  "flyttad till annan dag": ch.get("9001", {}).get("kind") == "moved" and (T + timedelta(days=2)).isoformat() in ch["9001"]["text"],
                  "rader som saknades: plocka nu": ch.get("9005", {}).get("kind") == "rows_now",
                  "inga priser i avstämningen": "price" not in json.dumps(it)}
            pg.goto(B + f"/plocklista?datum={DAY}"); pg.wait_for_timeout(1500)
            rtxt = pg.inner_text("#rec")
            rc["sidan: skillnaderna visas"] = "Skillnader" in rtxt and "Makulerad" in rtxt and "Ny order" in rtxt and "3 → 6" in rtxt
            pg.screenshot(path="/tmp/plock_avstamning.png", full_page=False)
            pg.emulate_media(media="print")
            rc["utskrift: avstämningen kommer inte med"] = not pg.is_visible("#rec")
            pg.emulate_media(media="screen")
            pg.click("[data-done]"); pg.wait_for_timeout(800)
            rc["markera som genomgången: försvinner"] = pg.inner_text("#rec").strip() == ""
            al = pg.evaluate(J, ["/api/plocklista/avstamning?alla=1"])[1]["items"]
            rc["genomgången sparas med namn"] = len(al) == 1 and al[0]["reviewed_by"] == "admin"
            rc["okänd avstämning: 404"] = pg.evaluate(J, ["/api/plocklista/avstamning/999/klar", "POST", {}])[0] == 404
            anon = br.new_page(); anon.goto(B + "/")
            rc["utan inloggning: 401"] = anon.evaluate(J, ["/api/plocklista/avstamning"])[0] == 401
            for k, v in rc.items():
                print(("  ✓ " if v else "  ✗ ") + k)
            ok &= all(rc.values()) and not errs
            if errs: print("JS-fel:", errs)
            br.close()
        ok &= "Traceback" not in open("/tmp/fork-plock.log", encoding="utf-8").read()
    finally:
        srv.terminate()
    print("RESULTAT:", "OK" if ok else "FEL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
