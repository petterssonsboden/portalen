"""HACCP-planer: granskning punkt för punkt och fastställande av ny utgåva (/admin/kvalitet/planer). Server på port 8099."""
import json, os
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
inv = json.load(open(os.path.join(SRC, "devtools", "haccp_inventory.json"), encoding="utf-8"))
chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1300, "height": 1000}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept("Styrs av annan punkt"))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/kvalitet/planer")
    PL = {x["group"]: x for x in d["plans"]}
    chk["alla 8 planer läggs upp som förslag att granska"] = st == 200 and len(PL) == 8 and all(x["counts"]["att granska"] == x["points"] for x in PL.values()) and sum(x["points"] for x in PL.values()) == inv["summary"]["plan_rows"]
    chk["CCP/CP stämmer med inventeringen"] = sum(x["ccp"] for x in PL.values()) == inv["summary"]["ccp"] and sum(x["cp"] for x in PL.values()) == inv["summary"]["cp"]
    chk["plan C saknar faroanalys – sägs tydligt"] = PL["C"]["has_analysis"] is False and PL["A"]["has_analysis"] is True
    chk["andra anropet lägger inte upp punkterna igen"] = sum(x["points"] for x in A("GET", "/api/kvalitet/planer")[1]["plans"]) == inv["summary"]["plan_rows"]
    st, a = A("GET", "/api/kvalitet/planer/D")
    src = [x for x in inv["plans"] if x["group"] == "D"][0]["rows"]
    chk["punkternas text är ordagrant pärmens"] = st == 200 and len(a["points"]) == len(src) and a["points"][0]["fields"]["limit"] == str(src[0]["limit"]).strip() and a["points"][0]["original"] == a["points"][0]["fields"]
    chk["punkter som saknas i planen hämtas ur faroanalysen"] = len(a["missing"]) == 3 and all(m["class"] in ("CCP", "CP") for m in a["missing"])
    chk["plan med olästa punkter kan inte fastställas"] = A("POST", "/api/kvalitet/planer/D/faststall", {})[0] == 409
    p0, p1, p2 = a["points"][0], a["points"][1], a["points"][2]
    chk["oförändrad"] = A("PUT", f"/api/kvalitet/punkt/{p0['id']}", {"status": "oförändrad"})[1]["status"] == "oförändrad"
    chk["'ändrad' utan ändrad text stoppas"] = A("PUT", f"/api/kvalitet/punkt/{p1['id']}", {"status": "ändrad"})[0] == 400
    st, r = A("PUT", f"/api/kvalitet/punkt/{p1['id']}", {"status": "oförändrad", "fields": {"limit": "Ny gräns enligt möte"}, "comment": "Beslut på HACCP-möte"})
    chk["ändrad text blir 'ändrad' även om man tryckt oförändrad"] = r["status"] == "ändrad"
    chk["klass måste vara CCP eller CP"] = A("PUT", f"/api/kvalitet/punkt/{p2['id']}", {"fields": {"class": "XX"}})[0] == 400
    chk["tom fara stoppas"] = A("PUT", f"/api/kvalitet/punkt/{p2['id']}", {"fields": {"hazard": ""}})[0] == 400
    A("PUT", f"/api/kvalitet/punkt/{p2['id']}", {"status": "struken", "comment": "Styrs av annan punkt"})
    m0 = a["missing"][0]
    st, r = A("POST", "/api/kvalitet/planer/D/punkt", {"from_analysis": m0["hazard_nr"]})
    a2 = A("GET", "/api/kvalitet/planer/D")[1]
    newp = [x for x in a2["points"] if x["id"] == r["id"]][0]
    chk["tillagd ur faroanalysen: texten kopieras ordagrant, status ny"] = st == 200 and newp["status"] == "ny" and newp["origin"] == "faroanalys" and newp["fields"]["hazard"] == m0["hazard"] and newp["fields"]["limit"] == m0["limit"] and len(a2["missing"]) == 2
    chk["samma punkt kan inte läggas till två gånger"] = A("POST", "/api/kvalitet/planer/D/punkt", {"from_analysis": m0["hazard_nr"]})[0] == 409
    chk["egen punkt kräver steg och fara"] = A("POST", "/api/kvalitet/planer/D/punkt", {"fields": {"class": "CP"}})[0] == 400
    chk["ändringen syns med gammal och ny text"] = [x for x in a2["points"] if x["id"] == p1["id"]][0]["changed"] == ["limit"] and [x for x in a2["points"] if x["id"] == p1["id"]][0]["original"]["limit"] == p1["fields"]["limit"]
    # UI: granska resten och fastställ
    pg.goto(B + "/admin/kvalitet/planer"); pg.wait_for_timeout(2000)
    chk["översikten visar planerna med framsteg"] = pg.locator(".plan").count() == 8 and "punkter granskade" in pg.inner_text("#body")
    pg.click(".plan[data-g='D']"); pg.wait_for_timeout(1500)
    chk["planvyn visar jämförelsen med faroanalysen"] = "Faroanalysen 2021" in pg.inner_text("#body") or "faroanalysen" in pg.inner_text("#body").lower()
    pg.screenshot(path="/tmp/haccp_plan.png", full_page=False)
    for x in a2["points"]:
        if x["status"] == "att granska": A("PUT", f"/api/kvalitet/punkt/{x['id']}", {"status": "oförändrad"})
    pg.reload(); pg.wait_for_timeout(1500)
    pg.fill("#apn", "Genomgång med kvalitetsansvarig"); pg.click("#apv"); pg.wait_for_timeout(1800)
    a3 = A("GET", "/api/kvalitet/planer/D")[1]
    ed = a3["editions"][0] if a3["editions"] else {}
    chk["fastställd utgåva = pärmens utgåva + 1, med vem och anteckning"] = ed.get("edition") == "5" and ed.get("by") and ed.get("note") == "Genomgång med kvalitetsansvarig" and ed.get("points") == len(src) - 1 + 1
    chk["efter fastställandet är utgåvan ny utgångspunkt"] = all(x["status"] == "oförändrad" for x in a3["points"]) and len(a3["points"]) == len(src) and a3["next_edition"] == "6" and not any(x["id"] == p2["id"] for x in a3["points"])
    st, e = A("GET", f"/api/kvalitet/utgava/{ed.get('id')}")
    chk["utgåvan är en låst kopia med den ändrade gränsen"] = st == 200 and any(x["fields"]["limit"] == "Ny gräns enligt möte" for x in e["points"]) and not any(x["fields"]["hazard"] == p2["fields"]["hazard"] and x["fields"]["step_nr"] == p2["fields"]["step_nr"] and x["fields"]["hazard_nr"] == p2["fields"]["hazard_nr"] for x in e["points"])
    A("PUT", f"/api/kvalitet/punkt/{a3['points'][0]['id']}", {"fields": {"limit": "Ändrad efteråt"}})
    chk["senare ändringar påverkar inte den fastställda utgåvan"] = not any(x["fields"]["limit"] == "Ändrad efteråt" for x in A("GET", f"/api/kvalitet/utgava/{ed.get('id')}")[1]["points"])
    pg.goto(B + f"/admin/kvalitet/planer#utgava-{ed.get('id')}"); pg.wait_for_timeout(1500)
    chk["utskriftsvyn visar planen"] = "HACCP-plan D" in pg.inner_text("#body") and pg.locator("table.t tbody tr").count() == len(e["points"])
    pg.screenshot(path="/tmp/haccp_utgava.png", full_page=False)
    g = A("POST", "/api/permgroups", {"name": "Lager (haccptest)", "perms": ["stock_view", "count_always"]})[1]["id"]
    A("POST", "/api/users", {"username": "hptest", "display_name": "Hp Test", "password": "Hptest12345", "group_ids": [g]})
    p2g = b.new_context().new_page(); p2g.goto(B + "/?app=1")
    p2g.evaluate(P, ["POST", "/api/login", {"username": "hptest", "password": "Hptest12345"}]); p2g.evaluate(P, ["POST", "/api/me/password", {"old": "Hptest12345", "new": "Hptest123456"}])
    chk["utan kvalitetsbehörighet: varken läsa eller fastställa"] = p2g.evaluate(P, ["GET", "/api/kvalitet/planer", None])[0] == 403 and p2g.evaluate(P, ["POST", "/api/kvalitet/planer/A/faststall", {}])[0] == 403
    code = open(os.path.join(SRC, "haccp.py"), encoding="utf-8").read()
    chk["modulen anropar ingen AI och rör inga rutiner eller Fortnox"] = not any(x in code for x in ("_ai_call", "fortnox.", "urllib"))
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
