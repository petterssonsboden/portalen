"""Säljkontakter (crm-activities, worklist.py + static/aktivitet.js) – mot testservern på port 8099.
Registrera kontakt med utfall, kontroller av indata, uppföljning ur ordrarna (beställde / ingen order / följs upp),
arbetslistan döljer kunden till uppföljningsdagen, borttagning, översikten per person och sidorna (arbetslistan, kundsidan, ringlistan).
Kör: python devtools/tests/test_aktivitet.py (testservern måste köras, se run_tests.py). Rör aldrig den riktiga databasen eller Fortnox."""
import os, sys, sqlite3
from datetime import date, timedelta
from playwright.sync_api import sync_playwright
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
db.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES('AK1','Aktivitetsbutiken','Boden',1)")
db.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES('AK2','Tystbutiken','Luleå',1)")
db.execute("DELETE FROM crm_activity WHERE customer_number IN ('AK1','AK2')") if db.execute("SELECT name FROM sqlite_master WHERE name='crm_activity'").fetchone() else None
db.execute("INSERT OR REPLACE INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,total,cancelled,rows_fetched) VALUES('AKO1','AK1','Aktivitetsbutiken',?,?,500,0,1)", (T.isoformat(), (T + timedelta(days=1)).isoformat()))
db.commit()
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    chk["utan inloggning: 401 på alla säljkontaktsfunktioner"] = [A("GET", "/api/aktiviteter")[0], A("POST", "/api/aktiviteter", {})[0], A("GET", "/api/aktiviteter/kund/AK1")[0], A("DELETE", "/api/aktiviteter/1")[0]] == [401] * 4
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    bad = [A("POST", "/api/aktiviteter", x)[0] for x in (
        {"kind": "samtal", "outcome": "bestaller"},                                          # kund saknas
        {"customer_number": "AK1", "kind": "brev", "outcome": "bestaller"},                  # okänd typ
        {"customer_number": "AK1", "kind": "samtal", "outcome": "kanske"},                   # okänt utfall
        {"customer_number": "AK1", "kind": "samtal", "outcome": "bestaller", "follow_up": "imorgon"},
        {"customer_number": "AK1", "kind": "samtal", "outcome": "bestaller", "follow_up": (T - timedelta(days=1)).isoformat()},
        {"customer_number": "AK1", "kind": "samtal", "outcome": "bestaller", "follow_up": (T + timedelta(days=400)).isoformat()})]
    chk["felaktig indata nekas (kund, typ, utfall, datum, bakåt i tiden, över ett år)"] = bad == [400] * 6
    fu = (T + timedelta(days=10)).isoformat()
    st, r1 = A("POST", "/api/aktiviteter", {"customer_number": "AK1", "kind": "samtal", "outcome": "bestaller", "note": "Pratade med Eva <b>", "follow_up": fu, "signals": ["lost", "hack"], "source": "arbetslista"})
    chk["registrera kontakt: sparas, kunden döljs till uppföljningsdagen"] = st == 200 and r1["hidden_until"] == fu
    st, r2 = A("POST", "/api/aktiviteter", {"customer_number": "AK2", "kind": "besok", "outcome": "ej_svar"})
    chk["inget svar utan datum: kunden visas igen imorgon"] = st == 200 and r2["hidden_until"] == (T + timedelta(days=1)).isoformat()
    st, d = A("GET", "/api/aktiviteter/kund/AK1")
    a = d["activities"][0] if st == 200 and d["activities"] else {}
    chk["kundens kontakter: utfall, typ, anteckning, person och bara giltiga varningar"] = a.get("outcome_sv") == "Beställer igen" and a.get("kind_sv") == "Samtal" and a.get("note") == "Pratade med Eva <b>" \
        and a.get("user_name") and [s["kind"] for s in a.get("signals", [])] == ["lost"] and d["customer"] == "Aktivitetsbutiken"
    chk["uppföljning ur ordrarna: AK1 beställde samma dag"] = a.get("result", {}).get("state") == "order" and a["result"]["doc"] == "AKO1"
    st, d2 = A("GET", "/api/aktiviteter/kund/AK2")
    chk["uppföljning: AK2 utan order följs upp (14 dagar)"] = d2["activities"][0]["result"]["state"] == "pending" and d2["followup_days"] == 14
    db.execute("UPDATE crm_activity SET at=? WHERE customer_number='AK2'", ((T - timedelta(days=20)).isoformat() + " 10:00",)); db.commit()
    st, d2 = A("GET", "/api/aktiviteter/kund/AK2")
    chk["uppföljning: AK2 utan order efter 14 dagar = Ingen order"] = d2["activities"][0]["result"]["state"] == "none"
    wl = A("GET", "/api/arbetslista?saljare=")[1]
    chk["arbetslistan visar inte kunder med registrerad kontakt"] = not any(x["customer_number"] in ("AK1",) for x in wl["items"])
    st, ov = A("GET", "/api/aktiviteter?dagar=30")
    me = [p for p in ov["summary"] if p["count"] >= 2]
    chk["översikten: per person antal kontakter och beställde efteråt"] = st == 200 and me and me[0]["ordered"] >= 1 and me[0]["decided"] >= 2 and ov["outcomes"]["bytt"] == "Bytt leverantör"
    chk["översikten: ogiltigt antal dagar = 400"] = A("GET", "/api/aktiviteter?dagar=x")[0] == 400
    chk["borttagning: egen kontakt samma dag går, okänd ger 404"] = A("DELETE", f"/api/aktiviteter/{r1['id']}")[0] == 200 and A("DELETE", "/api/aktiviteter/999999")[0] == 404
    # sidorna
    A("POST", "/api/aktiviteter", {"customer_number": "AK1", "kind": "samtal", "outcome": "pris", "note": "Tycker korven är dyr"})
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(1500)
    chk["appen laddar säljkontakterna (psAct)"] = pg.evaluate("!!window.psAct")
    pg.evaluate("showView('today')"); pg.wait_for_timeout(2500)
    pg.click("[data-wlacts]"); pg.wait_for_timeout(1500)
    t = pg.inner_text("#view-today")
    chk["Idag → Säljkontakter – översikt visar tabell och kontakten"] = "Säljkontakter senaste 30 dagarna" in t and "Aktivitetsbutiken" in t and "Priset" in t
    os.makedirs("/tmp/shots", exist_ok=True); pg.screenshot(path="/tmp/shots/akt_oversikt.png")
    pg.evaluate("openCustInsight('AK1')"); pg.wait_for_timeout(2500)
    chk["kundsidan i Säljinsikter visar Säljkontakter med knapp"] = "Tycker korven är dyr" in pg.inner_text("#cuAct") and pg.locator("#cuAct [data-paadd]").count() == 1
    pg.click("#cuAct [data-paadd]"); pg.wait_for_timeout(1500)
    chk["dialogen: varningar, typ, utfall, anteckning, datum, historik"] = pg.locator("dialog.pa[open] [data-g='outcome'] button").count() == 9 and pg.locator("dialog.pa[open] [data-fu]").count() == 1
    pg.click("dialog.pa[open] [data-save]"); pg.wait_for_timeout(500)
    chk["dialogen: utfall krävs"] = "Välj vad kontakten ledde till" in pg.inner_text("dialog.pa[open] [data-err]")
    pg.click("dialog.pa[open] [data-g='outcome'] [data-v='uppehall']"); pg.fill("dialog.pa[open] [data-note]", "Stänger för renovering"); pg.screenshot(path="/tmp/shots/akt_dialog.png")
    pg.click("dialog.pa[open] [data-save]"); pg.wait_for_timeout(2000)
    chk["dialogen sparar och kundsidan uppdateras"] = pg.locator("dialog.pa[open]").count() == 0 and "Stänger för renovering" in pg.inner_text("#cuAct")
    pg.goto(B + "/ringlista"); pg.wait_for_timeout(2000)
    chk["ringlistan laddar säljkontakterna utan fel"] = pg.evaluate("!!window.psAct")
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    b.close()
db.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
