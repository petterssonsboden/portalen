"""Dölj skärmarna: länken /dolj döljer alla skärmar direkt (bara loggan), knappen visar dem igen. Mot testservern på port 8099."""
import os, json, urllib.request
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
pub = lambda: json.load(urllib.request.urlopen(B + "/api/display/dold", timeout=5))
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    anon = b.new_context(viewport={"width": 390, "height": 800}).new_page()
    anon.goto(B + "/dolj"); anon.wait_for_timeout(1200)
    chk["utan inloggning döljs ingenting och sidan säger att man ska logga in"] = "inte inloggad" in anon.inner_text("body") and pub() == {"hidden": False}
    chk["utan inloggning går det inte att dölja via API:t"] = anon.evaluate(P, ["POST", "/api/display/dolj", {"on": True}])[0] == 401 and pub()["hidden"] is False
    ctx = b.new_context(viewport={"width": 390, "height": 800}); pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, adm = A("GET", "/api/display/admin"); pid = adm["profiles"][0]["id"]
    scr = ctx.new_page(); scr.on("pageerror", lambda e: errs.append(str(e)))
    scr.goto(f"{B}/display?preview={pid}"); scr.wait_for_timeout(2500)
    chk["skärmen visar sitt innehåll från början"] = scr.locator("#hideAll").count() == 0 and A("GET", f"/api/display/data?preview={pid}")[1].get("profile") is not None
    pg.goto(B + "/dolj#status"); pg.wait_for_timeout(1000)
    chk["från menyn (#status) döljs inget förrän man trycker"] = pub()["hidden"] is False and "Skärmarna visas" in pg.inner_text("body") and "Dölj alla skärmar" in pg.inner_text("#btn")
    pg.goto(B + "/?app=1"); pg.goto(B + "/dolj"); pg.wait_for_timeout(1200)
    chk["länken /dolj döljer alla skärmar direkt"] = pub() == {"hidden": True} and "Skärmarna är dolda" in pg.inner_text("body") and "Visa skärmarna igen" in pg.inner_text("#btn")
    chk["sidan är mobilanpassad: stor knapp, ingen sidledsrullning"] = pg.evaluate("document.querySelector('#btn').getBoundingClientRect().height") >= 120 and pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    scr.wait_for_timeout(5500)
    chk["skärmen visar bara loggan inom några sekunder"] = scr.locator("#hideAll img").count() == 1 and scr.evaluate("getComputedStyle(document.querySelector('#hideAll')).position") == "fixed"
    chk["inga siffror lämnar servern medan skärmarna är dolda"] = A("GET", f"/api/display/data?preview={pid}")[1] == {"hidden": True}
    pg.reload(); pg.wait_for_timeout(1000)
    chk["ladda om sidan ändrar ingenting"] = pub()["hidden"] is True
    pg.click("#btn"); pg.wait_for_timeout(1000)
    chk["knappen visar skärmarna igen"] = pub() == {"hidden": False} and "Skärmarna visas" in pg.inner_text("body")
    scr.wait_for_timeout(6500)
    chk["skärmen får tillbaka innehållet av sig själv"] = scr.locator("#hideAll").count() == 0 and "FÖRHANDSGRANSKNING" in scr.inner_text("body").upper()
    pg.click("#btn"); pg.wait_for_timeout(800); chk["knappen döljer igen"] = pub()["hidden"] is True
    pg.click("#btn"); pg.wait_for_timeout(800); chk["…och visar igen (testet lämnar skärmarna synliga)"] = pub()["hidden"] is False
    src = lambda f: open(os.path.join(os.path.dirname(__file__), "..", "..", "static", f), encoding="utf-8").read()
    chk["även temperaturskylten döljs"] = "/api/display/dold" in src("skylt.html") and "d.hidden" in src("skylt.html")
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
