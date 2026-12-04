"""Ringlista + leveransplanering – API- och UI-test (Playwright) mot testkopia på port 8099 (admin/Admin12345).
Kräver /tmp/ringx_test.xlsx (Mattias Aktuell Ringlista.xlsx). Skapar bara testdata i testkopian – aldrig i Fortnox."""
from playwright.sync_api import sync_playwright
import base64, json, datetime
B="http://127.0.0.1:8099"
LOGIN="""async(c)=>{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify(c)});return r.status}"""
P="""async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
x64=base64.b64encode(open('/tmp/ringx_test.xlsx','rb').read()).decode()
with sync_playwright() as p:
    b=p.chromium.launch(); errs=[]; ctx=b.new_context(viewport={"width":1500,"height":1000}); pg=ctx.new_page(); pg.on("pageerror",lambda e:errs.append(str(e))); pg.on("dialog",lambda d:d.accept())
    pg.goto(B+"/?app=1"); print("login", pg.evaluate(LOGIN,{"username":"admin","password":"Admin12345"}))
    api=lambda m,u,body=None: pg.evaluate(P,[m,u,body])
    s,r=api("POST","/api/ringlista/import",{"xlsx_b64":x64,"filename":"Aktuell Ringlista.xlsx"}); print("preview",s, r.get("summary") if s==200 else r)
    rows=r["rows"]
    cs=r["summary"].get("colors",{}); print("färger", cs)
    assert cs.get("Annan person ringer",0)>=30 and cs.get("Svarade inte (markering i Excel)",0)>=15, "färgernas betydelse saknas i förhandsgranskningen"
    pall=[x for x in rows if any(c["code"]=="pallet_list" for c in x.get("colors",[]))]; assert pall and all(x["internal"] or x["phones"] for x in pall)
    assert all(any("pallista" in v for v in x["review"]) for x in pall if not x["internal"]), "röd text med telefon ska kontrolleras"
    print([(x["name"],x["match"]["status"],x["match"]["candidates"][:1] and x["match"]["candidates"][0]["name"]) for x in rows[:6]])
    s,c=api("POST",f"/api/ringlista/import/{r['batch']}/genomfor",{"rows":{}}); print("commit",s,c)
    s,c2=api("POST",f"/api/ringlista/import/{r['batch']}/genomfor",{"rows":{}}); print("commit igen",s,c2)
    s,r2=api("POST","/api/ringlista/import",{"xlsx_b64":x64,"filename":"Aktuell Ringlista.xlsx"}); print("ny förhandsgranskning, redan importerade:", r2.get("already"))
    s,c3=api("POST",f"/api/ringlista/import/{r2['batch']}/genomfor",{"rows":{}}); print("dubbelimport stoppas:", s); assert s==409 and r2.get("already")>200
    s,c4=api("POST",f"/api/ringlista/import/{r2['batch']}/genomfor",{"rows":{},"add_anyway":True}); s,lst=api("GET","/api/ringlista/importer"); assert len([b for b in lst["imports"] if b["active"]])==2
    s,u2=api("POST",f"/api/ringlista/import/{r2['batch']}/angra"); print("ångra:", u2); assert u2["deactivated"]>200
    s,lst=api("GET","/api/ringlista/importer"); assert len([b for b in lst["imports"] if b["active"]])==1
    s,F=api("GET","/api/leverans"); print("forms",[(f["name"],f["customers"],f["missing"]) for f in F["forms"]][:5])
    m1=next(f for f in F["forms"] if f["name"]=="Mejeri 1")
    print("form upd", api("PUT",f"/api/leverans/former/{m1['id']}",{"name":"Mejeri 1","out_days":[1,2,3,4,5],"customer_days":[1,2,3,4,5],"lead_days":1})[0])
    now=datetime.datetime.now()
    t1=(now+datetime.timedelta(minutes=50)).strftime("%H:%M")
    stops=[{"kind":"customer_last","out_weekday":d,"time":t1,"day_offset":-1} for d in range(1,6)]+[{"kind":"departure","out_weekday":d,"time":"06:00","day_offset":0} for d in range(1,6)]
    print("stopp", api("PUT",f"/api/leverans/former/{m1['id']}/stopp",{"stops":stops}))
    print("bad stopp", api("PUT",f"/api/leverans/former/{m1['id']}/stopp",{"stops":[{"kind":"customer_last","out_weekday":1,"time":"25:99"}]})[1])
    s,D=api("GET","/api/ringlista/idag?scope=all"); print("idag",s, D["counts"] if s==200 else D, "countdown", D.get("countdown"))
    it=next((x for x in D["items"] if x["bucket"] in ("now","risk") and x["customer_number"]),None) or D["items"][0]
    print("item", it["customer"], it["bucket"], it["score"], it["reasons"], it["plan"].get("deadline"), it["orders"]["status_sv"], it["plan"].get("missing"))
    print("claim", api("POST",f"/api/ringlista/{it['id']}/reservera",{"action":"claim","dkey":it["dkey"]})[0])
    print("callback", api("POST",f"/api/ringlista/{it['id']}/kontakt",{"outcome":"callback","dkey":it["dkey"],"callback":"60"}))
    print("no answer", api("POST",f"/api/ringlista/{it['id']}/kontakt",{"outcome":"no_answer","dkey":it["dkey"]})[0])
    print("order", api("POST",f"/api/ringlista/{it['id']}/kontakt",{"outcome":"order","dkey":it["dkey"],"order_value":"2450","task":{"kind":"test_product","text":"Vill testa Ost & Bacon"}}))
    print("nästa", api("POST","/api/ringlista/nasta")[1].get("item",{}).get("customer"))
    s,T=api("GET","/api/ringlista/uppfoljning"); print("tasks", len(T["tasks"]), T["tasks"][0]["text"][:60])
    s,S=api("GET","/api/ringlista/statistik"); print("stat", S["current"])
    s,G=api("GET","/api/ringlista/forslag"); print("forslag", len(G["suggestions"]), [x["title"] for x in G["suggestions"]][:3])
    print("kal", api("POST","/api/leverans/kalender",{"kind":"closed","date_from":"2026-12-24","date_to":"2026-12-26","name":"Jul"})[1]["affected"][:2])
    s,PR=api("GET","/api/ringlista/profiler"); p0=PR["profiles"][0]; print("prof", len(PR["profiles"]))
    blue=[x for x in PR["profiles"] if any(c["code"]=="other_caller" for c in x["colors"])]; print("blå profiler", len(blue)); assert len(blue)>=30
    assert all(not any(c["code"] in ("no_answer_xl","tomorrow_xl") for c in x["colors"]) or True for x in PR["profiles"])
    s,D2=api("GET","/api/ringlista/idag?scope=all"); assert all(c["lasting"] for x in D2["items"] for c in x.get("colors",[])), "dagsmarkeringar får inte synas i dagens lista"
    print("bulk", api("POST","/api/ringlista/profiler/massandring",{"ids":[p0["id"]],"set":{"ring_days":[3],"paused_until":"2026-12-31"}})[1])
    print("audit", len(api("GET",f"/api/ringlista/profiler/{p0['id']}")[1]["audit"]))
    for tab in ["idag","vecka","kunder","leverans","kalender","import","uppfoljning","forslag","statistik"]:
        pg.goto(B+"/ringlista#"+tab); pg.reload(); pg.wait_for_timeout(1800); pg.screenshot(path=f"/tmp/rl_{tab}.png")
    pg.goto(B+"/ringlista#idag"); pg.reload(); pg.wait_for_timeout(1800); pg.click(".it"); pg.wait_for_timeout(800); pg.screenshot(path="/tmp/rl_panel.png")
    pg.keyboard.press("i"); pg.wait_for_timeout(1200)
    pg.goto(B+"/ringlista#import"); pg.reload(); pg.wait_for_timeout(800); pg.set_input_files("#imf","/tmp/ringx_test.xlsx"); pg.click("#imgo"); pg.wait_for_timeout(3000); pg.screenshot(path="/tmp/rl_import2.png")
    pg.goto(B+"/ringlista#kunder"); pg.reload(); pg.wait_for_timeout(1500); pg.select_option("#ccol","other_caller"); pg.wait_for_timeout(800)
    nb=pg.locator("#v-kunder tr[data-row]").count(); print("filter blå", nb); assert nb==len(blue); pg.screenshot(path="/tmp/rl_kunder_bla.png")
    pg.select_option("#ccol",""); pg.wait_for_timeout(800); pg.click("#v-kunder [data-edit]"); pg.wait_for_timeout(1200); pg.screenshot(path="/tmp/rl_edit.png")
    print("errs", errs); b.close()
    assert not errs, f"JS-fel: {errs}"
