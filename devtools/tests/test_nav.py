"""Gemensam meny (ps-nav.js) på alla sidor: grupperad, sökbar, visar bara det användaren har behörighet till. Server på port 8099."""
import os, re
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
chk = {}
pages = [f for f in os.listdir(os.path.join(SRC, "static")) if f.endswith(".html")]
with_menu = [f for f in pages if "ps-nav.js" in open(os.path.join(SRC, "static", f), encoding="utf-8").read()]
chk["menyn finns på alla arbetssidor men inte på skärmvyer och utskrifter"] = {"index.html", "ringlista.html", "profit.html", "control.html", "haccp.html", "prognos.html", "ordermejl.html", "forsaljning.html", "ledning.html", "budget.html", "quality.html", "development.html", "workspace.html"} <= set(with_menu) and not {"display.html", "skylt.html", "recipe-print.html"} & set(with_menu)
js = open(os.path.join(SRC, "static", "ps-nav.js"), encoding="utf-8").read()
srv = open(os.path.join(SRC, "server.py"), encoding="utf-8").read()
views = set(re.findall(r'data-view="(\w+)"', open(os.path.join(SRC, "static", "index.html"), encoding="utf-8").read()))
links = re.findall(r'\["[^"]+", (A \+ "(\w+)"|"(/[^"]*)"), "([^"]+)"', js)
chk["alla menyval pekar på en flik eller sida som finns"] = len(links) >= 30 and all((v in views) if v else ((p.split("#")[1] in views) if p.startswith("/?app=1&open=") else (p.split("#")[0] in srv or p.split("#")[0] == "/ringlista")) for _, v, p, _ in links)
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    pg.goto(B + "/admin/kontrollcenter"); pg.wait_for_timeout(1800)
    chk["knappen Meny ligger först i sidhuvudet"] = pg.evaluate("document.querySelector('.ps-head').firstElementChild.id") == "psNavB"
    pg.click("#psNavB"); pg.wait_for_timeout(400)
    txt = pg.inner_text("#psNavL")
    chk["admin ser alla grupper"] = all(g.upper() in txt.upper() for g in ("Start", "Lager", "Recept", "Sälj", "Ekonomi och ledning", "Kvalitet", "Systemadministration"))
    pg.goto(B + "/admin/system"); pg.wait_for_timeout(1500); st0 = pg.inner_text("body")
    chk["Systemadministration: en samlad sida med Fortnox, användare, behörigheter, e-post, AI och skärmar"] = all(x in st0 for x in ("Fortnox", "Användare", "Behörigheter", "E-post", "AI-inställningar", "Skärmar och mål", "Drift och omstart")) and pg.locator("a.it").count() >= 15
    pg.fill("#q", "smtp"); pg.wait_for_timeout(300)
    chk["Systemadministration: sökningen hittar e-postinställningarna på ordet smtp"] = pg.locator("a.it").count() == 1 and "E-post" in pg.inner_text("a.it")
    pg.click("a.it"); pg.wait_for_timeout(3000)
    chk["Systemadministration: länken E-post öppnar e-postinställningarna direkt"] = pg.evaluate("document.querySelector('#dlgMailSet').open") is True
    pg.goto(B + "/admin/system"); pg.wait_for_timeout(1000); pg.fill("#q", "celsiview"); pg.wait_for_timeout(300)
    chk["Systemadministration: sökningen hittar Celsiview (temperatur) under Integrationer"] = pg.locator("a.it").count() == 1 and "Celsiview" in pg.inner_text("a.it")
    pg.click("a.it"); pg.wait_for_timeout(3000)
    chk["Systemadministration: länken Celsiview öppnar dialogen med API-nycklarna direkt"] = pg.evaluate("document.querySelector('#dlgSkylt').open") is True
    pg.goto(B + "/?app=1&open=ai#insights"); pg.wait_for_timeout(5000)
    chk["Systemadministration: länken AI-inställningar öppnar AI-rutan direkt"] = pg.evaluate("document.querySelector('#dlgInSet').open") is True
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(1500)
    chk["Fortnox, Användare och Skärmar & mål visas inte längre i flikraden"] = not any(pg.is_visible(f'#tabs button[data-view="{v}"]') for v in ("fortnox", "users", "screens")) and pg.is_visible("#sysLink")
    pg.goto(B + "/?app=1#fortnox"); pg.wait_for_timeout(1500)
    chk["…men sidorna öppnas som förut från Systemadministrationen (#fortnox)"] = pg.is_visible("#view-fortnox")
    pg.goto(B + "/admin/kontrollcenter"); pg.wait_for_timeout(1500); pg.click("#psNavB"); pg.wait_for_timeout(400)
    chk["sidan man står på är markerad"] = pg.locator("#psNavL a.cur").count() == 1 and "Kontrollcenter" in pg.inner_text("#psNavL a.cur")
    pg.fill("#psNavQ", "pris"); pg.wait_for_timeout(300)
    chk["sökning filtrerar"] = "Priser" in pg.inner_text("#psNavL") and "HACCP" not in pg.inner_text("#psNavL")
    pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
    chk["Enter öppnar första träffen – fliken Priser i appen"] = pg.url.endswith("/?app=1#prices") and pg.locator("#tabs button.on").inner_text().strip() == "Priser"
    chk["knappen finns i appens sidhuvud"] = pg.evaluate("document.querySelector('#app .hbar').firstElementChild.id") == "psNavB"
    pg.keyboard.press("Control+k"); pg.wait_for_timeout(400)
    chk["Ctrl+K öppnar menyn och visar Senast använda"] = pg.is_visible("#psNavP") and "SENAST ANVÄNDA" in pg.inner_text("#psNavL").upper()
    pg.fill("#psNavQ", "kunder"); pg.wait_for_timeout(300); pg.locator("#psNavL a", has_text=re.compile(r"^Kunder")).first.click(); pg.wait_for_timeout(1800)
    chk["byte till flik i en annan del (Lager → Sälj/Kunder) utan omladdning"] = pg.url.endswith("#customers") and "Kunder" in pg.locator("#tabs button.on").inner_text()
    pg.keyboard.press("Control+k"); pg.wait_for_timeout(300); pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
    chk["Esc stänger"] = not pg.is_visible("#psNavP")
    pg.screenshot(path="/tmp/nav_app.png"); pg.keyboard.press("Control+k"); pg.wait_for_timeout(400); pg.screenshot(path="/tmp/nav_open.png")
    g = A("POST", "/api/permgroups", {"name": "Inventerare (menytest)", "perms": ["stock_view", "count_always"]})[1]["id"]
    A("POST", "/api/users", {"username": "navtest", "display_name": "Nav Test", "password": "Navtest12345", "group_ids": [g]})
    p2 = b.new_context(viewport={"width": 420, "height": 800}).new_page(); p2.on("pageerror", lambda e: errs.append(str(e)))
    p2.goto(B + "/?app=1"); p2.evaluate(P, ["POST", "/api/login", {"username": "navtest", "password": "Navtest12345"}]); p2.evaluate(P, ["POST", "/api/me/password", {"old": "Navtest12345", "new": "Navtest123456"}])
    p2.goto(B + "/?app=1"); p2.wait_for_timeout(2500); p2.click("#psNavB"); p2.wait_for_timeout(400)
    t2 = p2.inner_text("#psNavL")
    chk["inventerare ser bara det de får öppna"] = "Lager" in t2 and not any(x in t2 for x in ("Lönsamhet", "Användare", "HACCP", "Priser", "Ringlista"))
    chk["menyn ryms på en mobilskärm"] = p2.evaluate("document.querySelector('#psNavP').getBoundingClientRect().width") <= 420
    p2.screenshot(path="/tmp/nav_mobile.png")
    # Ljust och mörkt läge: ljust är standard, bytet görs i menyn och sparas i webbläsaren
    p3 = b.new_context(viewport={"width": 1300, "height": 900}).new_page(); p3.on("pageerror", lambda e: errs.append(str(e)))
    p3.goto(B + "/?app=1"); p3.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
    bg = lambda: p3.evaluate("getComputedStyle(document.body).backgroundColor")
    p3.goto(B + "/admin/development#drift"); p3.wait_for_timeout(1800)
    p3.evaluate("window.scrollTo(0, 0)"); p3.wait_for_timeout(300); hid = p3.locator("#psTop").count() == 1 and not p3.locator("#psTop").is_visible()
    p3.evaluate("document.body.style.minHeight='4000px'; window.scrollTo(0, 2500)"); p3.wait_for_timeout(400); vis = p3.locator("#psTop").is_visible()
    p3.locator("#psTop").click(); p3.wait_for_timeout(1200)
    chk["Till toppen: knappen syns först när man rullat ned (t.ex. Drift och omstart) och tar en till toppen"] = hid and vis and p3.evaluate("window.pageYOffset") < 5 and not p3.locator("#psTop").is_visible()
    p3.goto(B + "/admin/prognos"); p3.wait_for_timeout(1200)
    chk["tema: ljust är standard på de fristående sidorna"] = p3.evaluate("document.documentElement.dataset.theme") == "light" and bg() == "rgb(244, 242, 236)"
    p3.click("#psNavB"); p3.wait_for_timeout(200); chk["tema: knappen i menyn erbjuder mörkt läge"] = "Mörkt" in p3.inner_text("#psNavT")
    p3.click("#psNavT"); p3.wait_for_timeout(200)
    chk["tema: ett tryck byter till mörkt direkt"] = bg() == "rgb(16, 23, 34)" and "Ljust" in p3.inner_text("#psNavT")
    p3.goto(B + "/?app=1"); p3.wait_for_timeout(1500)
    chk["tema: valet följer med till huvudsidan"] = p3.evaluate("document.documentElement.dataset.theme") == "dark" and p3.evaluate("getComputedStyle(document.documentElement).backgroundColor") == "rgb(16, 23, 34)"
    p3.goto(B + "/admin/ledning"); p3.wait_for_timeout(1200); chk["tema: sidor med egna färger följer med (Ledning)"] = bg() == "rgb(16, 23, 34)"
    p3.evaluate("localStorage.setItem('ps_theme','light')"); p3.reload(); p3.wait_for_timeout(1200)
    chk["tema: Ledning blir ljus och menyknappen ligger i sidhuvudet"] = bg() == "rgb(244, 242, 236)" and p3.evaluate("document.querySelector('.wrap > header').firstElementChild.id") == "psNavB"
    chk["tema: skärmvyerna påverkas inte"] = all("ps_theme" not in open(os.path.join(SRC, "static", f), encoding="utf-8").read() for f in ("display.html", "skylt.html"))
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
