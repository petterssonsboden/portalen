"""El- och fraktleverantörer (Lönsamhet → El och frakt). Testdata läggs i testkopians databas (PS_TEST_DIR), server på port 8099."""
import os, sqlite3
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
t = date.today(); m0 = t.replace(day=1); prev = (m0 - timedelta(days=1)).replace(day=15).isoformat(); cur = m0.isoformat()
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for a, n in (("5310", "El för drift"), ("5710", "Frakter och transporter"), ("4010", "Inköp råvaror")):
    c.execute("INSERT OR REPLACE INTO fx_accounts(number, description, active) VALUES(?,?,1)", (a, n))
INV = [("CS1", "9001", "Bodens Energi Test", prev, 12500, 2500, "5310"), ("CS2", "9001", "Bodens Energi Test", cur, 6250, 1250, "5310"),
       ("CS3", "9002", "Norrfrakt Test", prev, 25000, 5000, "5710"), ("CS4", "9003", "Köttgrossisten Test", prev, 112000, 12000, "4010"),
       ("CS5", "9002", "Norrfrakt Test", prev, 99999, 0, "5710")]
for gn, sn, nm, d, tot, vat, acc in INV:
    c.execute("INSERT OR REPLACE INTO fx_sinvoices(given_number, supplier_number, supplier_name, invoice_date, total, vat, cancelled, rows_fetched) VALUES(?,?,?,?,?,?,?,1)",
              (gn, sn, nm, d, tot, vat, 1 if gn == "CS5" else 0))
    c.execute("DELETE FROM fx_sinvoice_rows WHERE given_number=?", (gn,))
    c.execute("INSERT INTO fx_sinvoice_rows(given_number, description, total, account) VALUES(?,?,?,?)", (gn, "rad", tot - vat, acc))
    c.execute("INSERT INTO fx_sinvoice_rows(given_number, description, total, account) VALUES(?,?,?,?)", (gn, "moms", vat, "2641"))
c.execute("DELETE FROM cost_suppliers WHERE supplier_number IN ('9001','9002','9003')")
c.commit(); c.close()

chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 1000}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/lonsamhet/leverantorer")
    S = {x["supplier_number"]: x for x in d["suppliers"]}
    chk["listan visar leverantörerna med belopp exkl. moms"] = st == 200 and S["9001"]["net"] == 15000 and S["9001"]["invoices"] == 2
    chk["makulerad faktura räknas inte"] = S["9002"]["net"] == 20000 and S["9002"]["invoices"] == 1
    chk["förslag utifrån kontering: el, frakt, inget för råvaror"] = S["9001"]["hint"] == "el" and S["9002"]["hint"] == "frakt" and S["9003"]["hint"] == ""
    chk["inget räknas innan någon kryssat i"] = d["total"] == {"el": 0, "frakt": 0} and not S["9001"]["kind"]
    chk["kontonamn visas"] = S["9001"]["accounts"][0]["account"] == "5310" and "El" in S["9001"]["accounts"][0]["name"]
    chk["okänt val stoppas"] = A("PUT", "/api/lonsamhet/leverantorer", {"supplier_number": "9001", "kind": "vatten"})[0] == 400
    chk["okänd leverantör stoppas"] = A("PUT", "/api/lonsamhet/leverantorer", {"supplier_number": "finns-inte", "kind": "el"})[0] == 404
    pg.goto(B + "/admin/lonsamhet#elfrakt"); pg.wait_for_timeout(2500)
    pg.fill("#csq", "Test"); pg.wait_for_timeout(600)
    chk["fliken visar förslagen"] = "ser ut som el" in pg.inner_text("#body") and "ser ut som frakt" in pg.inner_text("#body")
    pg.click("tr:has-text('Bodens Energi Test') button[data-k='el']"); pg.wait_for_timeout(1200)
    pg.click("tr:has-text('Norrfrakt Test') button[data-k='frakt']"); pg.wait_for_timeout(1200)
    d = A("GET", "/api/lonsamhet/leverantorer")[1]
    M = {m["month"]: m for m in d["months"]}
    chk["ikryssat: el och frakt summeras per månad"] = d["total"] == {"el": 15000, "frakt": 20000} and M[prev[:7]]["el"] == 10000 and M[prev[:7]]["frakt"] == 20000 and M[cur[:7]]["el"] == 5000
    chk["råvaruleverantören räknas inte"] = d["chosen"] == {"el": 1, "frakt": 1}
    chk["tabellen per månad visas"] = "Kostnad per månad" in pg.inner_text("#body") and prev[:7] in pg.inner_text("#body")
    pg.screenshot(path="/tmp/elfrakt.png", full_page=True)
    inv = A("GET", "/api/lonsamhet")[1]["inventory"]
    chk["Underlag visar att el är utpekad"] = any(i["what"] == "Energikostnad" and i["status"] == "delvis" and "1 elleverantörer" in i["detail"] for i in inv)
    pg.click("tr:has-text('Bodens Energi Test') button[data-cs='9001'] >> nth=0"); pg.wait_for_timeout(1200)
    chk["tryck igen tar bort valet"] = A("GET", "/api/lonsamhet/leverantorer")[1]["total"]["el"] == 0
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
