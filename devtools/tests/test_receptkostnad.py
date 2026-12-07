"""Recepturkostnad för alla recept som PDF-underlag (/recipe-costs.html, /api/rec/kostnader) – mot testservern (port 8099).
Kontrollerar: bara admin får siffrorna, sidan räknar som receptets kostnadskalkyl (recipecalc.js), filter/sortering/råvarurader
fungerar, knappen finns i receptlistan för admin, och sidan går att spara som PDF utan JS-fel."""
import sys
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 1500, "height": 900}); pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    meta = A("GET", "/api/rec/meta")[1]
    ings = [i for i in meta["ingredients"] if i.get("price")][:2]
    if len(ings) < 2:   # testdatabasen saknar priser: sätt två
        ings = meta["ingredients"][:2]
        for i, pr in zip(ings, (40, 10)): A("PUT", f"/api/rec/ingredients/{i['id']}", {"price": pr})
        meta = A("GET", "/api/rec/meta")[1]; ings = [next(x for x in meta["ingredients"] if x["id"] == i["id"]) for i in ings]
    p1, p2 = float(ings[0]["price"]), float(ings[1]["price"])
    st, r = A("POST", "/api/rec/recipes", {"name": "Zz Kostnadstest PDF", "batch_weight": 100, "reduction": 10, "work_cost": 5, "pack_cost": 2, "casing_cost": 1.5, "margin": 20,
                                           "groups": [], "lines": [{"ingredient_id": ings[0]["id"], "weight": 60}, {"ingredient_id": ings[1]["id"], "weight": 40}]})
    chk["testrecept skapat"] = st in (200, 201) and r and r.get("id")
    raw = (60 * p1 + 40 * p2) / 90.0; cost = raw + 5 + 2 + 1.5; price = cost + 20
    st, d = A("GET", "/api/rec/kostnader")
    mine = next((x for x in (d or {}).get("recipes", []) if x["name"] == "Zz Kostnadstest PDF"), None)
    chk["admin får alla recept med kostnadsfält och rader"] = st == 200 and mine is not None and mine["work_cost"] == 5 and len(mine["lines"]) == 2 and len(d["recipes"]) >= 1
    A("PUT", f"/api/rec/recipes/{r['id']}/hidden", {"hidden": True}) if False else None
    sv = lambda v, n=2: f"{v:,.{n}f}".replace(",", " ").replace(".", ",").replace(" ", " ")
    pg.goto(B + "/recipe-costs.html"); pg.wait_for_timeout(2500)
    row = pg.locator("tbody tr", has_text="Zz Kostnadstest PDF").first
    cells = [c.replace(" ", " ") for c in row.locator("td").all_inner_texts()] if row.count() else []
    chk["sidan visar receptet med råvaror, självkostnad, pris och marginal % som i kalkylen"] = len(cells) == 10 and cells[1] == sv(raw) and cells[6] == sv(cost) and cells[8] == sv(price) and cells[9].startswith(sv(20 / price * 100, 1))
    if len(cells) == 10 and not chk["sidan visar receptet med råvaror, självkostnad, pris och marginal % som i kalkylen"]: print(cells, sv(raw), sv(cost), sv(price))
    n_all = pg.locator("tbody tr").count()
    pg.check("#det"); pg.wait_for_timeout(300)
    chk["råvarurader kan visas under varje recept"] = pg.locator("tbody tr.sub").count() >= 2 and ings[0]["name"] in pg.inner_text("tbody")
    pg.uncheck("#det"); pg.select_option("#sort", "cost"); pg.wait_for_timeout(300)
    chk["sortering på självkostnad ändrar inte antalet rader"] = pg.locator("tbody tr").count() == n_all
    pg.select_option("#sort", "group"); pg.wait_for_timeout(300)
    chk["sortering på grupp ger grupprubriker"] = pg.locator("tbody tr.grp").count() >= 1
    pdf = pg.pdf(path="/tmp/recepturkostnad_test.pdf", format="A4", landscape=True)
    chk["sidan går att spara som PDF"] = len(pdf) > 5000 and pdf[:4] == b"%PDF"
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(2000)
    pg.evaluate("()=>{const e=document.querySelector('[data-view=\"recipes\"]'); e&&e.click()}"); pg.wait_for_timeout(1500)
    chk["knappen Recepturkostnad (PDF) finns i receptlistan för admin"] = pg.locator("#rCostPdf").count() == 1 and "hidden" not in (pg.locator("#rCostPdf").get_attribute("class") or "")
    # användare utan adminbehörighet: inga kostnader
    g = A("POST", "/api/permgroups", {"name": "Kostnadstest receptläsare", "perms": ["rec_view"]})[1]["id"]
    A("POST", "/api/users", {"username": "kosttest", "display_name": "Kost Test", "password": "Kosttest12345", "group_ids": [g]})
    p2g = b.new_context().new_page(); p2g.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2g.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "kosttest", "password": "Kosttest12345"}); A2("POST", "/api/me/password", {"old": "Kosttest12345", "new": "Kosttest123456"})
    st2, d2 = A2("GET", "/api/rec/kostnader")
    chk["den som inte är admin får inga kostnader (403)"] = st2 == 403 and "recipes" not in (d2 or {})
    p2g.goto(B + "/recipe-costs.html"); p2g.wait_for_timeout(1500)
    chk["sidan visar bara felmeddelande för den som inte är admin"] = p2g.locator("tbody tr").count() == 0 and "administrat" in p2g.inner_text("#page").lower()
    A("DELETE", f"/api/rec/recipes/{r['id']}")
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
