"""Tabellerna i Lager och Recept på bärbar dator/surfplatta (nattpass 2026-12-09 03:35).
Före rättningen klipptes tabellerna av kortet (overflow:clip) mellan 861 och ca 1000 px: vid 861 px syntes inte kolumnen
Värde i Priser, Kommentar (och delvis Ändring) i Ändringsloggen eller Recept i Ingredienser – och det gick inte att rulla fram dem.
Testet kontrollerar alla flikar i Lager plus Ingredienser och Att komplettera, med riktig rullningslist (som på Windows),
att inga tabeller är bredare än sitt kort och att sidan inte rullar i sidled. Telefonvyn kontrolleras så att den är oförändrad.
Kräver testservern på port 8099 (run_tests.py startar den). Rör aldrig den riktiga databasen eller Fortnox."""
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});return [r.status, await r.text()]}"""
VIEWS = ("stock", "prices", "report", "log", "cats", "ingredients", "ingmissing")
LONG = "Inventering efter leverans, kontrollerat mot följesedel 123456 och plockat om i kylrum 2"
TABLES = """v=>[...document.querySelectorAll('#view-'+v+' table')].filter(t=>t.offsetParent).map(t=>{const p=t.parentElement,pr=p.getBoundingClientRect();
  const th=[...t.querySelectorAll('thead th')].filter(x=>x.offsetParent);const last=th.length?th[th.length-1].getBoundingClientRect().right:0;
  return {id:t.id||p.className,tw:t.scrollWidth,pw:p.clientWidth,lastIn:!th.length||last<=pr.right+1,last:th.length?th[th.length-1].textContent.trim():''}})"""
chk = {}
with sync_playwright() as pw:
    errs = []
    b = pw.chromium.launch(ignore_default_args=["--hide-scrollbars"])
    pg = b.new_context(viewport={"width": 1280, "height": 820}).new_page()
    pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
    # Testdata i testserverns egen databas: några saldoändringar med långa artikelnamn och en lång kommentar
    import json
    st, body = pg.evaluate(P, ["GET", "/api/items", None])
    items = json.loads(body) if st == 200 else []
    items = items.get("items", items) if isinstance(items, dict) else items
    items = sorted(items, key=lambda i: -len(i.get("name", "")))[:6]
    made = 0
    for k, it in enumerate(items):
        s, _ = pg.evaluate(P, ["POST", f"/api/items/{it['id']}/adjust", {"mode": "delta", "value": 12345.667 if k % 2 else -77.5, "comment": LONG if k % 2 == 0 else ""}])
        made += s == 200
    chk[f"testdata: {made} saldoändringar skapade i testdatabasen"] = made >= 3
    pg.context.close()
    for w in (861, 900, 960, 1024, 1099, 1100, 1180, 1280, 1299, 1400):
        pg = b.new_context(viewport={"width": w, "height": 820}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(1300)
        for v in VIEWS:
            pg.evaluate(f"showView('{v}')"); pg.wait_for_timeout(1100)
            if v == "log":
                pg.wait_for_function("document.querySelectorAll('#logTable tbody tr').length>=3", timeout=8000)
            sw, cw = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
            chk[f"{w} px, {v}: ingen sidledsrullning ({sw} av {cw})"] = sw <= cw + 1
            for t in pg.evaluate(TABLES, v):
                chk[f"{w} px, {v}: tabellen {t['id']} ryms i kortet ({t['tw']} i {t['pw']}), sista kolumnen '{t['last']}' syns"] = t["tw"] <= t["pw"] + 1 and t["lastIn"]
        # Priser: skriv ett nytt pris – Ändring och Värde ska synas på raden
        pg.evaluate("showView('prices')"); pg.wait_for_timeout(1000)
        pin = pg.locator("#priceTable input.pin").first
        pin.fill("12345,67"); pin.dispatch_event("input"); pg.wait_for_timeout(300)
        r = pg.evaluate("""(()=>{const tr=document.querySelector('#priceTable tbody tr[data-pid]'),card=document.querySelector('#priceTable').parentElement.getBoundingClientRect();
            const d=tr.querySelector('[data-delta]'),v=tr.querySelector('[data-val]');return {d:d.textContent.trim(),v:v.textContent.trim(),
            inside:[d,v].every(x=>x.getBoundingClientRect().right<=card.right+1),tw:document.querySelector('#priceTable').scrollWidth,pw:card.width}})()""")
        chk[f"{w} px, Priser: nytt pris visar Ändring '{r['d']}' och Värde '{r['v']}' inom kortet"] = bool(r["d"]) and r["inside"] and r["tw"] <= r["pw"] + 1
        pg.context.close()
    # Telefon: oförändrad kortvy (rubrikraden i tabellerna dold)
    for w in (390, 768):
        pg = b.new_context(viewport={"width": w, "height": 820}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(1300)
        for v, t in (("prices", "priceTable"), ("log", "logTable"), ("ingredients", "iTable")):
            pg.evaluate(f"showView('{v}')"); pg.wait_for_timeout(1000)
            sw = pg.evaluate("document.documentElement.scrollWidth")
            chk[f"telefon {w} px, {v}: kortvy som förut och ingen sidledsrullning ({sw} px)"] = not pg.is_visible(f"#{t} thead") and sw <= w + 1
        pg.context.close()
    chk["inga skriptfel"] = not errs
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
