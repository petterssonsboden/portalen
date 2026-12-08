"""Ändringsförslag på artiklar – API- och UI-test (Playwright) mot testkopia på port 8099 (admin/Admin12345, se run_tests.py).
Personalen föreslår nytt namn, art.nr, leverantör eller plats. Inget ändras förrän den som administrerar lagret godkänner.
Skapar bara testdata i testkopian."""
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    adm = b.new_context(viewport={"width": 1400, "height": 1000}).new_page(); adm.on("pageerror", lambda e: errs.append(str(e))); adm.on("dialog", lambda d: d.accept("Stämmer inte"))
    adm.goto(B + "/?app=1")
    A = lambda m, u, body=None: adm.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    gid = A("POST", "/api/permgroups", {"name": "Inventerare (förslagstest)", "perms": ["stock_view", "count_always"]})[1]["id"]
    A("POST", "/api/users", {"username": "invtest", "display_name": "Inga Inventerare", "password": "Invent12345", "group_ids": [gid]})
    cat = A("GET", "/api/categories")[1][0]["id"]
    it = A("POST", "/api/items", {"name": "Förslagstest Salt", "category_id": cat, "article_no": "A-1", "supplier": "Gammal AB", "location": "Hylla 1", "unit": "kg", "price": 1})[1]
    iid = it["id"]

    inv = b.new_context(viewport={"width": 1100, "height": 1000}).new_page(); inv.on("pageerror", lambda e: errs.append(str(e)))
    inv.goto(B + "/?app=1")
    I = lambda m, u, body=None: inv.evaluate(P, [m, u, body])
    I("POST", "/api/login", {"username": "invtest", "password": "Invent12345"}); I("POST", "/api/me/password", {"old": "Invent12345", "new": "Invent123456"})
    chk["inventerare får inte ändra artikeln direkt"] = I("PUT", f"/api/items/{iid}", {"name": "Hack"})[0] == 403
    chk["tomt förslag avvisas"] = I("POST", f"/api/items/{iid}/forslag", {"name": "Förslagstest Salt"})[0] == 400
    st, pr = I("POST", f"/api/items/{iid}/forslag", {"name": "Förslagstest Havssalt", "supplier": "Ny Leverantör AB", "location": "Hylla 7", "article_no": "A-1", "comment": "står så på säcken"})
    chk["förslag sparas med gammalt och nytt"] = st == 200 and pr["changes"]["name"] == {"old": "Förslagstest Salt", "new": "Förslagstest Havssalt"} and "article_no" not in pr["changes"]
    cur = [x for x in A("GET", "/api/items?q=Förslagstest")[1] if x["id"] == iid][0]
    chk["inget ändras före godkännande"] = cur["name"] == "Förslagstest Salt" and cur["supplier"] == "Gammal AB" and len(cur.get("props") or []) == 1
    chk["admin ser antalet väntande"] = A("GET", "/api/status")[1].get("item_proposals") == 1
    chk["inventerare får inte godkänna"] = I("POST", f"/api/artikelforslag/{pr['id']}/beslut", {"approve": True})[0] == 403
    chk["notis till den som administrerar lagret"] = any("ändringsförslag" in n["title"] for n in A("GET", "/api/notiser")[1]["notes"])

    # UI: inventeraren ser sitt väntande förslag, admin ser filtret och godkänner delar
    inv.goto(B + "/?app=1"); inv.wait_for_timeout(1500)
    inv.fill("#q", "Förslagstest"); inv.wait_for_timeout(900)
    inv.click(f"tr[data-id='{iid}']"); inv.wait_for_timeout(900)
    chk["inventeraren ser att förslaget väntar"] = "väntar på godkännande" in inv.inner_text("#adjProp") and inv.is_visible("#propAsk")
    inv.screenshot(path="/tmp/itemprop_staff.png")
    adm.goto(B + "/?app=1"); adm.wait_for_timeout(1500)
    chk["admin: filtret Ändringsförslag visas"] = adm.is_visible("#propChip") and adm.inner_text("#propN") == "1"
    adm.click("#propChip"); adm.wait_for_timeout(900)
    chk["filtret visar bara artiklar med förslag"] = adm.locator("#view-stock tr[data-id]").count() == 1
    adm.click(f"tr[data-id='{iid}'] .c-main"); adm.wait_for_timeout(900)
    if not adm.is_visible("#adjProp .propbox"):  # admin öppnar ibland redigeringsdialogen – öppna saldodialogen
        adm.keyboard.press("Escape"); adm.evaluate(f"openAdjust(state.items.find(x=>x.id==={iid}))"); adm.wait_for_timeout(700)
    chk["admin ser gammalt → nytt"] = "Havssalt" in adm.inner_text("#adjProp") and adm.locator("#adjProp [data-pf]").count() == 3
    adm.screenshot(path="/tmp/itemprop_admin.png")
    adm.uncheck("#adjProp [data-pf='supplier']"); adm.click("#adjProp [data-pok]"); adm.wait_for_timeout(1500)
    cur = [x for x in A("GET", "/api/items?q=Förslagstest")[1] if x["id"] == iid][0]
    chk["godkänt: namn och plats ändrade, leverantören lämnad"] = cur["name"] == "Förslagstest Havssalt" and cur["location"] == "Hylla 7" and cur["supplier"] == "Gammal AB" and not cur.get("props")
    hist = A("GET", f"/api/items/{iid}/history")[1]
    chk["ändringen loggas med vem som föreslog"] = any(h["kind"] == "ändrad" and "Inga Inventerare" in h["comment"] and "Havssalt" in h["comment"] for h in hist)
    chk["redan avgjort förslag kan inte godkännas igen"] = A("POST", f"/api/artikelforslag/{pr['id']}/beslut", {"approve": True})[0] == 409

    # avslag och ångra
    p2 = I("POST", f"/api/items/{iid}/forslag", {"article_no": "B-2"})[1]
    p2b = I("POST", f"/api/items/{iid}/forslag", {"article_no": "B-3"})[1]
    chk["nytt förslag från samma person ersätter det väntande"] = p2b["id"] == p2["id"] and p2b["changes"]["article_no"]["new"] == "B-3"
    chk["avslag ändrar inget"] = A("POST", f"/api/artikelforslag/{p2['id']}/beslut", {"approve": False, "note": "fel nummer"})[0] == 200 and \
        [x for x in A("GET", "/api/items?q=Förslagstest")[1] if x["id"] == iid][0]["article_no"] == "A-1"
    mine = I("GET", "/api/artikelforslag")[1]
    chk["den som föreslog ser besluten och anledningen"] = [x["status"] for x in mine["decided"]][:2] == ["rejected", "approved"] and mine["decided"][0]["decide_note"] == "fel nummer"
    p3 = I("POST", f"/api/items/{iid}/forslag", {"supplier": "Tredje AB"})[1]
    chk["ångra eget förslag"] = I("DELETE", f"/api/artikelforslag/{p3['id']}")[0] == 200 and A("GET", "/api/status")[1].get("item_proposals") == 0
    # egen behörighet: godkänna utan att administrera lagret (och utan att se priser)
    g2 = A("POST", "/api/permgroups", {"name": "Produktionschef (förslagstest)", "perms": ["stock_view", "count_always", "item_approve"]})[1]["id"]
    A("POST", "/api/users", {"username": "chefptest", "display_name": "Pia Produktionschef", "password": "Chef12345", "group_ids": [g2]})
    ch = b.new_context(viewport={"width": 1100, "height": 1000}).new_page(); ch.on("pageerror", lambda e: errs.append(str(e)))
    ch.goto(B + "/?app=1")
    C = lambda m, u, body=None: ch.evaluate(P, [m, u, body])
    C("POST", "/api/login", {"username": "chefptest", "password": "Chef12345"}); C("POST", "/api/me/password", {"old": "Chef12345", "new": "Chef123456"})
    p4 = I("POST", f"/api/items/{iid}/forslag", {"supplier": "Fjärde AB"})[1]
    own = C("POST", f"/api/items/{iid}/forslag", {"article_no": "C-9"})[1]
    chk["egen behörighet: kan inte godkänna sitt eget förslag"] = C("POST", f"/api/artikelforslag/{own['id']}/beslut", {"approve": True})[0] == 403
    C("DELETE", f"/api/artikelforslag/{own['id']}")
    chk["egen behörighet: ser antalet och får inte ändra artikeln direkt"] = C("GET", "/api/status")[1].get("item_proposals") == 1 and C("PUT", f"/api/items/{iid}", {"name": "Hack"})[0] == 403
    ch.goto(B + "/?app=1"); ch.wait_for_timeout(1500)
    chk["egen behörighet: filtret syns"] = ch.is_visible("#propChip")
    chk["egen behörighet: godkänner andras förslag"] = C("POST", f"/api/artikelforslag/{p4['id']}/beslut", {"approve": True})[0] == 200 and \
        [x for x in C("GET", "/api/items?q=Förslagstest")[1] if x["id"] == iid][0]["supplier"] == "Fjärde AB"
    chk["egen behörighet: ser inga priser"] = "price" not in [x for x in C("GET", "/api/items?q=Förslagstest")[1] if x["id"] == iid][0]
    chk["Administrera lagret ger godkännandet automatiskt"] = "item_approve" in A("GET", "/api/me")[1]["perms"]
    chk["borttagsförslag finns kvar som förut"] = I("POST", f"/api/items/{iid}/remove-request", {"reason": "test"})[0] == 200
    # genväg till behörigheterna (flikraden rullar i sidled och gömde Användare)
    adm.goto(B + "/?app=1"); adm.wait_for_timeout(1500)
    chk["genvägen Systemadministration syns för admin (Behörigheter, Fortnox och Användare ligger där sedan 2026-12-08)"] = adm.is_visible("#sysLink") and not inv.is_visible("#sysLink") and not adm.is_visible("#usersBtn") and not adm.is_visible('#tabs button[data-view="fortnox"]') and not adm.is_visible('#tabs button[data-view="users"]')
    adm.goto(B + "/?app=1#users"); adm.wait_for_timeout(1500)
    chk["adressen #users öppnar behörighetsöversikten"] = adm.is_visible("#permMatrix table") and adm.locator("#permMatrix [data-pmk='item_approve']").count() >= 1
    adm.screenshot(path="/tmp/users_shortcut.png")
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "FEL  ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
