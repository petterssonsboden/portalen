"""Min arbetsyta, moduler och notiser – API- och UI-test (Playwright).
Kör mot en testkopia med admin-lösenord Admin12345 på port 8099 (se CLAUDE.md, Arbetssätt steg 2).
Skapar bara testdata i testkopians databas – aldrig något i Fortnox."""
from playwright.sync_api import sync_playwright
import os
TD=os.environ.get("PS_TEST_DIR","/tmp/r")
B="http://127.0.0.1:8099"
LOGIN="""async(c)=>{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify(c)});return r.status}"""
P="""async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
with sync_playwright() as p:
    b=p.chromium.launch(); errs=[]; ctx=b.new_context(viewport={"width":1400,"height":1000}); pg=ctx.new_page(); pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.on("dialog",lambda d:d.accept())
    pg.goto(B+"/?app=1"); print("login", pg.evaluate(LOGIN,{"username":"admin","password":"Admin12345"}))
    api=lambda m,u,body=None: pg.evaluate(P,[m,u,body])
    print("moduler", api("GET","/api/moduler")[1]["modules"][1]["enabled"], api("PUT","/api/moduler/sales",{"enabled":False})[1], api("PUT","/api/moduler/academy",{"enabled":True})[1])
    print("live off", api("PUT","/api/moduler/live",{"enabled":False})[0], api("GET","/api/display/data"))
    print("live on", api("PUT","/api/moduler/live",{"enabled":True})[0], api("GET","/api/display/data")[0])
    s,w=api("GET","/api/dev/workspace"); print("ws", s, w["kpi"], w["status"]["label"])
    print("req", api("POST","/api/dev/bestallningar",{"kind":"feature","title":"Visa kg per säljare","text":"På skärmen","priority":"normal"})[1],
          api("POST","/api/dev/bestallningar",{"kind":"bug","title":"Fel i rabatter","priority":"high","image":"data:image/png;base64,iVBORw0KGgo="})[1])
    r=api("GET","/api/dev/workspace")[1]["requests"]; print([(x["id"],x["title"],x["stage_sv"]) for x in r])
    api("PUT",f"/api/dev/bestallningar/{r[1]['id']}",{"move":"up"}); print([x["title"] for x in api("GET","/api/dev/workspace")[1]["requests"]])
    print("ai", api("POST",f"/api/dev/bestallningar/{r[0]['id']}/ai"))
    print("beslut", api("PUT","/api/dev/beslut/d-dev-connection",{"status":"chosen","choice":"A","comment":"Kör"})[1], api("PUT","/api/dev/beslut/nope",{"status":"chosen"})[0])
    print("test", api("POST","/api/dev/test/customers",{"result":"approved","comment":"Bra"})[1])
    print("notiser", [(n["title"],n["priority"]) for n in api("GET","/api/notiser")[1]["notes"]])
    print(open(os.path.join(TD,"claude-inbox.md")).read()[:900])
    pg.goto(B+"/admin/my-workspace"); pg.wait_for_timeout(2000); pg.screenshot(path="/tmp/ws1.png")
    pg.click("#t-budget [data-res='improve']"); pg.fill("#dText","Vill se kg också"); pg.click("#dSave"); pg.wait_for_timeout(1200)
    pg.click("#d-d-unattended [data-choice='2']"); pg.wait_for_timeout(1000)
    pg.fill("#rTitle","Exportera korder till Excel"); pg.click("#rSave"); pg.wait_for_timeout(1200)
    pg.screenshot(path="/tmp/ws2.png", full_page=True)
    pg.click("#seen"); pg.wait_for_timeout(1000); print("efter seen kpi", pg.evaluate("fetch('/api/dev/workspace').then(r=>r.json()).then(d=>d.kpi)"))
    pg.click(".mod[data-m='budget']"); pg.wait_for_timeout(300)
    pg2=ctx.new_page(); pg2.on("pageerror",lambda e:errs.append(str(e))); pg2.goto(B+"/"); pg2.wait_for_timeout(2500); print("startsida →", pg2.url)
    pg2.goto(B+"/?app=1"); pg2.wait_for_timeout(1500); pg2.click("#nBell"); pg2.wait_for_timeout(800); pg2.screenshot(path="/tmp/bell.png")
    mob=b.new_context(viewport={"width":390,"height":844}, storage_state=ctx.storage_state()).new_page(); mob.on("pageerror",lambda e:errs.append(str(e))); mob.goto(B+"/admin/my-workspace"); mob.wait_for_timeout(2000); mob.screenshot(path="/tmp/wsmob.png")
    pg.goto(B+"/admin/development"); pg.wait_for_timeout(2000); pg.locator("#mods").screenshot(path="/tmp/mods.png")
    anon=b.new_page(); anon.goto(B+"/admin/my-workspace"); anon.wait_for_timeout(1000); print("anon:", anon.inner_text("#body")[:50])
    print("anon api", anon.evaluate("fetch('/api/dev/workspace').then(r=>r.status)"))
    print("errs", errs); b.close()
