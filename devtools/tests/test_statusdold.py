"""Statusraden 1–5 (ps-status.js) i dold flik: frågar inte /api/systemstatus när fliken är dold (annan flik vald,
fönstret minimerat), frågar när fliken visas igen om svaret är äldre än 30 s, och startar aldrig två parallella
frågeslingor. Statusraden finns på appen och på 14 fristående sidor – testet kör appen (/) och plocklistan (/plocklista).
Bakgrund: nattpasset 2026-12-09 – Fortnox-indikatorn och notiserna slutade fråga i dold flik (test_doldflik.py);
statusraden var den återstående bakgrundsfrågan från flikar som ingen tittar på.
Mot testservern på port 8099. Klockan i webbläsaren styrs av testet (Playwright clock)."""
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8099"
chk = {}
HIDE = """h=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>h});
Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>h?'hidden':'visible'});
document.dispatchEvent(new Event('visibilitychange'))}"""

with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 1280, "height": 800}); pg = ctx.new_page()
    pg.on("pageerror", lambda e: errs.append(str(e)))
    reqs = []
    pg.on("request", lambda r: reqs.append(r.url) if "/api/systemstatus" in r.url else None)
    pg.clock.install()
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
    pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
    pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(1500)

    def adv(ms, step=1000):
        for _ in range(ms // step):
            pg.clock.run_for(step); pg.wait_for_timeout(20)
        pg.wait_for_timeout(300)

    def run(label):
        # sidan precis laddad: vänta ut första frågan
        adv(3000)
        chk[f"{label}: statusraden visas"] = pg.is_visible("#psStat")
        n = len(reqs); adv(125000)
        k = len(reqs) - n
        chk[f"{label}: synlig flik frågar varje minut (125 s → {k}, väntat 2)"] = k == 2

        pg.evaluate(HIDE, True); pg.wait_for_timeout(200)
        n = len(reqs); adv(300000)
        chk[f"{label}: dold flik – inga frågor på 5 minuter"] = len(reqs) == n
        if len(reqs) != n: print(label, "anrop medan fliken var dold:", len(reqs) - n)

        n = len(reqs); pg.evaluate(HIDE, False); pg.wait_for_timeout(1000)
        chk[f"{label}: visas igen – frågar direkt"] = len(reqs) - n == 1

        # snabba växlingar strax efter en fråga: inga extra frågor (svaret är färskt) och fortfarande en slinga
        n = len(reqs)
        for h in (True, False, True, False, True, False):
            pg.evaluate(HIDE, h); pg.wait_for_timeout(50)
        pg.wait_for_timeout(600)
        chk[f"{label}: snabba växlingar med färskt svar ger ingen extra fråga"] = len(reqs) == n
        n = len(reqs); adv(125000)
        k = len(reqs) - n
        chk[f"{label}: efter växlingar fortfarande en slinga (125 s → {k}, väntat 2)"] = k == 2

        # kort dold stund (< 30 s): ingen extra fråga när den visas; slingan fortsätter
        pg.evaluate(HIDE, True); adv(10000)
        n = len(reqs); pg.evaluate(HIDE, False); pg.wait_for_timeout(800)
        chk[f"{label}: dold 10 s – ingen extra fråga när den visas"] = len(reqs) == n

        pg.click("#psStat"); pg.wait_for_timeout(300)
        chk[f"{label}: klick visar detaljerna"] = pg.is_visible("#psStatP")
        pg.click("#psStat"); pg.wait_for_timeout(200)

    run("Appen")
    pg.goto(B + "/plocklista"); pg.wait_for_timeout(800)
    run("Plocklistan")

    # sida som laddas i en dold flik: ingen fråga förrän den visas
    pg2 = ctx.new_page(); reqs2 = []
    pg2.on("pageerror", lambda e: errs.append(str(e)))
    pg2.on("request", lambda r: reqs2.append(r.url) if "/api/systemstatus" in r.url else None)
    pg2.add_init_script("""Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});""")
    pg2.goto(B + "/plocklista"); pg2.wait_for_timeout(1500)
    chk["öppnad i dold flik: ingen fråga"] = len(reqs2) == 0
    pg2.evaluate(HIDE, False); pg2.wait_for_timeout(1200)
    chk["öppnad i dold flik: frågar när den visas och statusraden syns"] = len(reqs2) == 1 and pg2.is_visible("#psStat")

    # utloggad flik: frågar inte oftare än förut (var 5:e minut), och klick ger högst en fråga 2 s efter sista klicket
    ctx3 = b.new_context(viewport={"width": 1280, "height": 800}); pg3 = ctx3.new_page(); reqs3 = []
    pg3.on("pageerror", lambda e: errs.append(str(e)))
    pg3.on("request", lambda r: reqs3.append(r.url) if "/api/systemstatus" in r.url else None)
    pg3.clock.install()
    pg3.goto(B + "/?app=1"); pg3.wait_for_timeout(1200)
    n = len(reqs3)
    for _ in range(240):
        pg3.clock.run_for(1000); pg3.wait_for_timeout(10)
    pg3.wait_for_timeout(300)
    chk[f"utloggad: inga frågor på 4 minuter utan klick ({len(reqs3) - n})"] = len(reqs3) == n
    n = len(reqs3)
    for sel in ("#loginForm [name=username]", "#loginForm [name=password]", "#loginForm [name=username]"):
        pg3.click(sel); pg3.clock.run_for(500); pg3.wait_for_timeout(30)
    for _ in range(5):
        pg3.clock.run_for(1000); pg3.wait_for_timeout(30)
    pg3.wait_for_timeout(300)
    chk[f"utloggad: tre klick i följd → en fråga ({len(reqs3) - n})"] = len(reqs3) - n == 1
    ctx3.close()

    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
