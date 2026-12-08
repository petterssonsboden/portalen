"""Utloggad flik: när inloggningen går ut medan sidan står öppen ska appen visa inloggningen och sluta fråga servern i bakgrunden.
Bakgrund: produktionens logg 2026-12-07 20:57–21:36 – en öppen flik vars inloggning gått ut (12 h) frågade servern ~800 gånger i timmen
(Fortnox-indikatorn, notiserna, statusraden, skärmförhandsgranskningen) och fick 401/403, utan att sidan visade det. Mot testservern på port 8099."""
import json, urllib.request, urllib.error
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
BG = ("/api/fortnox/progress", "/api/notiser", "/api/systemstatus", "/api/display/data")
chk = {}


def anon_status(path):
    try:
        return urllib.request.urlopen(B + path, timeout=5).status
    except urllib.error.HTTPError as e:
        return e.code


with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 1280, "height": 800}); pg = ctx.new_page()
    pg.on("pageerror", lambda e: errs.append(str(e)))
    reqs = []
    pg.on("request", lambda r: reqs.append(r.url) if any(x in r.url for x in BG) else None)
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
    pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
    pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(4000)
    chk["inloggad: appen visas och bakgrundsfrågorna går"] = pg.is_visible("#app") and any("/api/fortnox/progress" in u for u in reqs) and any("/api/notiser" in u for u in reqs)
    st, adm = pg.evaluate(P, ["GET", "/api/display/admin", None]); pid = adm["profiles"][0]["id"]

    # förhandsgranskning av en skärm i samma inloggning
    scr = ctx.new_page(); scr.on("pageerror", lambda e: errs.append(str(e)))
    sreq = []
    scr.on("request", lambda r: sreq.append(r.url) if "/api/display/data" in r.url else None)
    scr.goto(f"{B}/display?preview={pid}"); scr.wait_for_timeout(2500)
    chk["förhandsgranskningen visar skärmen som vanligt"] = scr.inner_text(".prev").strip().upper() == "FÖRHANDSGRANSKNING"

    # sessionen försvinner på servern (som när 12 timmar gått) – sidan vet inget om det
    pg.evaluate(P, ["POST", "/api/logout", None])
    chk["utan inloggning svarar förhandsgranskningen 401 (inte 403)"] = anon_status(f"/api/display/data?preview={pid}") == 401
    pg.wait_for_timeout(17000)   # Fortnox-indikatorn frågar var 15:e sekund
    chk["appen märker själv att inloggningen gått ut och visar inloggningen"] = pg.is_visible("#login") and not pg.is_visible("#app")
    chk["inloggningsrutan säger varför"] = "Inloggningen har gått ut" in pg.inner_text("#loginErr")
    n0 = len(reqs); pg.wait_for_timeout(20000)
    extra = [u for u in reqs[n0:] if "/api/fortnox/progress" in u or "/api/notiser" in u]
    chk["utloggad: Fortnox-indikatorn och notiserna frågar inte servern (20 s)"] = not extra
    if extra: print("anrop efter utloggning:", extra[:5])
    pg.click("#nBell") if pg.is_visible("#nBell") else None
    pg.wait_for_timeout(500)
    chk["utloggad: inga nya notisanrop"] = not [u for u in reqs[n0:] if "/api/notiser" in u]

    # skärmförhandsgranskningen säger att inloggningen gått ut och frågar sällan
    scr.reload(); scr.wait_for_timeout(2500)
    lab = scr.inner_text(".prev")
    chk["förhandsgranskningen säger att inloggningen gått ut"] = "inloggningen har gått ut" in lab.lower()
    k0 = len(sreq); scr.wait_for_timeout(8000)
    chk["förhandsgranskningen frågar inte om och om igen (8 s)"] = len(sreq) == k0

    # logga in igen: allt fungerar som förut, meddelandet försvinner
    pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
    pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(1500)
    chk["logga in igen: appen visas och meddelandet är borta"] = pg.is_visible("#app") and pg.inner_text("#loginErr").strip() == ""
    n1 = len(reqs); pg.wait_for_timeout(16500)
    chk["inloggad igen: Fortnox-indikatorn frågar som vanligt"] = any("/api/fortnox/progress" in u for u in reqs[n1:])
    pg.click("#nBell"); pg.wait_for_timeout(800)
    chk["inloggad igen: notiserna laddas"] = any("/api/notiser" in u for u in reqs[n1:]) and pg.is_visible("#nPanel")
    scr.reload(); scr.wait_for_timeout(2500)
    chk["förhandsgranskningen fungerar igen efter inloggning"] = scr.inner_text(".prev").strip().upper() == "FÖRHANDSGRANSKNING"

    # statusraden (alla sidor): utloggad → var 5:e minut, direkt vid fokus
    ctx2 = b.new_context(); sp = ctx2.new_page(); sp.on("pageerror", lambda e: errs.append(str(e)))
    sp.clock.install()
    st_req = []
    sp.on("request", lambda r: st_req.append(1) if "/api/systemstatus" in r.url else None)
    sp.goto(B + "/ringlista"); sp.wait_for_timeout(1500)
    a0 = len(st_req)
    sp.clock.run_for(130000); sp.wait_for_timeout(500)
    chk["statusraden utan inloggning: ingen fråga på 2 minuter"] = len(st_req) == a0
    sp.clock.run_for(180000); sp.wait_for_timeout(500)
    chk["statusraden utan inloggning: frågar igen efter 5 minuter"] = len(st_req) == a0 + 1
    sp.evaluate("window.dispatchEvent(new Event('focus'))"); sp.wait_for_timeout(500)
    chk["statusraden frågar direkt när fönstret får fokus"] = len(st_req) == a0 + 2

    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
