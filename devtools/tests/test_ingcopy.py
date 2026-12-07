"""Kopiera ingrediens: knappen Kopiera i ingrediensdialogen skapar en NY ingrediens med samma uppgifter; originalet ändras inte."""
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
import time
NAME = "Kopietest Original %d" % (time.time() % 100000)
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    meta = A("GET", "/api/rec/meta")[1]
    ings = meta["ingredients"]; grp = meta["ingredient_groups"][0]["id"]
    st, src = A("POST", "/api/rec/ingredients", {"name": NAME, "group_id": grp, "is_meat": True, "price": 42.5, "protein": 17.5, "fat": 9, "allergens": ["mjolk"], "decl_name": "testkött"})
    chk["testingrediensen skapades"] = st == 201
    n0 = len(A("GET", "/api/rec/meta")[1]["ingredients"])
    pg.goto(B + "/?app=1#ingredients"); pg.reload(); pg.wait_for_timeout(2500)
    pg.select_option("#iFilter", ""); pg.fill("#iQ", NAME)
    pg.wait_for_timeout(500)
    pg.locator("#iTable tbody tr", has_text=NAME).first.click(); pg.wait_for_timeout(600)
    chk["knappen Kopiera finns när man öppnar en ingrediens"] = pg.locator("#ingCopy").is_visible()
    pg.click("#ingCopy"); pg.wait_for_timeout(400)
    f = lambda n: pg.input_value(f"#ingForm [name={n}]")
    chk["dialogen blir en ny ingrediens med samma uppgifter"] = pg.inner_text("#ingTitle") == "Ny ingrediens" and f("name") == NAME + " (kopia)" and f("protein").replace(",", ".") in ("17.5", "17.50") and f("decl_name") == "testkött"
    chk["det står att originalet inte ändras, och Ta bort/Kopiera är dolda"] = "Originalet ändras inte" in pg.inner_text("#ingUsed") and not pg.locator("#ingCopy").is_visible() and not pg.locator("#ingDel").is_visible()
    chk["inget är sparat förrän man trycker Spara"] = len(A("GET", "/api/rec/meta")[1]["ingredients"]) == n0
    pg.fill("#ingForm [name=name]", "Kopietest Ny"); pg.fill("#ingForm [name=fat]", "12")
    pg.click("#ingForm button.primary"); pg.wait_for_timeout(1500)
    lst = A("GET", "/api/rec/meta")[1]["ingredients"]; after = {i["name"]: i for i in lst}
    chk["en ny ingrediens finns, med kopierade och ändrade värden"] = len(lst) == n0 + 1 and "Kopietest Ny" in after and after["Kopietest Ny"]["protein"] == 17.5 and after["Kopietest Ny"]["fat"] == 12 and after["Kopietest Ny"]["is_meat"]
    chk["originalet är oförändrat"] = after[NAME]["fat"] == 9 and after[NAME]["id"] == src["id"] and after["Kopietest Ny"]["id"] != src["id"]
    pg.locator("#iNew").click(); pg.wait_for_timeout(400)
    chk["Kopiera visas inte för en helt ny ingrediens"] = not pg.locator("#ingCopy").is_visible()
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
