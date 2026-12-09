"""Dold flik: Fortnox-indikatorn och notiserna frågar inte servern när fliken är dold (annan flik vald, fönstret minimerat),
och frågar direkt när fliken visas igen. Bakgrund: produktionens logg 2026-12-08 15:00 – 2026-12-09 05:00 – tre öppna flikar
per dator (192.168.50.1 och servern själv) frågade /api/fortnox/progress var 16:e sekund hela natten, ca 1 300 rader i timmen.
Ingen hämtning hade fastnat (svaren var vanliga 200/401) – det var vanlig bakgrundsfrågning från flikar som ingen tittade på.
Mot testservern på port 8099. Klockan i webbläsaren styrs av testet (Playwright clock), så testet tar några sekunder."""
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
    pg.on("request", lambda r: reqs.append(r.url) if ("/api/fortnox/progress" in r.url or "/api/notiser" in r.url) else None)
    pg.clock.install()
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
    pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
    pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(1500)

    def adv(ms, step=1000):
        for _ in range(ms // step):
            pg.clock.run_for(step); pg.wait_for_timeout(25)
        pg.wait_for_timeout(300)

    def count(since, what):
        return len([u for u in reqs[since:] if what in u])

    adv(5000)
    chk["inloggad: appen visas"] = pg.is_visible("#app")
    n = len(reqs); adv(62000)
    fx, no = count(n, "/api/fortnox/progress"), count(n, "/api/notiser")
    chk[f"synlig flik: Fortnox-indikatorn frågar var 15:e sekund (62 s → {fx}, väntat 4)"] = 3 <= fx <= 5
    chk[f"synlig flik: notiserna frågas varje minut (62 s → {no}, väntat 1)"] = no == 1

    # fliken döljs (annan flik vald / fönstret minimerat)
    pg.evaluate(HIDE, True); pg.wait_for_timeout(300)
    n = len(reqs); adv(180000)
    chk["dold flik: inga frågor till servern på 3 minuter"] = len(reqs) == n
    if len(reqs) != n: print("anrop medan fliken var dold:", reqs[n:][:5])

    # fliken visas igen: direkt en fråga av varje
    n = len(reqs); pg.evaluate(HIDE, False); pg.wait_for_timeout(1200)
    chk["visas igen: Fortnox-indikatorn frågar direkt"] = count(n, "/api/fortnox/progress") == 1
    chk["visas igen: notiserna frågas direkt"] = count(n, "/api/notiser") == 1

    # växla flera gånger fort – får inte starta flera parallella frågeslingor
    for h in (True, False, True, False, True, False):
        pg.evaluate(HIDE, h); pg.wait_for_timeout(60)
    pg.wait_for_timeout(800)
    n = len(reqs); adv(62000)
    fx = count(n, "/api/fortnox/progress")
    chk[f"efter snabba växlingar: fortfarande en slinga (62 s → {fx}, väntat 4)"] = 3 <= fx <= 5

    # notispanelen fungerar som vanligt
    n = len(reqs); pg.click("#nBell"); pg.wait_for_timeout(800)
    chk["klockan 🔔 öppnar notiserna och hämtar dem"] = pg.is_visible("#nPanel") and count(n, "/api/notiser") >= 1

    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
